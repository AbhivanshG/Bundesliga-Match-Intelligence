"""Tests for SQL tasks 13-18 (query file, runner and results).

Run with:  python -m pytest -v
"""
import pytest
from sqlalchemy import text

from src.analysis import RUNNABLE_TASKS, format_table, index_names, load_tasks, run_query
from src.config import get_engine


def test_task_file_contains_every_runnable_task_with_sql():
    tasks = load_tasks()
    for task_id in RUNNABLE_TASKS + ["18"]:
        title, sql = tasks[task_id]
        assert title
        assert "SELECT" in sql.upper()


def test_index_file_defines_several_indexes():
    names = index_names()
    assert len(names) >= 5
    assert "idx_fact_match_home_team_kickoff" in names


def test_format_table_aligns_columns_and_limits_rows():
    out = format_table(["team", "pts"], [("A", 3), ("Longer name", 10), ("C", 1)], limit=2)
    lines = out.splitlines()
    assert lines[0].startswith("team") and "pts" in lines[0]
    assert "... 1 more rows" in lines[-1]


@pytest.fixture(scope="module")
def engine():
    try:
        eng = get_engine()
        with eng.connect() as conn:
            if conn.execute(text("SELECT COUNT(*) FROM elo_rating")).scalar() == 0:
                pytest.skip("Elo has not been computed yet")
        return eng
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not ready: {exc}")


def run_task(engine, task_id):
    with engine.connect() as conn:
        return run_query(conn, load_tasks()[task_id][1])


def test_unbeaten_streaks_are_positive_and_sorted(engine):
    columns, rows = run_task(engine, "13")
    streaks = [r[columns.index("streak_matches")] for r in rows]
    assert streaks and min(streaks) >= 1
    assert streaks == sorted(streaks, reverse=True)


def test_rolling_form_never_exceeds_15_points(engine):
    columns, rows = run_task(engine, "14b")
    points = [r[columns.index("points_last_5")] for r in rows]
    assert points and max(points) <= 15 and min(points) >= 0


def test_top_elo_ratings_are_ten_teams_in_range(engine):
    columns, rows = run_task(engine, "16")
    peaks = [r[columns.index("peak_elo")] for r in rows]
    assert len(rows) == 10
    assert peaks == sorted(peaks, reverse=True)
    assert all(1000 <= p <= 2200 for p in peaks)


def test_elo_favourite_shares_are_percentages_that_add_up(engine):
    columns, rows = run_task(engine, "17")
    for row in rows:
        won, draw, lost = (float(row[columns.index(c)]) for c in
                           ("pct_favourite_won", "pct_draw", "pct_underdog_won"))
        assert won + draw + lost == pytest.approx(100.0, abs=0.35)
    assert {r[0] for r in rows} == {"all", "bl1", "bl2"}
