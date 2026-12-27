# Bundesliga Match Intelligence

Elo ratings, season simulations and the truth about home advantage, built on 16 seasons
(2010/11 to 2025/26) of 1. and 2. Bundesliga data from the free
[OpenLigaDB](https://api.openligadb.de/) API.

**Pipeline:** API -> raw JSON files -> PostgreSQL (dimensional model) -> data-quality gate ->
Elo model and Monte Carlo simulation -> Streamlit app.

## What the project answers

1. **Time Machine Table** - the league table after any matchday of any season.
2. **Team strength** - every club's Elo rating over 16 years.
3. **Home advantage** - home win rate per season, with fans against behind closed doors.
4. **Match predictor** - win / draw / loss probabilities and likely scorelines for any two teams.
5. **Title and relegation race** - simulated probabilities after every matchday.

Football in one paragraph: 18 clubs play each other home and away (34 matches each, 306 per
season). A win gives 3 points, a draw 1. The club with most points is champion. The bottom
three go down to the 2. Bundesliga and the top of that league go up.

## Setup

Requirements: Python 3.10+ and PostgreSQL 14+ (or Docker).

```bash
# 1. install packages
pip install -r requirements.txt

# 2. database settings
copy .env.example .env        # Windows   (Linux/Mac: cp .env.example .env)
# edit .env and put your own database URL and password in it

# 3. build everything (offline: uses the raw files in data/raw and data/raw_tables)
python -m src.pipeline --mode full --offline
```

Without Docker, create an empty database in PostgreSQL first (use a lowercase name such as
`capstone`). With Docker: `docker compose up -d` using the `docker-compose.yml` of the brief.

## Commands

| What | Command |
|---|---|
| Full rebuild from raw files (no API calls) | `python -m src.pipeline --mode full --offline` |
| Full rebuild, downloading missing files | `python -m src.pipeline --mode full` |
| Incremental update (new or changed data only) | `python -m src.pipeline --mode incremental` |
| Streamlit app | `python -m streamlit run app/streamlit_app.py` |
| Tests | `python -m pytest -v` |
| SQL tasks 13-17 | `python -m src.analysis tasks` |
| EXPLAIN ANALYZE, before / after indexes (Task 18) | `python -m src.analysis explain` |
| Generate data dictionary and results appendix | `python -m src.make_docs` |

The raw API responses were first downloaded with the extract step (`data/raw/` holds 32 match
files, `data/raw_tables/` the 32 official tables). They are git-ignored; the pipeline rebuilds
the whole database from them without calling the API again.

## Pipeline design

`python -m src.pipeline` runs, in order: schema -> extract -> transform and load ->
official-table validation -> data-quality checks -> mart refresh (Elo, simulation).

* **Raw layer** - every API response is saved to `data/raw/` first.
* **Idempotent loads** - `INSERT ... ON CONFLICT` upserts. Goals of a match are deleted and
  re-inserted inside one transaction because volunteers edit them. Running the pipeline twice
  gives identical row counts.
* **Incremental mode** - finished historical seasons are skipped; the latest and any
  incomplete season is fetched again and loaded only when `lastUpdateDateTime` or the match
  count changed.
* **Run log** - every step and attempt writes a row to `etl_run_log`.
* **Data-quality rules** - 16 rules stored in `dq_results` on every run. 11 have severity
  ERROR (a failure stops the pipeline before the mart refresh); 5 are WARN rules that document
  known problems of the volunteer-entered source data.
* **Retries** - every step is retried 3 times with a growing wait, using a small runner written
  for this project (the brief allows this instead of Prefect). A failed data-quality rule is
  not retried.
* **Secrets** - the database URL is in `.env` (git-ignored); `.env.example` is committed.

## Project structure

```
app/streamlit_app.py     Streamlit app (7 pages, reads SQL only, @st.cache_data)
src/extract/             API calls and raw files
src/transform/           flatten JSON, parse scores by result name
src/load/                schema, upserts, official-table validation
src/quality/             data-quality rules
src/models/              Elo model, simulation, match predictor
src/pipeline.py          one-command pipeline
src/analysis.py          SQL tasks 13-18 runner
src/make_docs.py         documentation generator
sql/01_schema.sql        tables and view
sql/02_indexes.sql       indexes
sql/03_analysis_queries.sql  SQL tasks 1-12 (and 13-18 appended)
sql/03b_tasks_13_to_18.sql   SQL tasks 13-18 (runnable)
sql/04_model_tables.sql  model output tables
tests/                   pytest suite (56 tests)
docs/                    report, ER diagram, data dictionary, result files
```

## Data notes (details in `docs/report.md`)

* All 32 league-seasons have exactly 306 finished matches.
* One league-season (2. Bundesliga 2010/11) labels results with `resultTypeID` 0, so results
  are identified by `resultName`.
* The official-table endpoint returns 0 points for every team in the 2. Bundesliga 2010/11;
  the other 558 of 576 team-seasons match exactly.
* Attendance is missing for 74% of matches, 12% of goals have no minute, and 3.7% of matches
  have a goal list that does not match the final score.

## Demo walkthrough (10 minutes)

1. **Data (2 min)** - Data Health page: run log, 16 quality rules, the 18 validation
   exceptions and why they exist.
2. **Time Machine (1 min)** - pick 2023/24 and drag the matchday slider.
3. **Home Advantage Lab (2 min)** - 2020/21 highlighted; closed-doors table.
4. **Team Profile (1 min)** - Elo curve of one club over 16 years.
5. **Match Predictor (2 min)** - two clubs: probabilities and scoreline heatmap.
6. **Title Race (1 min)** - probabilities across a season.
7. **Model Report Card (1 min)** - Brier score against the baseline, calibration chart, limits.

## Limitations

Elo only knows past results (no injuries, transfers or line-ups); draws are hard to predict;
the simulation keeps ratings fixed during a simulated season; closed-door matches are identified
by date because attendance is mostly missing.
