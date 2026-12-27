-- 02_indexes.sql : indexes on the columns we join and filter on.
-- Partial indexes (WHERE is_finished) match the filter of the fact_team_match view.
-- Safe to run many times.

CREATE INDEX IF NOT EXISTS idx_fact_match_home_team_kickoff
    ON fact_match (home_team_id, kickoff_utc) WHERE is_finished;
CREATE INDEX IF NOT EXISTS idx_fact_match_away_team_kickoff
    ON fact_match (away_team_id, kickoff_utc) WHERE is_finished;
CREATE INDEX IF NOT EXISTS idx_fact_match_league_season_matchday
    ON fact_match (league_shortcut, season_start_year, matchday);
CREATE INDEX IF NOT EXISTS idx_fact_goal_match
    ON fact_goal (match_id);
CREATE INDEX IF NOT EXISTS idx_elo_rating_match
    ON elo_rating (match_id);
CREATE INDEX IF NOT EXISTS idx_sim_results_team
    ON sim_results (team_id);

ANALYZE fact_match;
ANALYZE fact_goal;
ANALYZE elo_rating;
