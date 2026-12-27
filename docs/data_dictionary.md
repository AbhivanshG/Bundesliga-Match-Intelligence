# Data dictionary

Generated from the live PostgreSQL database by `python -m src.make_docs`.

## dim_league

The two leagues: 1. Bundesliga (bl1, tier 1) and 2. Bundesliga (bl2, tier 2).

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| league_shortcut | character varying(10) | no | PK | bl1 or bl2 |
| league_name | character varying(100) | no |  |  |
| tier | smallint | no |  | 1 or 2 |

## dim_team

One row per club, with its latest name.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| team_id | integer | no | PK | teamId from the API |
| team_name | character varying(100) | no |  | latest club name |
| short_name | character varying(50) | yes |  |  |
| icon_url | character varying(300) | yes |  |  |

## dim_venue

Stadiums. The API gives the same stadium several IDs and spellings over the years.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| venue_id | integer | no | PK | locationID from the API |
| city | character varying(100) | yes |  |  |
| stadium | character varying(150) | yes |  |  |

## fact_match

One row per match (9,792): teams, halftime and full-time score, attendance, kickoff.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| match_id | integer | no | PK | matchID from the API |
| league_shortcut | character varying(10) | no | FK | league of the match |
| season_start_year | smallint | no |  | 2024 means season 2024/25 |
| matchday | smallint | no |  | 1 to 34 |
| kickoff_utc | timestamp with time zone | no |  | kickoff time in UTC |
| home_team_id | integer | no | FK | home team (team1 in the API) |
| away_team_id | integer | no | FK | away team (team2 in the API) |
| home_goals_ht | smallint | yes |  | home goals at halftime, NULL if missing |
| away_goals_ht | smallint | yes |  |  |
| home_goals_ft | smallint | yes |  | home goals at full time (result named Endergebnis) |
| away_goals_ft | smallint | yes |  |  |
| is_finished | boolean | no |  | matchIsFinished from the API |
| attendance | integer | yes |  | numberOfViewers, missing for about 74% of matches |
| venue_id | integer | yes | FK |  |
| last_update_utc | timestamp with time zone | yes |  | lastUpdateDateTime, used for incremental loads |

## fact_goal

One row per goal with the running score after the goal. Replaced as a set per match on every load.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| goal_id | integer | no | PK | goalID from the API |
| match_id | integer | no | FK |  |
| minute | smallint | yes |  | matchMinute, NULL for about 12% of goals |
| scorer_id | integer | yes |  |  |
| scorer_name | character varying(100) | yes |  |  |
| score_home_after | smallint | no |  | home goals after this goal |
| score_away_after | smallint | no |  |  |
| is_penalty | boolean | no |  |  |
| is_own_goal | boolean | no |  |  |
| is_overtime | boolean | no |  | goal in added time |

## etl_run_log

One row per pipeline step and attempt: start, end, status, rows, error.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| run_id | bigint | no | PK |  |
| pipeline_step | character varying(100) | no |  |  |
| started_at | timestamp with time zone | no |  |  |
| finished_at | timestamp with time zone | yes |  |  |
| status | character varying(20) | no |  | RUNNING, SUCCESS or FAILED |
| rows_extracted | integer | yes |  |  |
| rows_loaded | integer | yes |  |  |
| watermark | text | yes |  | newest lastUpdateDateTime seen by the step |
| error_message | text | yes |  |  |

## dq_results

Outcome of every data-quality rule on every pipeline run.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| check_id | bigint | no | PK |  |
| run_id | bigint | yes | FK |  |
| rule_name | character varying(150) | no |  |  |
| table_name | character varying(100) | no |  |  |
| severity | character varying(10) | no |  | ERROR stops the pipeline before the mart refresh, WARN only reports |
| passed | boolean | no |  |  |
| failed_rows | integer | no |  | number of rows that break the rule |
| checked_at | timestamp with time zone | no |  |  |

## table_validation

Official API table points against points rebuilt from fact_match, per team-season.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| league_shortcut | character varying(10) | no | PK |  |
| season_start_year | smallint | no | PK |  |
| team_id | integer | no | PK |  |
| official_points | integer | no |  | points in the API table (getbltable) |
| computed_points | integer | no |  | points rebuilt from fact_match |
| points_diff | integer | no |  | computed minus official |

## elo_rating

Elo rating of a team before and after each of its matches (two rows per match).

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| team_id | integer | no | FK/PK |  |
| match_id | integer | no | FK/PK |  |
| rating_before | numeric | no |  | rating used to predict the match (earlier matches only) |
| rating_after | numeric | no |  | rating after the result |
| k_factor | numeric | no |  | effective K = K x goal-difference multiplier |

## sim_results

Monte Carlo season simulation: expected points and title / top-4 / relegation probabilities.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| league_shortcut | character varying(10) | no | PK |  |
| season_start_year | smallint | no | PK |  |
| as_of_matchday | smallint | no | PK | last matchday treated as played (0 = before the season) |
| team_id | integer | no | PK |  |
| expected_points | numeric | no |  | mean final points over the simulations |
| p_title | numeric | no |  | share of simulations finishing first |
| p_top4 | numeric | no |  | share finishing in the top 4 |
| p_relegation | numeric | no |  | share finishing in the bottom 3 |
| n_sims | integer | no |  | number of simulations (10,000) |
| run_at | timestamp with time zone | no |  |  |

## model_params

The single set of Elo and goal-model parameters fitted on the training seasons.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| id | integer | no | PK |  |
| k | numeric | no |  | Elo K factor fitted on 2010-2018 |
| home_bonus | numeric | no |  | home advantage in rating points |
| draw_margin | numeric | no |  | rating-difference width of the draw zone |
| goal_scale | numeric | no |  | how strongly the rating gap changes expected goals |
| mu_home | numeric | no |  |  |
| mu_away | numeric | no |  |  |
| train_seasons | character varying(20) | no |  |  |
| test_seasons | character varying(20) | no |  |  |
| train_brier | numeric | yes |  |  |
| fitted_at | timestamp with time zone | no |  |  |

## model_metrics

Backtest on the test seasons: Brier score and accuracy of the Elo model and the naive baseline.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| league_scope | character varying(10) | no | PK |  |
| model | character varying(20) | no | PK |  |
| n_matches | integer | no |  |  |
| brier | numeric | no |  | multi-class Brier score (lower is better) |
| accuracy | numeric | no |  |  |

## model_calibration

Predicted probability buckets against the actual frequency (test seasons).

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| league_scope | character varying(10) | no | PK |  |
| outcome_class | character varying(10) | no | PK |  |
| bucket | smallint | no | PK | probability bucket 0..9 (0 = 0-10%) |
| n | integer | no |  |  |
| mean_pred | numeric | no |  |  |
| actual_freq | numeric | no |  |  |

## fact_team_match

View: two rows per finished match, one for each team (used for streaks and rolling form).

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| match_id | integer | yes |  |  |
| league_shortcut | character varying(10) | yes |  |  |
| season_start_year | smallint | yes |  |  |
| matchday | smallint | yes |  |  |
| kickoff_utc | timestamp with time zone | yes |  |  |
| team_id | integer | yes |  |  |
| opponent_id | integer | yes |  |  |
| is_home | boolean | yes |  |  |
| goals_for | smallint | yes |  |  |
| goals_against | smallint | yes |  |  |
| points | integer | yes |  |  |

## v_current_elo

View: latest Elo rating of every team.

| Column | Type | Null | Key | Description |
|---|---|---|---|---|
| team_id | integer | yes |  |  |
| team_name | character varying(100) | yes |  |  |
| league_shortcut | character varying(10) | yes |  |  |
| rating | numeric | yes |  |  |
| as_of | timestamp with time zone | yes |  |  |
