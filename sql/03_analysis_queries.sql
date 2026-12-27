-- Task 1: champion of every league-season

WITH team_match AS (
    SELECT league_shortcut, season_start_year, home_team_id AS team_id,
           home_goals_ft AS gf, away_goals_ft AS ga
    FROM fact_match WHERE is_finished
    UNION ALL
    SELECT league_shortcut, season_start_year, away_team_id,
           away_goals_ft, home_goals_ft
    FROM fact_match WHERE is_finished
),
standings AS (
    SELECT league_shortcut, season_start_year, team_id,
           COUNT(*) AS played,
           SUM(CASE WHEN gf > ga THEN 3 WHEN gf = ga THEN 1 ELSE 0 END) AS points,
           SUM(gf) - SUM(ga) AS goal_diff,
           SUM(gf) AS goals_for
    FROM team_match
    GROUP BY 1, 2, 3
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (
               PARTITION BY league_shortcut, season_start_year
               ORDER BY points DESC, goal_diff DESC, goals_for DESC) AS position
    FROM standings
)
SELECT r.league_shortcut, r.season_start_year, t.team_name AS champion,
       r.points, r.goal_diff, r.goals_for
FROM ranked r JOIN dim_team t USING (team_id)
WHERE r.position = 1
ORDER BY r.league_shortcut, r.season_start_year;



-- Task 2: result split per season

SELECT league_shortcut, season_start_year, COUNT(*) AS matches,
       ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1) AS home_win_pct,
       ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1) AS draw_pct,
       ROUND(100.0 * AVG((home_goals_ft < away_goals_ft)::int), 1) AS away_win_pct
FROM fact_match
WHERE is_finished
GROUP BY 1, 2
ORDER BY 1, 2;


-- Task 3: home advantage with and without fans (bl1)

SELECT CASE
         WHEN season_start_year = 2019 AND kickoff_utc >= '2020-05-16'
              THEN '2 closed doors: 2019/20 restart'
         WHEN season_start_year = 2020
              THEN '3 mostly closed: 2020/21'
         WHEN season_start_year < 2020
              THEN '1 with fans: 2010 to 2019/20 pause'
         ELSE '4 with fans: 2021/22 to 2025/26'
       END AS period,
       COUNT(*) AS matches,
       ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1) AS home_win_pct,
       ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1) AS draw_pct,
       ROUND(100.0 * AVG((home_goals_ft < away_goals_ft)::int), 1) AS away_win_pct,
       ROUND(AVG(home_goals_ft - away_goals_ft), 2) AS avg_home_goal_edge
FROM fact_match
WHERE league_shortcut = 'bl1' AND is_finished
GROUP BY 1
ORDER BY 1;

-- Task 4a: goals per match per season

SELECT league_shortcut, season_start_year,
       COUNT(*) AS matches,
       SUM(home_goals_ft + away_goals_ft) AS total_goals,
       ROUND(AVG(home_goals_ft + away_goals_ft), 2) AS goals_per_match
FROM fact_match
WHERE is_finished
GROUP BY 1, 2
ORDER BY 1, 2;

-- Task 4a: goals per match per season

SELECT CASE WHEN minute IS NULL THEN '0 unknown minute'
            WHEN minute <= 15 THEN '1: minutes 0-15'
            WHEN minute <= 30 THEN '2: minutes 16-30'
            WHEN minute <= 45 THEN '3: minutes 31-45'
            WHEN minute <= 60 THEN '4: minutes 46-60'
            WHEN minute <= 75 THEN '5: minutes 61-75'
            WHEN minute <= 90 THEN '6: minutes 76-90'
            ELSE '7: after minute 90'
       END AS time_slice,
       COUNT(*) AS goals,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct_of_goals
FROM fact_goal
GROUP BY 1
ORDER BY 1;

-- Task 5: halftime leader outcomes

WITH ht AS (
    SELECT CASE WHEN home_goals_ht > away_goals_ht THEN 'home'
                WHEN home_goals_ht < away_goals_ht THEN 'away'
                ELSE 'level' END AS ht_leader,
           CASE WHEN home_goals_ft > away_goals_ft THEN 'home'
                WHEN home_goals_ft < away_goals_ft THEN 'away'
                ELSE 'draw' END AS ft_winner
    FROM fact_match
    WHERE is_finished
      AND home_goals_ht IS NOT NULL AND away_goals_ht IS NOT NULL
)
SELECT COUNT(*) AS matches_with_halftime_leader,
       COUNT(*) FILTER (WHERE ht_leader = ft_winner) AS leader_won,
       COUNT(*) FILTER (WHERE ft_winner = 'draw') AS leader_drew,
       COUNT(*) FILTER (WHERE ft_winner NOT IN ('draw', ht_leader)) AS trailing_team_won,
       ROUND(100.0 * COUNT(*) FILTER (WHERE ht_leader = ft_winner) / COUNT(*), 1)
           AS pct_leader_won
FROM ht
WHERE ht_leader <> 'level';


-- Task 6: biggest comebacks

WITH deficit AS (
    SELECT m.match_id, m.league_shortcut, m.season_start_year, m.matchday,
           th.team_name AS home_team, ta.team_name AS away_team,
           m.home_goals_ft, m.away_goals_ft,
           CASE WHEN m.home_goals_ft > m.away_goals_ft THEN 'home' ELSE 'away' END AS winner,
           MAX(CASE WHEN m.home_goals_ft > m.away_goals_ft
                    THEN g.score_away_after - g.score_home_after
                    ELSE g.score_home_after - g.score_away_after END) AS max_deficit
    FROM fact_match m
    JOIN fact_goal g ON g.match_id = m.match_id
    JOIN dim_team th ON th.team_id = m.home_team_id
    JOIN dim_team ta ON ta.team_id = m.away_team_id
    WHERE m.is_finished AND m.home_goals_ft <> m.away_goals_ft
    GROUP BY 1, 2, 3, 4, 5, 6, 7, 8, 9
)
SELECT *
FROM deficit
WHERE max_deficit >= 2
ORDER BY max_deficit DESC, season_start_year, matchday
LIMIT 15;

-- Task 6: biggest comebacks (see data-quality note)

WITH last_goal AS (
    SELECT DISTINCT ON (match_id) match_id, score_home_after, score_away_after
    FROM fact_goal
    ORDER BY match_id, score_home_after + score_away_after DESC, goal_id DESC
)
SELECT CASE
         WHEN l.match_id IS NULL AND m.home_goals_ft + m.away_goals_ft = 0
              THEN '1 goalless, no goal rows (ok)'
         WHEN l.match_id IS NULL
              THEN '2 goals scored but no goal rows'
         WHEN l.score_home_after = m.home_goals_ft
              AND l.score_away_after = m.away_goals_ft
              THEN '3 last goal matches final score (ok)'
         WHEN l.score_home_after + l.score_away_after
              < m.home_goals_ft + m.away_goals_ft
              THEN '4 goal list incomplete'
         ELSE '5 goal scores contradict final score'
       END AS status,
       COUNT(*) AS matches,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM fact_match m
LEFT JOIN last_goal l ON l.match_id = m.match_id
WHERE m.is_finished
GROUP BY 1
ORDER BY 1;


-- Task 7: late goals (after minute 85) that changed the result


WITH reliable AS (
    SELECT m.match_id
    FROM fact_match m
    JOIN (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY 1) g
      ON g.match_id = m.match_id
    WHERE m.is_finished
      AND g.n = m.home_goals_ft + m.away_goals_ft
      AND EXISTS (SELECT 1 FROM fact_goal x
                  WHERE x.match_id = m.match_id
                    AND x.score_home_after = m.home_goals_ft
                    AND x.score_away_after = m.away_goals_ft)
),
goals AS (
    SELECT g.match_id, g.minute,
           g.score_home_after AS h, g.score_away_after AS a,
           LAG(g.score_home_after, 1, 0::smallint) OVER w AS h_prev,
           LAG(g.score_away_after, 1, 0::smallint) OVER w AS a_prev
    FROM fact_goal g
    WHERE g.match_id IN (SELECT match_id FROM reliable)
    WINDOW w AS (PARTITION BY g.match_id
                 ORDER BY g.score_home_after + g.score_away_after, g.goal_id)
)
SELECT CASE WHEN SIGN(h_prev - a_prev) = 0
            THEN 'goal broke a tie (late go-ahead goal)'
            ELSE 'late equalizer (leader lost the lead)' END AS late_goal_type,
       COUNT(*) AS goals,
       COUNT(DISTINCT match_id) AS matches
FROM goals
WHERE minute > 85
  AND SIGN(h - a) <> SIGN(h_prev - a_prev)
GROUP BY 1
ORDER BY 1;


-- Task 8: top 10 scorers per season

WITH scorer_goals AS (
    SELECT m.season_start_year, g.scorer_id,
           MAX(g.scorer_name) AS scorer_name,
           COUNT(*) AS goals,
           COUNT(*) FILTER (WHERE g.is_penalty) AS penalty_goals
    FROM fact_goal g
    JOIN fact_match m ON m.match_id = g.match_id
    WHERE m.league_shortcut = 'bl1'
      AND NOT g.is_own_goal
      AND g.scorer_id IS NOT NULL AND g.scorer_id <> 0
    GROUP BY m.season_start_year, g.scorer_id
),
ranked AS (
    SELECT *, ROW_NUMBER() OVER (PARTITION BY season_start_year
                                 ORDER BY goals DESC, scorer_name) AS rank_in_season
    FROM scorer_goals
)
SELECT season_start_year, rank_in_season, scorer_name, goals, penalty_goals,
       ROUND(100.0 * penalty_goals / goals, 1) AS penalty_share_pct
FROM ranked
WHERE rank_in_season <= 10
ORDER BY season_start_year, rank_in_season;




-- Task 10: matchdays with the most goals


SELECT league_shortcut, season_start_year, matchday,
       COUNT(*) AS matches,
       SUM(home_goals_ft + away_goals_ft) AS total_goals
FROM fact_match
WHERE is_finished
GROUP BY 1, 2, 3
ORDER BY total_goals DESC, league_shortcut, season_start_year, matchday
LIMIT 10;

-- Task 9a and -- Task 9b.

-- 9a, average attendance per stadium

SELECT v.stadium, v.city,
       COUNT(*) AS matches_with_attendance,
       ROUND(AVG(m.attendance)) AS avg_attendance
FROM fact_match m
JOIN dim_venue v ON v.venue_id = m.venue_id
WHERE m.attendance > 0
GROUP BY v.stadium, v.city
HAVING COUNT(*) >= 10
ORDER BY avg_attendance DESC
LIMIT 15;

-- 9b, correlation between attendance and home points

WITH base AS (
    SELECT venue_id, attendance,
           CASE WHEN home_goals_ft > away_goals_ft THEN 3
                WHEN home_goals_ft = away_goals_ft THEN 1 ELSE 0 END AS home_pts
    FROM fact_match
    WHERE is_finished AND attendance > 0 AND venue_id IS NOT NULL
),
rel AS (
    SELECT *, attendance / AVG(attendance) OVER (PARTITION BY venue_id) AS rel_att
    FROM base
)
SELECT COUNT(*) AS matches,
       ROUND(CORR(attendance, home_pts)::numeric, 3) AS corr_raw,
       ROUND(CORR(rel_att, home_pts)::numeric, 3) AS corr_vs_stadium_avg
FROM rel;




-- Task 11: team-seasons where computed points differ from the official table



SELECT v.league_shortcut, v.season_start_year, t.team_name,
       v.official_points, v.computed_points, v.points_diff
FROM table_validation v
JOIN dim_team t USING (team_id)
WHERE v.points_diff <> 0
ORDER BY 1, 2, 3;



-- Task 12: goal rows vs goals in final score


SELECT CASE
         WHEN COALESCE(g.n, 0) = m.home_goals_ft + m.away_goals_ft
              THEN '1 goal rows = goals in score (ok)'
         WHEN COALESCE(g.n, 0) = 0
              THEN '2 no goal rows at all'
         WHEN g.n < m.home_goals_ft + m.away_goals_ft
              THEN '3 fewer goal rows than goals'
         ELSE '4 more goal rows than goals'
       END AS status,
       COUNT(*) AS matches,
       ROUND(100.0 * COUNT(*) / SUM(COUNT(*)) OVER (), 1) AS pct
FROM fact_match m
LEFT JOIN (SELECT match_id, COUNT(*) AS n FROM fact_goal GROUP BY 1) g
       ON g.match_id = m.match_id
WHERE m.is_finished
GROUP BY 1
ORDER BY 1;



