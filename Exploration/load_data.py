import json
import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(override=True)
engine = create_engine(os.getenv("DATABASE_URL", ""))

RAW_DIR = Path("data/raw")
HALFTIME_NAMES = {"Halbzeit", "Halbzeitergebnis"}


def parse_scores(match):
    """Return ((home_ht, away_ht), (home_ft, away_ft)); missing values are None."""
    halftime, final = (None, None), (None, None)
    for result in match["matchResults"]:
        scores = (result["pointsTeam1"], result["pointsTeam2"])
        if result["resultName"] == "Endergebnis":
            final = scores
        elif result["resultName"] in HALFTIME_NAMES:
            halftime = scores
    return halftime, final


def upsert(conn, table, rows, keys):
    """Insert rows; on key conflict update the other columns (idempotent)."""
    if not rows:
        return
    cols = list(rows[0].keys())
    updates = [c for c in cols if c not in keys]
    action = ("DO UPDATE SET " + ", ".join(f"{c} = EXCLUDED.{c}" for c in updates)
              if updates else "DO NOTHING")
    sql = (f"INSERT INTO {table} ({', '.join(cols)}) "
           f"VALUES ({', '.join(':' + c for c in cols)}) "
           f"ON CONFLICT ({', '.join(keys)}) {action}")
    conn.execute(text(sql), rows)


def season_of(path):
    return int(path.stem.split("_")[1])


teams, venues, match_rows, goal_rows = {}, {}, [], []
skipped = {"no_kickoff": 0, "bad_goal": 0}

# oldest season first, so dim_team ends with each club's latest name
for path in sorted(RAW_DIR.glob("*.json"), key=season_of):
    league = path.stem.split("_")[0]
    season = season_of(path)
    for m in json.loads(path.read_text(encoding="utf-8")):
        for t in (m["team1"], m["team2"]):
            teams[t["teamId"]] = {
                "team_id": t["teamId"], "team_name": t["teamName"],
                "short_name": t.get("shortName"), "icon_url": t.get("teamIconUrl"),
            }
        loc = m.get("location")
        venue_id = None
        if loc and loc.get("locationID") is not None:
            venue_id = loc["locationID"]
            venues[venue_id] = {
                "venue_id": venue_id, "city": loc.get("locationCity"),
                "stadium": loc.get("locationStadium"),
            }
        kickoff = m.get("matchDateTimeUTC") or m.get("matchDateTime")
        if kickoff is None:
            skipped["no_kickoff"] += 1
            continue
        (ht_h, ht_a), (ft_h, ft_a) = parse_scores(m)
        match_rows.append({
            "match_id": m["matchID"], "league_shortcut": league,
            "season_start_year": season, "matchday": m["group"]["groupOrderID"],
            "kickoff_utc": kickoff,
            "home_team_id": m["team1"]["teamId"], "away_team_id": m["team2"]["teamId"],
            "home_goals_ht": ht_h, "away_goals_ht": ht_a,
            "home_goals_ft": ft_h, "away_goals_ft": ft_a,
            "is_finished": m["matchIsFinished"],
            "attendance": m.get("numberOfViewers"), "venue_id": venue_id,
            "last_update_utc": m.get("lastUpdateDateTime"),
        })
        for g in m.get("goals") or []:
            if g.get("scoreTeam1") is None or g.get("scoreTeam2") is None:
                skipped["bad_goal"] += 1
                continue
            goal_rows.append({
                "goal_id": g["goalID"], "match_id": m["matchID"],
                "minute": g.get("matchMinute"), "scorer_id": g.get("goalGetterID"),
                "scorer_name": g.get("goalGetterName"),
                "score_home_after": g["scoreTeam1"], "score_away_after": g["scoreTeam2"],
                "is_penalty": bool(g.get("isPenalty")),
                "is_own_goal": bool(g.get("isOwnGoal")),
                "is_overtime": bool(g.get("isOvertime")),
            })

with engine.begin() as conn:  # one transaction: all or nothing
    upsert(conn, "dim_league", [
        {"league_shortcut": "bl1", "league_name": "1. Fußball-Bundesliga", "tier": 1},
        {"league_shortcut": "bl2", "league_name": "2. Fußball-Bundesliga", "tier": 2},
    ], ["league_shortcut"])
    upsert(conn, "dim_team", list(teams.values()), ["team_id"])
    upsert(conn, "dim_venue", list(venues.values()), ["venue_id"])
    upsert(conn, "fact_match", match_rows, ["match_id"])
    # goals of a match are replaced as a set, because volunteers edit them
    match_ids = [{"mid": r["match_id"]} for r in match_rows]
    conn.execute(text("DELETE FROM fact_goal WHERE match_id = :mid"), match_ids)
    upsert(conn, "fact_goal", goal_rows, ["goal_id"])

with engine.connect() as conn:
    for table in ["dim_league", "dim_team", "dim_venue", "fact_match", "fact_goal"]:
        n = conn.execute(text(f"SELECT COUNT(*) FROM {table}")).scalar()
        print(f"{table}: {n} rows")
print("Skipped:", skipped)