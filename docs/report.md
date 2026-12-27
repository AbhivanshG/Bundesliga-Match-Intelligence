# Bundesliga Match Intelligence - Report

## 1. Summary

The project collected 16 seasons (2010/11 to 2025/26) of 1. and 2. Bundesliga matches and goals
from OpenLigaDB: 32 league-seasons, 9,792 matches, 27,982 goals. The data is stored in
PostgreSQL, checked against the official tables, analysed with 18 SQL tasks, turned into an Elo
rating model, tested on seasons the model never saw, and used for a Monte Carlo season
simulation. Everything is available in a 7-page Streamlit app.

Main findings:

* The rebuilt league tables agree with the official ones for 558 of 576 team-seasons. The 18
  exceptions are all one league-season where the source table is empty (section 4).
* Home advantage is real but not constant: the home win rate averages about 45%. It collapsed
  in the 82 matches played behind closed doors after the 2019/20 restart (31.7%), but stayed
  close to normal in 2020/21 (42.2%).
* The Elo model beats a naive baseline on test seasons (Brier 0.6169 against 0.6509) and
  picks the right result 48.2% of the time against 43.4%.

## 2. Workflow

1. **Extract** - 32 calls (2 leagues x 16 seasons) with 1 second between calls; every response
   saved to `data/raw/`. Another 32 calls fetched the official tables.
2. **Transform** - nested JSON flattened into rows; scores read by `resultName`.
3. **Load** - dimensions and facts upserted into PostgreSQL; goals replaced as a set per match.
4. **Validate** - official points against points rebuilt from matches; 16 data-quality rules.
5. **Model** - Elo ratings, parameter fit on 2010-2018, backtest on 2019-2025.
6. **Simulate** - 10,000 simulated seasons per matchday with numpy.
7. **Present** - Streamlit app reading only from SQL.

## 3. Schema design

See `docs/er_diagram.png` and `docs/data_dictionary.md`. The model has three dimensions
(`dim_league`, `dim_team`, `dim_venue`), two facts (`fact_match`, `fact_goal`), analytics tables
(`table_validation`, `elo_rating`, `sim_results`, `model_*`), two pipeline tables (`etl_run_log`,
`dq_results`) and a view `fact_team_match` with two rows per match for streaks and rolling form.
Every table has a primary key; matches have foreign keys to league, teams and venue, a CHECK
that home and away team differ, and a UNIQUE constraint on (league, season, home, away).

## 4. Data challenges and how they were handled

| Finding | Evidence | Handling |
|---|---|---|
| One league-season uses `resultTypeID` 0 for every result (2. Bundesliga 2010/11, 612 results) | Inspection of 9,792 matches | Results are identified by `resultName` (Endergebnis, Halbzeit, Halbzeitergebnis), never by type ID |
| Official table empty for 2. Bundesliga 2010/11 | All 18 teams show 0 official points; rebuilt points are plausible (Hertha BSC 74) | Documented exception in the data-quality rule and the app; classified as an upstream gap |
| 1 empty placeholder goal | goalID 4140, null scores | Skipped and logged |
| Goal lists disagree with final scores in 3.7% of matches | 152 matches (1.6%) have no goal rows, 112 have fewer rows than goals, 103 have more | WARN rule; goal-level analyses use only matches with consistent goal data |
| Swapped running scores | Match 10173 (Wolfsburg 0-3 Dortmund) stores 2-0 and 3-0 instead of 0-2 and 0-3; 15 matches contradict their final score | Excluded from comeback and late-goal queries; WARN rule |
| Attendance mostly missing | 7,220 of 9,792 matches (74%) have none; zeros appear in a normal season | Closed-door matches identified by date, not attendance |
| 12% of goals have no minute | 3,360 goals | Reported as "unknown minute" |
| Same stadium under several IDs and spellings | 274 venue rows | Stadium analysis merges spellings by normalised name |

## 5. Key insights from the SQL analysis

**Champions (Task 1).** Bayern München won the 1. Bundesliga in all but three seasons:
Dortmund in 2010/11 and 2011/12 and Leverkusen in 2023/24 (90 points).

**Home advantage (Tasks 2 and 3).** Average home / draw / away split is roughly 45 / 24 / 31%.
The lowest home win rate of any season is 2024/25 (38.6%), followed by 2019/20 (40.2%).

| Period (1. Bundesliga) | Matches | Home win % | Away win % | Avg home goal edge |
|---|---|---|---|---|
| With fans, 2010 to 2019/20 pause | 2,978 | 45.6 | 30.3 | +0.37 |
| Closed doors, 2019/20 restart | 82 | 31.7 | 45.1 | -0.24 |
| Mostly closed, 2020/21 | 306 | 42.2 | 31.4 | +0.32 |
| With fans, 2021/22 to 2025/26 | 1,530 | 44.1 | 31.0 | +0.36 |

Crowds are one possible explanation for the 2019/20 restart, but not the only one: teams played
nine matchdays in about six weeks after a long break. 2020/21 shows almost no drop, so the
evidence that crowds drive home advantage is mixed. A season has only 306 matches, so a season's
rate can move about 3 points by chance.

**Scoring (Task 4).** The 1. Bundesliga averages 3.03 goals per match (lowest 2.75 in 2014/15,
highest 3.24 in 2025/26); every season since 2018/19 is at 3.0 or above. Goals become more frequent as a match goes
on: of goals with a known minute, 13.0% fall in minutes 0-15 and 19.7% in minutes 76-90, with a
further 3.0% after minute 90.

**Halftime (Tasks 5 and 6).** Of 5,744 matches with a halftime leader, the leader won 73.7%,
drew 18.2% and lost 8.1%. The biggest comeback in the data is from 3 goals down: the first
query found 8 such matches, one of which was a data-entry error (match 10173, section 4), leaving 7.

**Late drama (Task 7).** In matches with consistent goal data, 1,130 goals after minute 85
changed the state of the match: 593 broke a tie and 537 were equalizers.

**Scorers (Task 8).** Lewandowski was the top scorer in 7 of 16 seasons, with 41 goals in
2020/21; Kane led in the last three. About 11% of the top-10 scorers' goals were penalties.
Totals can be slightly low because of the missing goal records.

**Attendance (Task 9).** Dortmund's stadium has the highest average attendance (about 76,000 to
80,000). The correlation between attendance and home points is weak (0.098) and zero (-0.001)
once each match is compared with its own stadium's average (2,546 matches).

**Biggest matchday (Task 10).** 46 goals on matchday 32 of the 2020/21 2. Bundesliga; in the
1. Bundesliga, matchday 32 of 2022/23 and matchday 9 of 2023/24 tie with 42.

Results of Tasks 13 to 18 (streaks, rolling form, promoted teams, Elo peaks, Elo favourites and
the EXPLAIN ANALYZE comparison) are in `docs/results_tasks_13_18.md`.

## 6. Elo model and honest test

* Ratings start at 1500 (a team promoted from the 2. Bundesliga starts at the 1. Bundesliga
  average) and are updated after each match in kickoff order, with a goal-difference multiplier.
* Parameters were fitted only on seasons 2010 to 2018 (2010 as burn-in): K = 15, home bonus =
  60 rating points, draw margin = 110. Seasons 2019 to 2025 (4,284 matches) were never used for
  tuning.
* **No leakage:** a rating used to predict a match only uses earlier matches. A pytest scrambles
  the target match and every later match and checks that no earlier rating changes.

| Test seasons, both leagues | Brier score (lower is better) | Accuracy |
|---|---|---|
| Elo model | 0.6169 | 48.2% |
| Naive baseline (historical home / draw / away rates) | 0.6509 | 43.4% |

Where the model works: it ranks teams sensibly and beats the baseline on unseen matches. Where it
does not: draws are rarely the most likely outcome, so draw predictions are the weakest; Elo
ignores injuries, transfers and line-ups; and one match contains much luck. The calibration
chart is on the Model Report Card page.

## 7. Season simulation

For any matchday the remaining fixtures are simulated 10,000 times with Poisson goals whose means
come from the Elo ratings (fully vectorised with numpy). Results for the latest season in both
leagues and for two earlier seasons of the 1. Bundesliga are stored in `sim_results`
(2,520 rows). Title probabilities sum to 1 in every simulation (a data-quality rule). Ratings
are held fixed within a simulated season, which slightly understates uncertainty.

## 8. Performance evidence (Task 18)

`python -m src.analysis explain` times the rolling-form query (Task 14) with
`EXPLAIN (ANALYZE, BUFFERS)` without and with the indexes of `sql/02_indexes.sql`. The timings and
scan types are in `docs/results_tasks_13_18.md`, the full plans in `docs/results/`. The tables
are small (9,792 matches), so the gain is modest; it grows with table size.

## 9. Pipeline engineering and tests

* One command: `python -m src.pipeline`; modes `full`, `incremental` and `--offline`.
* Running the pipeline twice leaves every row count unchanged (idempotent upserts).
* `etl_run_log` records every step; `dq_results` stores 16 rules per run (11 ERROR rules pass;
  5 WARN rules report 367, 15, 3,360, 7,220 and 0 failing rows).
* 56 pytest tests: parsers, cleaning helpers, upsert SQL, quality rules, Elo mechanics and
  leakage, simulation, SQL results checked against hand-calculated values and every Streamlit
  page rendering headless.

## 10. Recommendations

1. **Treat Elo as a solid baseline, not a final predictor.** Add squad information before using
   it for money decisions; do not trust its draw probabilities.
2. **Do not explain the home-advantage drop by crowds alone.** The 2019/20 restart and 2020/21
   tell different stories; more matches with reliable attendance are needed.
3. **Fix the source data entry.** Require a goal list that matches the final score, and a
   minute for every goal; today 3.7% of matches and 12% of goals are affected.
4. **Keep the data-quality gate.** The pipeline caught every known problem and documented it
   instead of hiding it.

## 11. Screenshots to add

`etl_run_log` and `dq_results` (Data Health page or pgAdmin), two pipeline runs with identical
row counts, the 7 app pages, `pytest` output (56 passed), and the Task 18 timings.

**Promoted teams (Task 15).** The correlation between a promoted team's 2. Bundesliga Elo and its
first-season points in the 1. Bundesliga is -0.035 (32 team-seasons): the lower-league rating
does not predict top-league results, because the two leagues' ratings are not comparable.

**Elo favourites (Task 17).** On the 4,284 test matches the Elo favourite won 48.2% (51.8% in the
1. Bundesliga, 44.6% in the 2. Bundesliga), 25.4% were draws and the underdog won 26.4%.

**Index (Task 18).** On the rolling-form query the median time fell from 2.61 ms to 2.16 ms
(1.2x). The table has only 9,792 matches, so the gain is small; it grows with table size.