"""Generate documentation from the live database.

    python -m src.make_docs

Writes:
  docs/data_dictionary.md        every table and column, read from PostgreSQL
  docs/results_tasks_13_18.md    results of SQL tasks 13-18 (from docs/results/)
Run `python -m src.analysis tasks` and `python -m src.analysis explain` first.
"""
import csv
import re

from sqlalchemy import text

from src.config import ROOT, get_engine

DOCS = ROOT / "docs"
RESULTS = DOCS / "results"

TABLE_DESC = {
    "dim_league": "The two leagues: 1. Bundesliga (bl1, tier 1) and 2. Bundesliga (bl2, tier 2).",
    "dim_team": "One row per club, with its latest name.",
    "dim_venue": "Stadiums. The API gives the same stadium several IDs and spellings over the years.",
    "fact_match": "One row per match (9,792): teams, halftime and full-time score, attendance, kickoff.",
    "fact_goal": "One row per goal with the running score after the goal. Replaced as a set per match on every load.",
    "etl_run_log": "One row per pipeline step and attempt: start, end, status, rows, error.",
    "dq_results": "Outcome of every data-quality rule on every pipeline run.",
    "table_validation": "Official API table points against points rebuilt from fact_match, per team-season.",
    "elo_rating": "Elo rating of a team before and after each of its matches (two rows per match).",
    "sim_results": "Monte Carlo season simulation: expected points and title / top-4 / relegation probabilities.",
    "model_params": "The single set of Elo and goal-model parameters fitted on the training seasons.",
    "model_metrics": "Backtest on the test seasons: Brier score and accuracy of the Elo model and the naive baseline.",
    "model_calibration": "Predicted probability buckets against the actual frequency (test seasons).",
    "fact_team_match": "View: two rows per finished match, one for each team (used for streaks and rolling form).",
    "v_current_elo": "View: latest Elo rating of every team.",
}

COLUMN_DESC = """
dim_league.league_shortcut: bl1 or bl2
dim_league.tier: 1 or 2
dim_team.team_id: teamId from the API
dim_team.team_name: latest club name
dim_venue.venue_id: locationID from the API
fact_match.match_id: matchID from the API
fact_match.league_shortcut: league of the match
fact_match.season_start_year: 2024 means season 2024/25
fact_match.matchday: 1 to 34
fact_match.kickoff_utc: kickoff time in UTC
fact_match.home_team_id: home team (team1 in the API)
fact_match.away_team_id: away team (team2 in the API)
fact_match.home_goals_ht: home goals at halftime, NULL if missing
fact_match.home_goals_ft: home goals at full time (result named Endergebnis)
fact_match.is_finished: matchIsFinished from the API
fact_match.attendance: numberOfViewers, missing for about 74% of matches
fact_match.last_update_utc: lastUpdateDateTime, used for incremental loads
fact_goal.goal_id: goalID from the API
fact_goal.minute: matchMinute, NULL for about 12% of goals
fact_goal.score_home_after: home goals after this goal
fact_goal.is_overtime: goal in added time
etl_run_log.status: RUNNING, SUCCESS or FAILED
etl_run_log.watermark: newest lastUpdateDateTime seen by the step
dq_results.severity: ERROR stops the pipeline before the mart refresh, WARN only reports
dq_results.failed_rows: number of rows that break the rule
table_validation.official_points: points in the API table (getbltable)
table_validation.computed_points: points rebuilt from fact_match
table_validation.points_diff: computed minus official
elo_rating.rating_before: rating used to predict the match (earlier matches only)
elo_rating.rating_after: rating after the result
elo_rating.k_factor: effective K = K x goal-difference multiplier
sim_results.as_of_matchday: last matchday treated as played (0 = before the season)
sim_results.expected_points: mean final points over the simulations
sim_results.p_title: share of simulations finishing first
sim_results.p_top4: share finishing in the top 4
sim_results.p_relegation: share finishing in the bottom 3
sim_results.n_sims: number of simulations (10,000)
model_params.k: Elo K factor fitted on 2010-2018
model_params.home_bonus: home advantage in rating points
model_params.draw_margin: rating-difference width of the draw zone
model_params.goal_scale: how strongly the rating gap changes expected goals
model_metrics.brier: multi-class Brier score (lower is better)
model_calibration.bucket: probability bucket 0..9 (0 = 0-10%)
"""
DESCRIPTIONS = dict(line.split(": ", 1) for line in COLUMN_DESC.strip().splitlines())

COLUMNS_SQL = """
SELECT c.table_name, c.column_name, c.data_type, c.character_maximum_length AS length,
       c.is_nullable, c.ordinal_position
FROM information_schema.columns c
WHERE c.table_schema = 'public' AND c.table_name !~ '^stg_'
ORDER BY c.table_name, c.ordinal_position
"""
KEYS_SQL = """
SELECT tc.table_name, kcu.column_name, tc.constraint_type
FROM information_schema.table_constraints tc
JOIN information_schema.key_column_usage kcu
  ON kcu.constraint_name = tc.constraint_name AND kcu.table_schema = tc.table_schema
WHERE tc.table_schema = 'public' AND tc.constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY')
"""


def build_data_dictionary(engine):
    with engine.connect() as conn:
        columns = conn.execute(text(COLUMNS_SQL)).fetchall()
        keys = conn.execute(text(KEYS_SQL)).fetchall()
    key_of = {}
    for table, column, kind in keys:
        key_of.setdefault((table, column), set()).add("PK" if kind == "PRIMARY KEY" else "FK")
    tables = {}
    for r in columns:
        tables.setdefault(r.table_name, []).append(r)
    lines = ["# Data dictionary", "",
             "Generated from the live PostgreSQL database by `python -m src.make_docs`.", ""]
    order = [t for t in TABLE_DESC if t in tables] + sorted(t for t in tables if t not in TABLE_DESC)
    for table in order:
        lines += [f"## {table}", "", TABLE_DESC.get(table, ""), "",
                  "| Column | Type | Null | Key | Description |", "|---|---|---|---|---|"]
        for r in tables[table]:
            dtype = r.data_type + (f"({r.length})" if r.length else "")
            key = "/".join(sorted(key_of.get((table, r.column_name), []))) or ""
            description = DESCRIPTIONS.get(f"{table}.{r.column_name}", "")
            lines.append(f"| {r.column_name} | {dtype} | {'yes' if r.is_nullable == 'YES' else 'no'} "
                         f"| {key} | {description} |")
        lines.append("")
    (DOCS / "data_dictionary.md").write_text("\n".join(lines), encoding="utf-8")
    print(f"data_dictionary.md written ({len(tables)} tables and views)")


def markdown_table(path, limit=15):
    with open(path, newline="", encoding="utf-8") as f:
        rows = list(csv.reader(f))
    if not rows:
        return "_no rows_"
    header, body = rows[0], rows[1:limit + 1]
    out = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    out += ["| " + " | ".join(r) + " |" for r in body]
    if len(rows) - 1 > limit:
        out.append(f"\n_{len(rows) - 1 - limit} more rows in the CSV file._")
    return "\n".join(out)


def plan_summary(path):
    plan = path.read_text(encoding="utf-8")
    time_ms = re.search(r"Execution Time: ([\d.]+) ms", plan)
    scans = sorted(set(re.findall(r"(Seq Scan|Bitmap Index Scan|Index Scan|Index Only Scan) "
                                  r"(?:using \w+ )?on (\w+)", plan)))
    return (time_ms.group(1) if time_ms else "?"), ", ".join(f"{k} on {t}" for k, t in scans)


def build_results_appendix():
    titles = {"13": "Task 13 - Longest unbeaten streak per team", "14": "Task 14 - Rolling form (last 5 matches), one team",
              "14b": "Task 14b - Rolling form of every 1. Bundesliga team, end of latest season",
              "15": "Task 15 - Promoted teams: bl1 points vs Elo before promotion",
              "15b": "Task 15b - Correlation between Elo before promotion and bl1 points",
              "16": "Task 16 - Top 10 highest Elo ratings (each team's peak)",
              "17": "Task 17 - Share of test-season matches won by the Elo favourite"}
    lines = ["# Results of SQL tasks 13 to 18", "",
             "Generated by `python -m src.make_docs` from `docs/results/`.", ""]
    for task_id, title in titles.items():
        path = RESULTS / f"task_{task_id}.csv"
        lines += [f"## {title}", "", markdown_table(path) if path.exists() else "_not run yet_", ""]
    before, after = RESULTS / "task18_explain_before.txt", RESULTS / "task18_explain_after.txt"
    lines += ["## Task 18 - EXPLAIN ANALYZE of Task 14, before and after the indexes", ""]
    if before.exists() and after.exists():
        t_before, scans_before = plan_summary(before)
        t_after, scans_after = plan_summary(after)
        lines += ["| | Execution time (warm, last of 5 runs) | Scans used |", "|---|---|---|",
                  f"| Without indexes | {t_before} ms | {scans_before} |",
                  f"| With indexes (sql/02_indexes.sql) | {t_after} ms | {scans_after} |", "",
                  "Full plans: `docs/results/task18_explain_before.txt` and `task18_explain_after.txt`."]
    else:
        lines.append("_run `python -m src.analysis explain` first_")
    (DOCS / "results_tasks_13_18.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("results_tasks_13_18.md written")


def main():
    DOCS.mkdir(exist_ok=True)
    build_data_dictionary(get_engine())
    build_results_appendix()


if __name__ == "__main__":
    main()
