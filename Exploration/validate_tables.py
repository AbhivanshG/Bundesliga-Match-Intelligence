import json
import os
from pathlib import Path
from dotenv import load_dotenv
from sqlalchemy import create_engine, text

load_dotenv(override=True)
engine = create_engine(os.getenv("DATABASE_URL", ""))

DDL = """
CREATE TABLE IF NOT EXISTS table_validation (
    league_shortcut   VARCHAR(10) NOT NULL,
    season_start_year SMALLINT NOT NULL,
    team_id           INT NOT NULL,
    official_points   INT NOT NULL,
    computed_points   INT NOT NULL,
    points_diff       INT NOT NULL,
    PRIMARY KEY (league_shortcut, season_start_year, team_id)
);
"""

COMPUTED_SQL = """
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

with engine.begin() as conn:
    conn.execute(text(DDL))
    computed = {
        (r.league_shortcut, r.season_start_year, r.team_id): r.pts
        for r in conn.execute(text(COMPUTED_SQL))
    }

    rows = []
    for path in sorted(Path("data/raw_tables").glob("table_*.json")):
        _, league, season = path.stem.split("_")
        for t in json.loads(path.read_text(encoding="utf-8")):
            key = (league, int(season), t["teamId"])
            official = t["points"]
            mine = computed.get(key, 0)
            rows.append({
                "l": league, "s": int(season), "t": t["teamId"],
                "o": official, "c": mine, "d": mine - official,
            })

    conn.execute(text("""
        INSERT INTO table_validation VALUES (:l, :s, :t, :o, :c, :d)
        ON CONFLICT (league_shortcut, season_start_year, team_id)
        DO UPDATE SET official_points = EXCLUDED.official_points,
                      computed_points = EXCLUDED.computed_points,
                      points_diff = EXCLUDED.points_diff
    """), rows)

with engine.connect() as conn:
    total = conn.execute(text("SELECT COUNT(*) FROM table_validation")).scalar()
    bad = conn.execute(text("""
        SELECT v.league_shortcut, v.season_start_year, t.team_name,
               v.official_points, v.computed_points, v.points_diff
        FROM table_validation v JOIN dim_team t USING (team_id)
        WHERE v.points_diff <> 0
        ORDER BY 1, 2, 3
    """)).fetchall()

print("Rows in table_validation:", total)
print("Team-seasons with points_diff <> 0:", len(bad))
for r in bad:
    print(tuple(r))