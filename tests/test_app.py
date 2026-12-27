"""Smoke test: every Streamlit page renders without an exception.

Uses Streamlit's headless AppTest, so no browser is needed.
Run with:  python -m pytest -v
"""
from pathlib import Path

import pytest
from sqlalchemy import text

streamlit_testing = pytest.importorskip("streamlit.testing.v1")

from src.config import get_engine  # noqa: E402

APP_FILE = str(Path(__file__).resolve().parent.parent / "app" / "streamlit_app.py")
PAGES = ["Time Machine Table", "Team Profile", "Match Predictor", "Title Race",
         "Home Advantage Lab", "Model Report Card", "Data Health"]


@pytest.fixture(scope="module", autouse=True)
def database_ready():
    try:
        with get_engine().connect() as conn:
            conn.execute(text("SELECT 1"))
            if conn.execute(text("SELECT COUNT(*) FROM fact_match")).scalar() == 0:
                pytest.skip("database is empty")
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not reachable: {exc}")


@pytest.mark.parametrize("page", PAGES)
def test_page_renders_without_error(page):
    app = streamlit_testing.AppTest.from_file(APP_FILE, default_timeout=90)
    app.run()
    app.sidebar.radio[0].set_value(page).run()
    assert not app.exception, [e.value for e in app.exception]


def test_time_machine_slider_changes_the_table():
    app = streamlit_testing.AppTest.from_file(APP_FILE, default_timeout=90)
    app.run()
    played_at_end = app.dataframe[0].value["played"].sum()
    app.slider[0].set_value(10).run()
    assert not app.exception
    played_at_10 = app.dataframe[0].value["played"].sum()
    assert 0 < played_at_10 < played_at_end      # fewer matches counted at matchday 10
