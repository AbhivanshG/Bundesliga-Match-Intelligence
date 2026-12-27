"""Step 4 - Data-quality rules.

Every rule is a SQL query that returns the number of FAILING rows.
passed = (failed_rows == 0). Each run stores one row per rule in dq_results.
A failed ERROR rule stops the pipeline before the mart tables are refreshed.
WARN rules document known data problems and never stop the pipeline.
"""
from collections import namedtuple

from sqlalchemy import text

Result = namedtuple("Result", "rule_name table_name severity passed failed_rows")

# Team-seasons where the official API table differs from our rebuilt points
# for a known reason: bl2 2010 - the API table returned 0 points for all teams.
DOCUMENTED_POINT_EXCEPTIONS = "(league_shortcut = 'bl2' AND season_start_year = 2010)"

RULES = [
    ("complete_season_has_306_matches", "fact_match", "ERROR", """
        SELECT COUNT(*) FROM (
            SELECT league_shortcut, season_start_year FROM fact_match
            GROUP BY league_shortcut, season_start_year
            HAVING bool_and(is_finished) AND COUNT(*) <> 306) x"""),

    ("complete_season_team_plays_34_matches", "fact_match", "ERROR", """
        WITH tm AS (
            SELECT league_shortcut, season_start_year, home_team_id AS team_id FROM fact_match
            UNION ALL
            SELECT league_shortcut, season_start_year, away_team_id FROM fact_match),
        complete AS (
            SELECT league_shortcut, season_start_year FROM fact_match
            GROUP BY league_shortcut, season_start_year
            HAVING bool_and(is_finished) AND COUNT(*) = 306),
        per_team AS (
            SELECT tm.league_shortcut, tm.season_start_year, tm.team_id, COUNT(*) AS n
            FROM tm JOIN complete c
              ON c.league_shortcut = tm.league_shortcut
             AND c.season_start_year = tm.season_start_year
            GROUP BY tm.league_shortcut, tm.season_start_year, tm.team_id)
        SELECT COUNT(*) FROM per_team WHERE n <> 34"""),

    ("home_team_differs_from_away_team", "fact_match", "ERROR",
     "SELECT COUNT(*) FROM fact_match WHERE home_team_id = away_team_id"),

    ("no_negative_scores", "fact_match", "ERROR", """
        SELECT COUNT(*) FROM fact_match
        WHERE home_goals_ft < 0 OR away_goals_ft < 0
           OR home_goals_ht < 0 OR away_goals_ht < 0"""),

    ("matchday_between_1_and_34", "fact_match", "ERROR",
     "SELECT COUNT(*) FROM fact_match WHERE matchday NOT BETWEEN 1 AND 34"),

    ("kickoff_inside_season_window", "fact_match", "ERROR", """
        SELECT COUNT(*) FROM fact_match
        WHERE kickoff_utc < make_date(season_start_year, 6, 1)
           OR kickoff_utc >= make_date(season_start_year + 1, 9, 1)"""),

    ("finished_match_has_final_score", "fact_match", "ERROR", """
        SELECT COUNT(*) FROM fact_match
        WHERE is_finished AND (home_goals_ft IS NULL OR away_goals_ft IS NULL)"""),

    ("goal_belongs_to_existing_match", "fact_goal", "ERROR", """
        SELECT COUNT(*) FROM fact_goal g
        LEFT JOIN fact_match m ON m.match_id = g.match_id
        WHERE m.match_id IS NULL"""),

    ("points_diff_zero_except_documented", "table_validation", "ERROR", f"""
        SELECT COUNT(*) FROM table_validation
        WHERE points_diff <> 0 AND NOT {DOCUMENTED_POINT_EXCEPTIONS}"""),

    ("elo_between_1000_and_2200", "elo_rating", "ERROR", """
        SELECT COUNT(*) FROM elo_rating
        WHERE rating_before IS NULL OR rating_after IS NULL
           OR rating_before NOT BETWEEN 1000 AND 2200
           OR rating_after NOT BETWEEN 1000 AND 2200"""),

    ("p_title_sums_to_one_per_simulation", "sim_results", "ERROR", """
        SELECT COUNT(*) FROM (
            SELECT league_shortcut, season_start_year, as_of_matchday
            FROM sim_results
            GROUP BY league_shortcut, season_start_year, as_of_matchday
            HAVING ABS(SUM(p_title) - 1) > 0.001) x"""),

    # ---- WARN rules: known problems in the volunteer-entered data ----
    ("goal_rows_equal_goals_in_final_score", "fact_goal", "WARN", """
        SELECT COUNT(*) FROM fact_match m
        LEFT JOIN (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY match_id) g
               ON g.match_id = m.match_id
        WHERE m.is_finished AND COALESCE(g.n, 0) <> m.home_goals_ft + m.away_goals_ft"""),

    ("goal_scores_consistent_with_final_score", "fact_goal", "WARN", """
        WITH last_goal AS (
            SELECT DISTINCT ON (match_id) match_id,
                   score_home_after AS h, score_away_after AS a
            FROM fact_goal
            ORDER BY match_id, score_home_after + score_away_after DESC, goal_id DESC)
        SELECT COUNT(*) FROM fact_match m JOIN last_goal l ON l.match_id = m.match_id
        WHERE m.is_finished
          AND NOT (l.h = m.home_goals_ft AND l.a = m.away_goals_ft)
          AND l.h + l.a >= m.home_goals_ft + m.away_goals_ft"""),

    ("goal_has_minute", "fact_goal", "WARN",
     "SELECT COUNT(*) FROM fact_goal WHERE minute IS NULL"),

    ("attendance_recorded", "fact_match", "WARN",
     "SELECT COUNT(*) FROM fact_match WHERE is_finished AND attendance IS NULL"),

    ("halftime_score_present", "fact_match", "WARN", """
        SELECT COUNT(*) FROM fact_match
        WHERE is_finished AND (home_goals_ht IS NULL OR away_goals_ht IS NULL)"""),
]


def run_checks(engine, run_id):
    """Run every rule, store the outcome in dq_results and return the results."""
    results = []
    with engine.begin() as conn:
        for name, table, severity, sql in RULES:
            failed = conn.execute(text(sql)).scalar_one()
            result = Result(name, table, severity, failed == 0, int(failed))
            results.append(result)
            conn.execute(
                text(
                    """
                    INSERT INTO dq_results
                        (run_id, rule_name, table_name, severity, passed, failed_rows)
                    VALUES (:run_id, :rule, :tbl, :sev, :passed, :failed)
                    """
                ),
                {"run_id": run_id, "rule": name, "tbl": table,
                 "sev": severity, "passed": result.passed, "failed": result.failed_rows},
            )
    return results
