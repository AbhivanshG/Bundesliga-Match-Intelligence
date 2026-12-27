"""Step 3 - Load: create the schema and load rows with idempotent upserts."""
import json

from sqlalchemy import text

from src.config import RAW_TABLES_DIR, SQL_DIR
from src.extract.extract import latest_update, match_file
from src.transform.parse import flatten_matches

LEAGUE_ROWS = [
    {"league_shortcut": "bl1", "league_name": "1. Fussball-Bundesliga", "tier": 1},
    {"league_shortcut": "bl2", "league_name": "2. Fussball-Bundesliga", "tier": 2},
]

COUNT_TABLES = [
    "dim_league", "dim_team", "dim_venue", "fact_match", "fact_goal",
    "table_validation", "elo_rating", "sim_results",
]

COMPUTED_POINTS_SQL = """
WITH team_match AS (
    SELECT league_shortcut, season_start_year, home_team_id AS team_id,
           CASE WHEN home_goals_ft > away_goals_ft THEN 3
                WHEN home_goals_ft = away_goals_ft THEN 1 ELSE 0 END AS pts
    FROM fact_match WHERE is_finished
    UNION ALL
    SELECT league_shortcut, season_start_year, away_team_id,
           CASE WHEN away_goals_ft > home_goals_ft THEN 3
                WHEN away_goals_ft = home_goals_ft THEN 1 ELSE 0 END
    FROM fact_match WHERE is_finished
)
SELECT league_shortcut, season_start_year, team_id, SUM(pts)::int AS pts
FROM team_match GROUP BY 1, 2, 3
"""


def create_schema(engine):
    """Run sql/01_schema.sql. Safe to repeat (CREATE ... IF NOT EXISTS)."""
    sql = (SQL_DIR / "01_schema.sql").read_text(encoding="utf-8")
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def upsert(conn, table, rows, keys):
    """INSERT ... ON CONFLICT: new rows are added, existing rows are updated."""
    if not rows:
        return
    cols = list(rows[0].keys())
    updates = [c for c in cols if c not in keys]
    if updates:
        action = "DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
    else:
        action = "DO NOTHING"
    sql = (
        f"INSERT INTO {table} ({', '.join(cols)}) "
        f"VALUES ({', '.join(':' + c for c in cols)}) "
        f"ON CONFLICT ({', '.join(keys)}) {action}"
    )
    conn.execute(text(sql), rows)


def load_seasons(engine, targets, info):
    """Read the raw files of `targets`, flatten them and upsert into PostgreSQL."""
    teams, venues, matches, goals = {}, {}, [], []
    skipped = {"no_kickoff": 0, "bad_goal": 0}
    watermark = ""

    # oldest season first so dim_team ends with each club's latest name
    for league, season in sorted(targets, key=lambda t: (t[1], t[0])):
        data = json.loads(match_file(league, season).read_text(encoding="utf-8"))
        watermark = max(watermark, latest_update(data))
        flat = flatten_matches(league, season, data)
        teams.update(flat["teams"])
        venues.update(flat["venues"])
        matches.extend(flat["matches"])
        goals.extend(flat["goals"])
        for key, value in flat["skipped"].items():
            skipped[key] += value

    info["rows_extracted"] = len(matches)
    info["watermark"] = watermark or None
    if not matches:
        print("  nothing to load")
        info["rows_loaded"] = 0
        return

    with engine.begin() as conn:  # one transaction: all or nothing
        upsert(conn, "dim_league", LEAGUE_ROWS, ["league_shortcut"])
        upsert(conn, "dim_team", list(teams.values()), ["team_id"])
        upsert(conn, "dim_venue", list(venues.values()), ["venue_id"])
        upsert(conn, "fact_match", matches, ["match_id"])
        # goals of a match are replaced as a set, because volunteers edit them
        match_ids = [row["match_id"] for row in matches]
        conn.execute(
            text("DELETE FROM fact_goal WHERE match_id = ANY(:ids)"),
            {"ids": match_ids},
        )
        upsert(conn, "fact_goal", goals, ["goal_id"])

    info["rows_loaded"] = len(matches) + len(goals)
    print(f"  loaded {len(matches)} matches and {len(goals)} goals; skipped: {skipped}")


def load_validation(engine, info):
    """Compare official points (from the API table) with points rebuilt from matches."""
    rows = []
    with engine.begin() as conn:
        computed = {
            (r.league_shortcut, r.season_start_year, r.team_id): r.pts
            for r in conn.execute(text(COMPUTED_POINTS_SQL))
        }
        for path in sorted(RAW_TABLES_DIR.glob("table_*.json")):
            _, league, season = path.stem.split("_")
            for entry in json.loads(path.read_text(encoding="utf-8")):
                official = entry["points"]
                mine = computed.get((league, int(season), entry["teamId"]), 0)
                rows.append({
                    "league_shortcut": league,
                    "season_start_year": int(season),
                    "team_id": entry["teamId"],
                    "official_points": official,
                    "computed_points": mine,
                    "points_diff": mine - official,
                })
        upsert(conn, "table_validation", rows,
               ["league_shortcut", "season_start_year", "team_id"])
    info["rows_loaded"] = len(rows)
    mismatches = sum(1 for r in rows if r["points_diff"] != 0)
    print(f"  validation rows: {len(rows)}, with points_diff <> 0: {mismatches}")


def table_counts(engine):
    """Row count of each main table (used as proof that re-runs add no duplicates)."""
    with engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in COUNT_TABLES}
