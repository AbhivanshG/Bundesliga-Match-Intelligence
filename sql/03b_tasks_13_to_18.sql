-- 03b_tasks_13_to_18.sql : SQL tasks 13 to 18 of the project brief.
-- Each task starts with a marker line "-- @task <id>: <title>".
-- Run them all with:  python -m src.analysis tasks      (results are also saved as CSV)
-- Append this file to 03_analysis_queries.sql for the final SQL deliverable.


-- @task 13: Longest unbeaten streak per team across seasons (gaps and islands)
-- fact_team_match has two rows per match (one per team). A match is "unbeaten" when the
-- team got at least 1 point. rn - rn_same is constant inside one unbroken run of the same
-- kind of result, so grouping by it finds each streak (an "island").
WITH ordered AS (
    SELECT team_id, kickoff_utc,
           (points >= 1) AS unbeaten,
           ROW_NUMBER() OVER (PARTITION BY team_id
                              ORDER BY kickoff_utc, match_id) AS rn,
           ROW_NUMBER() OVER (PARTITION BY team_id, (points >= 1)
                              ORDER BY kickoff_utc, match_id) AS rn_same
    FROM fact_team_match
),
islands AS (
    SELECT team_id, COUNT(*) AS streak_matches,
           MIN(kickoff_utc)::date AS first_match, MAX(kickoff_utc)::date AS last_match
    FROM ordered
    WHERE unbeaten
    GROUP BY team_id, rn - rn_same
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY team_id
                                 ORDER BY streak_matches DESC, first_match) AS r
    FROM islands
)
SELECT t.team_name, k.streak_matches, k.first_match, k.last_match
FROM ranked k JOIN dim_team t ON t.team_id = k.team_id
WHERE k.r = 1
ORDER BY k.streak_matches DESC, t.team_name
LIMIT 15;


-- @task 14: Rolling form - points in the last 5 matches (window frame), one team
-- ROWS BETWEEN 4 PRECEDING AND CURRENT ROW = the current match and the 4 before it.
-- This is the query used for the EXPLAIN ANALYZE comparison in Task 18.
WITH form AS (
    SELECT f.kickoff_utc::date AS match_date, f.league_shortcut, f.season_start_year,
           f.matchday, o.team_name AS opponent, f.points,
           SUM(f.points) OVER (PARTITION BY f.team_id
                               ORDER BY f.kickoff_utc, f.match_id
                               ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last_5,
           COUNT(*) OVER (PARTITION BY f.team_id
                          ORDER BY f.kickoff_utc, f.match_id
                          ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS matches_in_window
    FROM fact_team_match f
    JOIN dim_team o ON o.team_id = f.opponent_id
    WHERE f.team_id = (SELECT team_id FROM dim_team WHERE team_name = 'FC Bayern München')
)
SELECT *
FROM form
ORDER BY match_date DESC
LIMIT 10;


-- @task 14b: Rolling form of every 1. Bundesliga team at the end of the latest season
WITH form AS (
    SELECT team_id, league_shortcut, season_start_year, kickoff_utc, match_id,
           SUM(points) OVER (PARTITION BY team_id
                             ORDER BY kickoff_utc, match_id
                             ROWS BETWEEN 4 PRECEDING AND CURRENT ROW) AS points_last_5
    FROM fact_team_match
),
latest AS (
    SELECT DISTINCT ON (f.team_id) f.team_id, f.kickoff_utc::date AS as_of, f.points_last_5
    FROM form f
    WHERE f.league_shortcut = 'bl1'
      AND f.season_start_year = (SELECT MAX(season_start_year) FROM fact_match)
    ORDER BY f.team_id, f.kickoff_utc DESC, f.match_id DESC
)
SELECT t.team_name, l.as_of, l.points_last_5
FROM latest l JOIN dim_team t ON t.team_id = l.team_id
ORDER BY l.points_last_5 DESC, t.team_name;


-- @task 15: Promoted teams - first-season points in bl1 vs Elo before promotion
-- Promoted = played bl2 in season S-1 and was not in bl1 in S-1, plays bl1 in S.
-- "Elo before promotion" = the team's Elo after its last bl2 match of season S-1.
WITH team_season AS (
    SELECT team_id, league_shortcut, season_start_year, SUM(points) AS pts
    FROM fact_team_match
    GROUP BY team_id, league_shortcut, season_start_year
),
promoted AS (
    SELECT b1.team_id, b1.season_start_year AS bl1_season, b1.pts AS bl1_points
    FROM team_season b1
    JOIN team_season b2
      ON b2.team_id = b1.team_id AND b2.league_shortcut = 'bl2'
     AND b2.season_start_year = b1.season_start_year - 1
    WHERE b1.league_shortcut = 'bl1'
      AND NOT EXISTS (SELECT 1 FROM team_season x
                      WHERE x.team_id = b1.team_id AND x.league_shortcut = 'bl1'
                        AND x.season_start_year = b1.season_start_year - 1)
),
last_bl2_elo AS (
    SELECT DISTINCT ON (e.team_id, m.season_start_year)
           e.team_id, m.season_start_year AS bl2_season, e.rating_after AS elo_before_promotion
    FROM elo_rating e JOIN fact_match m ON m.match_id = e.match_id
    WHERE m.league_shortcut = 'bl2'
    ORDER BY e.team_id, m.season_start_year, m.kickoff_utc DESC, e.match_id DESC
)
SELECT t.team_name, p.bl1_season, ROUND(l.elo_before_promotion, 0)::int AS elo_before_promotion,
       p.bl1_points
FROM promoted p
JOIN last_bl2_elo l ON l.team_id = p.team_id AND l.bl2_season = p.bl1_season - 1
JOIN dim_team t ON t.team_id = p.team_id
ORDER BY p.bl1_season, p.bl1_points DESC;


-- @task 15b: Do higher-rated promoted teams score more points? (correlation)
WITH team_season AS (
    SELECT team_id, league_shortcut, season_start_year, SUM(points) AS pts
    FROM fact_team_match
    GROUP BY team_id, league_shortcut, season_start_year
),
promoted AS (
    SELECT b1.team_id, b1.season_start_year AS bl1_season, b1.pts AS bl1_points
    FROM team_season b1
    JOIN team_season b2
      ON b2.team_id = b1.team_id AND b2.league_shortcut = 'bl2'
     AND b2.season_start_year = b1.season_start_year - 1
    WHERE b1.league_shortcut = 'bl1'
      AND NOT EXISTS (SELECT 1 FROM team_season x
                      WHERE x.team_id = b1.team_id AND x.league_shortcut = 'bl1'
                        AND x.season_start_year = b1.season_start_year - 1)
),
last_bl2_elo AS (
    SELECT DISTINCT ON (e.team_id, m.season_start_year)
           e.team_id, m.season_start_year AS bl2_season, e.rating_after AS elo
    FROM elo_rating e JOIN fact_match m ON m.match_id = e.match_id
    WHERE m.league_shortcut = 'bl2'
    ORDER BY e.team_id, m.season_start_year, m.kickoff_utc DESC, e.match_id DESC
)
SELECT COUNT(*) AS promoted_team_seasons,
       ROUND(AVG(p.bl1_points), 1) AS avg_bl1_points,
       ROUND(CORR(l.elo, p.bl1_points)::numeric, 3) AS corr_elo_vs_points
FROM promoted p
JOIN last_bl2_elo l ON l.team_id = p.team_id AND l.bl2_season = p.bl1_season - 1;


-- @task 16: Top 10 highest Elo ratings ever reached (each team's peak), with date
WITH peaks AS (
    SELECT DISTINCT ON (e.team_id)
           e.team_id, e.rating_after, m.kickoff_utc, m.league_shortcut
    FROM elo_rating e JOIN fact_match m ON m.match_id = e.match_id
    ORDER BY e.team_id, e.rating_after DESC, m.kickoff_utc
)
SELECT t.team_name, ROUND(p.rating_after, 0)::int AS peak_elo,
       p.kickoff_utc::date AS reached_on, p.league_shortcut
FROM peaks p JOIN dim_team t ON t.team_id = p.team_id
ORDER BY p.rating_after DESC
LIMIT 10;


-- @task 17: Test seasons (2019-2025) - share of matches where the Elo favourite won
-- The favourite is the home team when R_home + home bonus > R_away (home bonus fitted
-- on the training seasons, stored in model_params), otherwise the away team.
WITH pre AS (
    SELECT m.league_shortcut, m.home_goals_ft AS hg, m.away_goals_ft AS ag,
           h.rating_before AS r_home, a.rating_before AS r_away
    FROM fact_match m
    JOIN elo_rating h ON h.match_id = m.match_id AND h.team_id = m.home_team_id
    JOIN elo_rating a ON a.match_id = m.match_id AND a.team_id = m.away_team_id
    WHERE m.is_finished AND m.season_start_year BETWEEN 2019 AND 2025
),
fav AS (
    SELECT *, (r_home + (SELECT home_bonus FROM model_params) > r_away) AS home_is_fav
    FROM pre
)
SELECT COALESCE(league_shortcut, 'all') AS league, COUNT(*) AS matches,
       ROUND(100.0 * AVG(((home_is_fav AND hg > ag) OR (NOT home_is_fav AND ag > hg))::int), 1)
           AS pct_favourite_won,
       ROUND(100.0 * AVG((hg = ag)::int), 1) AS pct_draw,
       ROUND(100.0 * AVG(((home_is_fav AND hg < ag) OR (NOT home_is_fav AND ag < hg))::int), 1)
           AS pct_underdog_won
FROM fav
GROUP BY ROLLUP (league_shortcut)
ORDER BY 1;


-- @task 18: EXPLAIN ANALYZE of Task 14 before and after adding indexes
-- Do not run this one by hand as a normal query. Use:  python -m src.analysis explain
-- It drops the indexes of sql/02_indexes.sql, times Task 14 with
-- EXPLAIN (ANALYZE, BUFFERS), creates the indexes, times it again and saves both plans
-- in docs/results/. In pgAdmin you can do the same manually:
--   EXPLAIN (ANALYZE, BUFFERS) <the Task 14 query>;
--   \i sql/02_indexes.sql   (or paste its contents)
--   EXPLAIN (ANALYZE, BUFFERS) <the Task 14 query>;
SELECT 'see python -m src.analysis explain' AS note;
