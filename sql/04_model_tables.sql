-- 04_model_tables.sql : tables written by the Elo model (safe to run many times).

CREATE TABLE IF NOT EXISTS model_params (
    id            INT PRIMARY KEY CHECK (id = 1),
    k             NUMERIC(6,2) NOT NULL,
    home_bonus    NUMERIC(6,2) NOT NULL,
    draw_margin   NUMERIC(6,2) NOT NULL,
    goal_scale    NUMERIC(6,3) NOT NULL,
    mu_home       NUMERIC(6,3) NOT NULL,
    mu_away       NUMERIC(6,3) NOT NULL,
    train_seasons VARCHAR(20) NOT NULL,
    test_seasons  VARCHAR(20) NOT NULL,
    train_brier   NUMERIC(7,5),
    fitted_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS model_metrics (
    league_scope VARCHAR(10) NOT NULL,
    model        VARCHAR(20) NOT NULL,
    n_matches    INT NOT NULL,
    brier        NUMERIC(7,5) NOT NULL,
    accuracy     NUMERIC(7,5) NOT NULL,
    PRIMARY KEY (league_scope, model)
);

CREATE TABLE IF NOT EXISTS model_calibration (
    league_scope  VARCHAR(10) NOT NULL,
    outcome_class VARCHAR(10) NOT NULL,
    bucket        SMALLINT NOT NULL,
    n             INT NOT NULL,
    mean_pred     NUMERIC(6,4) NOT NULL,
    actual_freq   NUMERIC(6,4) NOT NULL,
    PRIMARY KEY (league_scope, outcome_class, bucket)
);

-- Latest Elo rating of every team.
CREATE OR REPLACE VIEW v_current_elo AS
SELECT DISTINCT ON (e.team_id)
       e.team_id, t.team_name, m.league_shortcut,
       e.rating_after AS rating, m.kickoff_utc AS as_of
FROM elo_rating e
JOIN fact_match m ON m.match_id = e.match_id
JOIN dim_team t ON t.team_id = e.team_id
ORDER BY e.team_id, m.kickoff_utc DESC, e.match_id DESC;
