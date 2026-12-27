"""Bundesliga Match Intelligence - Streamlit app.

Run from the project folder:  streamlit run app/streamlit_app.py

The app reads ONLY from PostgreSQL (never from the API). Every query is cached
with @st.cache_data.
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import streamlit as st  # noqa: E402
from sqlalchemy import text  # noqa: E402

from src.config import get_engine  # noqa: E402
from src.models.predict import most_likely_scorelines, scoreline_matrix, win_draw_loss  # noqa: E402

st.set_page_config(page_title="Bundesliga Match Intelligence", layout="wide")

LEAGUES = {"bl1": "1. Bundesliga", "bl2": "2. Bundesliga"}
PAGES = [
    "Time Machine Table",
    "Team Profile",
    "Match Predictor",
    "Title Race",
    "Home Advantage Lab",
    "Model Report Card",
    "Data Health",
]


# ------------------------------------------------------------------ database helpers
@st.cache_resource
def engine():
    """One database connection pool for the whole app."""
    return get_engine()


@st.cache_data(ttl=600)
def query(sql, params=None):
    """Run a SQL query and return a DataFrame (cached for 10 minutes)."""
    with engine().connect() as conn:
        return pd.read_sql(text(sql), conn, params=params or {})


def season_label(year):
    return f"{year}/{str(int(year) + 1)[2:]}"


def league_select(container=st, key=None, label="League"):
    return container.selectbox(label, list(LEAGUES), format_func=LEAGUES.get, key=key)


# ------------------------------------------------------------------ page 1
def page_time_machine():
    st.header("Time Machine Table")
    st.caption("The league table as it stood after any matchday of any season, "
               "rebuilt from the match results (3 points for a win, 1 for a draw).")
    c1, c2, c3 = st.columns([1, 1, 2])
    league = league_select(c1)
    seasons = query("SELECT DISTINCT season_start_year FROM fact_match "
                    "WHERE league_shortcut = :l ORDER BY 1 DESC", {"l": league})
    season = c2.selectbox("Season", seasons["season_start_year"].tolist(), format_func=season_label)
    matchday = c3.slider("As of matchday", 1, 34, 34)
    table = query(
        """
        SELECT ROW_NUMBER() OVER (ORDER BY SUM(f.points) DESC,
                                  SUM(f.goals_for - f.goals_against) DESC,
                                  SUM(f.goals_for) DESC) AS pos,
               t.team_name AS team, COUNT(*) AS played,
               SUM((f.points = 3)::int) AS won, SUM((f.points = 1)::int) AS drawn,
               SUM((f.points = 0)::int) AS lost,
               SUM(f.goals_for) AS goals_for, SUM(f.goals_against) AS goals_against,
               SUM(f.goals_for - f.goals_against) AS goal_diff, SUM(f.points) AS points
        FROM fact_team_match f JOIN dim_team t ON t.team_id = f.team_id
        WHERE f.league_shortcut = :l AND f.season_start_year = :s AND f.matchday <= :md
        GROUP BY t.team_id, t.team_name
        ORDER BY pos
        """, {"l": league, "s": int(season), "md": matchday})
    if table.empty:
        st.info("No finished matches for this selection.")
        return
    st.subheader(f"{LEAGUES[league]} {season_label(season)} after matchday {matchday}")
    st.dataframe(table, hide_index=True)
    leader = table.iloc[0]
    st.metric("Leader", leader["team"], f"{int(leader['points'])} points")


# ------------------------------------------------------------------ page 2
def page_team_profile():
    st.header("Team Profile")
    teams = query("SELECT team_id, team_name FROM dim_team ORDER BY team_name")
    names = teams["team_name"].tolist()
    default = names.index("FC Bayern München") if "FC Bayern München" in names else 0
    team_name = st.selectbox("Team", names, index=default)
    team_id = int(teams.loc[teams["team_name"] == team_name, "team_id"].iloc[0])

    current = query("SELECT rating FROM v_current_elo WHERE team_id = :t", {"t": team_id})
    if not current.empty:
        st.metric("Current Elo rating", f"{float(current['rating'].iloc[0]):.0f}")

    elo = query(
        """
        SELECT m.kickoff_utc AS kickoff, e.rating_after::float AS elo, m.league_shortcut AS league
        FROM elo_rating e JOIN fact_match m ON m.match_id = e.match_id
        WHERE e.team_id = :t ORDER BY m.kickoff_utc
        """, {"t": team_id})
    st.subheader("Elo rating over the years")
    if elo.empty:
        st.info("No Elo data for this team.")
    else:
        st.plotly_chart(px.line(elo, x="kickoff", y="elo", color="league",
                                labels={"kickoff": "", "elo": "Elo rating"}))

    split = query(
        """
        SELECT season_start_year AS season,
               CASE WHEN is_home THEN 'Home' ELSE 'Away' END AS venue,
               SUM(points) AS points
        FROM fact_team_match WHERE team_id = :t GROUP BY 1, 2 ORDER BY 1
        """, {"t": team_id})
    c1, c2 = st.columns(2)
    with c1:
        st.subheader("Home vs away points per season")
        if not split.empty:
            split["points"] = split["points"].astype(float)
            st.plotly_chart(px.bar(split, x="season", y="points", color="venue", barmode="group"))
    with c2:
        st.subheader("Last 10 results")
        last = query(
            """
            SELECT f.kickoff_utc::date AS date, f.league_shortcut AS league,
                   CASE WHEN f.is_home THEN 'Home' ELSE 'Away' END AS venue,
                   o.team_name AS opponent,
                   f.goals_for::text || '-' || f.goals_against::text AS score,
                   CASE WHEN f.points = 3 THEN 'W' WHEN f.points = 1 THEN 'D' ELSE 'L' END AS result
            FROM fact_team_match f JOIN dim_team o ON o.team_id = f.opponent_id
            WHERE f.team_id = :t ORDER BY f.kickoff_utc DESC LIMIT 10
            """, {"t": team_id})
        st.dataframe(last, hide_index=True)


# ------------------------------------------------------------------ page 3
def page_match_predictor():
    st.header("Match Predictor")
    st.caption("Win / draw / loss probabilities from the Elo model, and the most likely scorelines.")
    params_df = query("SELECT * FROM model_params")
    if params_df.empty:
        st.info("The Elo model has not been run yet.")
        return
    params = {k: float(v) for k, v in params_df.iloc[0].items()
              if k in ("home_bonus", "draw_margin", "goal_scale", "mu_home", "mu_away")}
    active_only = st.checkbox("Only teams that played in the latest season", value=True)
    teams = query(
        """
        SELECT team_name, league_shortcut AS league, rating::float AS rating
        FROM v_current_elo
        WHERE (:active = 0) OR as_of >= (SELECT MAX(kickoff_utc) FROM fact_match) - INTERVAL '30 days'
        ORDER BY rating DESC
        """, {"active": 1 if active_only else 0})
    if len(teams) < 2:
        st.info("Not enough teams with ratings.")
        return
    names = teams["team_name"].tolist()
    c1, c2 = st.columns(2)
    home = c1.selectbox("Home team", names, index=0)
    away = c2.selectbox("Away team", names, index=1)
    if home == away:
        st.warning("Pick two different teams.")
        return
    rating = dict(zip(teams["team_name"], teams["rating"]))
    r_home, r_away = rating[home], rating[away]
    st.write(f"Elo ratings: **{home}** {r_home:.0f} | **{away}** {r_away:.0f}")

    result = win_draw_loss(r_home, r_away, params)
    m1, m2, m3 = st.columns(3)
    m1.metric(f"{home} win", f"{result['home']:.1%}")
    m2.metric("Draw", f"{result['draw']:.1%}")
    m3.metric(f"{away} win", f"{result['away']:.1%}")

    matrix = scoreline_matrix(r_home, r_away, params, max_goals=6)
    st.subheader("Scoreline probabilities (%)")
    fig = px.imshow(matrix * 100, text_auto=".1f", color_continuous_scale="Blues",
                    labels={"x": f"{away} goals", "y": f"{home} goals", "color": "%"})
    st.plotly_chart(fig)
    top = most_likely_scorelines(matrix, n=3)
    st.write("Most likely scorelines: " + ", ".join(f"**{h}-{a}** ({p:.1%})" for h, a, p in top))


# ------------------------------------------------------------------ page 4
def page_title_race():
    st.header("Title Race")
    st.caption("Monte Carlo simulation: the remaining fixtures are played 10,000 times "
               "after every matchday (Poisson goals from the Elo ratings).")
    options = query("SELECT DISTINCT league_shortcut, season_start_year FROM sim_results "
                    "ORDER BY 1, 2 DESC")
    if options.empty:
        st.info("No simulation results yet. Run the pipeline first.")
        return
    c1, c2, c3 = st.columns(3)
    league = c1.selectbox("League", options["league_shortcut"].unique().tolist(),
                          format_func=LEAGUES.get)
    seasons = options.loc[options["league_shortcut"] == league, "season_start_year"].tolist()
    season = c2.selectbox("Season", seasons, format_func=season_label)
    metric = c3.radio("Probability of", ["Title", "Top 4", "Relegation"], horizontal=True)
    column = {"Title": "p_title", "Top 4": "p_top4", "Relegation": "p_relegation"}[metric]

    df = query(
        """
        SELECT s.as_of_matchday, t.team_name AS team, s.expected_points::float AS expected_points,
               s.p_title::float * 100 AS p_title, s.p_top4::float * 100 AS p_top4,
               s.p_relegation::float * 100 AS p_relegation
        FROM sim_results s JOIN dim_team t ON t.team_id = s.team_id
        WHERE s.league_shortcut = :l AND s.season_start_year = :s
        ORDER BY s.as_of_matchday
        """, {"l": league, "s": int(season)})
    top_teams = (df.groupby("team")[column].max().sort_values(ascending=False).head(6).index.tolist())
    chosen = st.multiselect("Teams", sorted(df["team"].unique()), default=top_teams)
    fig = px.line(df[df["team"].isin(chosen)], x="as_of_matchday", y=column, color="team",
                  labels={"as_of_matchday": "After matchday", column: f"{metric} probability (%)"})
    st.plotly_chart(fig)

    last = int(df["as_of_matchday"].max())
    md = st.slider("Probabilities as of matchday", 0, last, last)
    snapshot = df[df["as_of_matchday"] == md].drop(columns="as_of_matchday")
    snapshot = snapshot.sort_values([column, "expected_points"], ascending=False).round(1)
    st.dataframe(snapshot, hide_index=True)


# ------------------------------------------------------------------ page 5
def page_home_advantage():
    st.header("Home Advantage Lab")
    league = league_select()
    df = query(
        """
        SELECT season_start_year AS season, COUNT(*) AS matches,
               ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1)::float AS home_win_pct,
               ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1)::float AS draw_pct,
               ROUND(100.0 * AVG((home_goals_ft < away_goals_ft)::int), 1)::float AS away_win_pct
        FROM fact_match WHERE is_finished AND league_shortcut = :l GROUP BY 1 ORDER BY 1
        """, {"l": league})
    df["label"] = df["season"].map(season_label)
    df["group"] = df["season"].map(lambda s: "2020/21 (almost no fans)" if s == 2020 else "other seasons")
    fig = px.bar(df, x="label", y="home_win_pct", color="group",
                 color_discrete_map={"2020/21 (almost no fans)": "crimson", "other seasons": "steelblue"},
                 labels={"label": "Season", "home_win_pct": "Home win rate (%)"})
    fig.add_hline(y=float(df["home_win_pct"].mean()), line_dash="dot",
                  annotation_text="16-season average")
    st.plotly_chart(fig)
    low = df.loc[df["home_win_pct"].idxmin()]
    st.write(f"Lowest home win rate: **{low['label']}** ({low['home_win_pct']}%).")
    st.dataframe(df[["label", "matches", "home_win_pct", "draw_pct", "away_win_pct"]],
                 hide_index=True)

    st.subheader("With fans vs behind closed doors (1. Bundesliga)")
    st.caption("Attendance is missing for most matches, so closed-door matches are identified "
               "by date: the 2019/20 restart from 16 May 2020, and the 2020/21 season.")
    periods = query(
        """
        SELECT CASE WHEN season_start_year = 2019 AND kickoff_utc >= '2020-05-16'
                         THEN '2 closed doors: 2019/20 restart'
                    WHEN season_start_year = 2020 THEN '3 mostly closed: 2020/21'
                    WHEN season_start_year < 2020 THEN '1 with fans: 2010 to 2019/20 pause'
                    ELSE '4 with fans: 2021/22 to 2025/26' END AS period,
               COUNT(*) AS matches,
               ROUND(100.0 * AVG((home_goals_ft > away_goals_ft)::int), 1)::float AS home_win_pct,
               ROUND(100.0 * AVG((home_goals_ft = away_goals_ft)::int), 1)::float AS draw_pct,
               ROUND(100.0 * AVG((home_goals_ft < away_goals_ft)::int), 1)::float AS away_win_pct,
               ROUND(AVG(home_goals_ft - away_goals_ft), 2)::float AS avg_home_goal_edge
        FROM fact_match WHERE league_shortcut = 'bl1' AND is_finished GROUP BY 1 ORDER BY 1
        """)
    st.dataframe(periods, hide_index=True)


# ------------------------------------------------------------------ page 6
def page_report_card():
    st.header("Model Report Card")
    params = query("SELECT * FROM model_params")
    metrics = query("SELECT league_scope, model, n_matches, brier::float AS brier, "
                    "accuracy::float AS accuracy FROM model_metrics ORDER BY 1, 2")
    if params.empty or metrics.empty:
        st.info("The Elo model has not been run yet.")
        return
    p = params.iloc[0]
    st.write(f"Fitted on seasons **{p['train_seasons']}** only (K = {float(p['k']):.0f}, "
             f"home bonus = {float(p['home_bonus']):.0f}, draw margin = {float(p['draw_margin']):.0f}). "
             f"Tested on seasons **{p['test_seasons']}**, which the model never saw.")
    st.subheader("Brier score (lower is better) and accuracy")
    st.dataframe(metrics, hide_index=True)
    st.plotly_chart(px.bar(metrics, x="league_scope", y="brier", color="model", barmode="group",
                           labels={"league_scope": "Matches", "brier": "Brier score"}))
    overall = metrics[metrics["league_scope"] == "all"].set_index("model")
    if {"elo", "baseline"} <= set(overall.index):
        gain = overall.loc["baseline", "brier"] - overall.loc["elo", "brier"]
        st.write(f"On all test matches the Elo model beats the naive baseline by "
                 f"**{gain:.4f}** Brier points "
                 f"({overall.loc['elo', 'accuracy']:.1%} vs {overall.loc['baseline', 'accuracy']:.1%} "
                 f"correct).")

    st.subheader("Calibration: predicted probability vs how often it happened")
    c1, c2 = st.columns(2)
    scope = c1.selectbox("Matches", ["all", "bl1", "bl2"])
    outcome = c2.selectbox("Outcome", ["home", "draw", "away"])
    calib = query(
        "SELECT bucket, n, mean_pred::float AS predicted, actual_freq::float AS actual "
        "FROM model_calibration WHERE league_scope = :s AND outcome_class = :o ORDER BY bucket",
        {"s": scope, "o": outcome})
    if not calib.empty:
        fig = px.scatter(calib, x="predicted", y="actual", size="n", hover_data=["n"],
                         range_x=[0, 1], range_y=[0, 1],
                         labels={"predicted": "Mean predicted probability",
                                 "actual": "Actual frequency"})
        fig.add_shape(type="line", x0=0, y0=0, x1=1, y1=1, line={"dash": "dot", "color": "grey"})
        st.plotly_chart(fig)
        st.caption("Points on the dotted line mean the probabilities are well calibrated. "
                   "Bubble size = number of predictions in the bucket.")
    st.subheader("Where the model works and where it does not")
    st.markdown(
        "- It ranks teams sensibly and beats the naive baseline on matches it never saw.\n"
        "- Draws are hard: the model almost never favours a draw, so draw calibration is the weakest.\n"
        "- Elo only knows past results. Injuries, transfers, line-ups and a new coach are invisible to it.\n"
        "- A rating difference cannot say much about a single match: football has a lot of luck.")


# ------------------------------------------------------------------ page 7
def page_data_health():
    st.header("Data Health")
    st.subheader("Latest pipeline runs (etl_run_log)")
    log = query("SELECT run_id, pipeline_step, started_at, finished_at, status, rows_extracted, "
                "rows_loaded, error_message FROM etl_run_log ORDER BY run_id DESC LIMIT 25")
    st.dataframe(log, hide_index=True)

    st.subheader("Data-quality rules, latest run (dq_results)")
    dq = query("SELECT rule_name, table_name, severity, passed, failed_rows, checked_at "
               "FROM dq_results WHERE run_id = (SELECT MAX(run_id) FROM dq_results) "
               "ORDER BY passed, severity, rule_name")
    if dq.empty:
        st.info("No data-quality results yet.")
    else:
        c1, c2, c3 = st.columns(3)
        c1.metric("Rules checked", len(dq))
        c2.metric("ERROR rules failed", int(((dq["severity"] == "ERROR") & (~dq["passed"])).sum()))
        c3.metric("WARN rules failed", int(((dq["severity"] == "WARN") & (~dq["passed"])).sum()))
        st.dataframe(dq, hide_index=True)
        st.caption("WARN failures are known problems in the volunteer-entered source data "
                   "(missing goals, minutes and attendance).")

    st.subheader("Official table vs rebuilt points: exceptions (table_validation)")
    bad = query(
        """
        SELECT v.league_shortcut AS league, v.season_start_year AS season, t.team_name AS team,
               v.official_points, v.computed_points, v.points_diff,
               CASE WHEN v.league_shortcut = 'bl2' AND v.season_start_year = 2010
                    THEN 'Upstream gap: the API table returned 0 points for every team'
                    ELSE 'UNEXPLAINED - investigate' END AS explanation
        FROM table_validation v JOIN dim_team t ON t.team_id = v.team_id
        WHERE v.points_diff <> 0 ORDER BY 1, 2, 3
        """)
    total = query("SELECT COUNT(*) AS n FROM table_validation")["n"].iloc[0]
    st.write(f"{int(total) - len(bad)} of {int(total)} team-seasons match the official table exactly.")
    st.dataframe(bad, hide_index=True)


# ------------------------------------------------------------------ navigation
page = st.sidebar.radio("Page", PAGES)
st.sidebar.caption("Data: OpenLigaDB, 2010/11 to 2025/26. All numbers come from PostgreSQL.")
{
    "Time Machine Table": page_time_machine,
    "Team Profile": page_team_profile,
    "Match Predictor": page_match_predictor,
    "Title Race": page_title_race,
    "Home Advantage Lab": page_home_advantage,
    "Model Report Card": page_report_card,
    "Data Health": page_data_health,
}[page]()
