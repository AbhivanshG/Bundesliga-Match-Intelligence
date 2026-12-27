"""Tests for the Bundesliga pipeline: parsers, cleaning helpers, upsert SQL,
data-quality rule definitions and SQL results checked against hand-calculated values.

Run with:  python -m pytest -v
"""
import pytest
from sqlalchemy import text

from src.config import get_engine
from src.extract.extract import is_complete, latest_update
from src.load.loader import upsert
from src.quality.rules import RULES
from src.transform.parse import (
    flatten_matches,
    parse_goal,
    parse_match,
    parse_scores,
    parse_venue,
)
from src.utils import DataQualityError, retry


def make_match(**overrides):
    """A small OpenLigaDB-style match: home 1 - 3 away (halftime 0 - 2)."""
    match = {
        "matchID": 1,
        "matchDateTimeUTC": "2024-08-23T18:30:00Z",
        "matchIsFinished": True,
        "lastUpdateDateTime": "2024-08-24T11:29:10.647",
        "numberOfViewers": None,
        "group": {"groupOrderID": 1},
        "team1": {"teamId": 87, "teamName": "Home FC", "shortName": "Home", "teamIconUrl": None},
        "team2": {"teamId": 6, "teamName": "Away FC", "shortName": "Away", "teamIconUrl": None},
        "location": {"locationID": 32, "locationCity": "City", "locationStadium": "Arena"},
        "matchResults": [
            {"resultName": "Endergebnis", "pointsTeam1": 1, "pointsTeam2": 3, "resultTypeID": 2},
            {"resultName": "Halbzeit", "pointsTeam1": 0, "pointsTeam2": 2, "resultTypeID": 1},
        ],
        "goals": [
            {"goalID": 1, "scoreTeam1": 0, "scoreTeam2": 1, "matchMinute": 12, "goalGetterID": 9,
             "goalGetterName": "A. Away", "isPenalty": False, "isOwnGoal": False, "isOvertime": False},
            {"goalID": 2, "scoreTeam1": 0, "scoreTeam2": 2, "matchMinute": 38, "goalGetterID": 9,
             "goalGetterName": "A. Away", "isPenalty": True, "isOwnGoal": False, "isOvertime": False},
            {"goalID": 3, "scoreTeam1": None, "scoreTeam2": None, "matchMinute": None,
             "goalGetterID": 0, "goalGetterName": "", "isPenalty": False,
             "isOwnGoal": False, "isOvertime": False},
        ],
    }
    match.update(overrides)
    return match


# ---------------------------------------------------------------- parsers
def test_parse_scores_reads_final_and_halftime_by_name():
    assert parse_scores(make_match()) == ((0, 2), (1, 3))


def test_parse_scores_works_when_type_id_is_zero():
    """bl2 2010 stores every result with resultTypeID 0; names still identify them."""
    results = [
        {"resultName": "Endergebnis", "pointsTeam1": 3, "pointsTeam2": 2, "resultTypeID": 0},
        {"resultName": "Halbzeit", "pointsTeam1": 1, "pointsTeam2": 1, "resultTypeID": 0},
    ]
    assert parse_scores(make_match(matchResults=results)) == ((1, 1), (3, 2))


def test_parse_scores_accepts_halbzeitergebnis_spelling():
    results = [
        {"resultName": "Endergebnis", "pointsTeam1": 2, "pointsTeam2": 2},
        {"resultName": "Halbzeitergebnis", "pointsTeam1": 0, "pointsTeam2": 1},
    ]
    assert parse_scores(make_match(matchResults=results)) == ((0, 1), (2, 2))


def test_parse_scores_missing_results_gives_none_not_crash():
    assert parse_scores(make_match(matchResults=[])) == ((None, None), (None, None))


def test_parse_goal_skips_empty_placeholder_goal():
    placeholder = make_match()["goals"][2]
    assert parse_goal(placeholder, match_id=1) is None


def test_parse_goal_maps_fields_and_booleans():
    goal = parse_goal(make_match()["goals"][1], match_id=1)
    assert goal["goal_id"] == 2
    assert goal["match_id"] == 1
    assert goal["minute"] == 38
    assert (goal["score_home_after"], goal["score_away_after"]) == (0, 2)
    assert goal["is_penalty"] is True and goal["is_own_goal"] is False


def test_parse_match_without_kickoff_returns_none():
    assert parse_match(make_match(matchDateTimeUTC=None), "bl1", 2024, 32) is None


def test_parse_match_keeps_match_when_attendance_and_halftime_missing():
    results = [{"resultName": "Endergebnis", "pointsTeam1": 2, "pointsTeam2": 0}]
    row = parse_match(make_match(matchResults=results, numberOfViewers=None), "bl1", 2024, 32)
    assert row is not None
    assert row["attendance"] is None
    assert row["home_goals_ht"] is None and row["home_goals_ft"] == 2
    assert row["matchday"] == 1 and row["league_shortcut"] == "bl1"


def test_parse_venue_handles_missing_location():
    assert parse_venue(None) is None
    assert parse_venue({"locationCity": "X"}) is None
    assert parse_venue({"locationID": 5, "locationCity": "Y"})["venue_id"] == 5


def test_flatten_matches_counts_rows_and_skipped_goals():
    flat = flatten_matches("bl1", 2024, [make_match()])
    assert len(flat["matches"]) == 1
    assert len(flat["goals"]) == 2          # the empty placeholder goal is dropped
    assert flat["skipped"]["bad_goal"] == 1
    assert set(flat["teams"]) == {87, 6}


# ---------------------------------------------------------------- cleaning helpers
def test_is_complete_needs_306_finished_matches():
    finished = [{"matchIsFinished": True}] * 306
    assert is_complete(finished) is True
    assert is_complete(finished[:305]) is False
    assert is_complete(finished[:305] + [{"matchIsFinished": False}]) is False


def test_latest_update_picks_newest_and_handles_empty():
    matches = [{"lastUpdateDateTime": "2024-01-01T00:00:00"},
               {"lastUpdateDateTime": "2024-03-05T10:00:00"},
               {"lastUpdateDateTime": None}]
    assert latest_update(matches) == "2024-03-05T10:00:00"
    assert latest_update([]) == ""


# ---------------------------------------------------------------- retry
def test_retry_succeeds_after_two_failures():
    calls = {"n": 0}

    def flaky():
        calls["n"] += 1
        if calls["n"] < 3:
            raise RuntimeError("temporary")
        return "ok"

    assert retry(flaky, attempts=3, delay=0) == "ok"
    assert calls["n"] == 3


def test_retry_gives_up_after_all_attempts():
    calls = {"n": 0}

    def always_fails():
        calls["n"] += 1
        raise RuntimeError("down")

    with pytest.raises(RuntimeError):
        retry(always_fails, attempts=3, delay=0)
    assert calls["n"] == 3


def test_retry_does_not_repeat_data_quality_errors():
    calls = {"n": 0}

    def bad_data():
        calls["n"] += 1
        raise DataQualityError("rule failed")

    with pytest.raises(DataQualityError):
        retry(bad_data, attempts=3, delay=0, no_retry=(DataQualityError,))
    assert calls["n"] == 1


# ---------------------------------------------------------------- upsert SQL
class FakeConn:
    """Collects the SQL that upsert() would send, without a database."""

    def __init__(self):
        self.statements = []

    def execute(self, statement, rows=None):
        self.statements.append(str(statement))


def test_upsert_builds_on_conflict_do_update():
    conn = FakeConn()
    upsert(conn, "dim_team", [{"team_id": 1, "team_name": "X"}], ["team_id"])
    sql = conn.statements[0]
    assert "INSERT INTO dim_team (team_id, team_name)" in sql
    assert "ON CONFLICT (team_id) DO UPDATE SET team_name = EXCLUDED.team_name" in sql


def test_upsert_does_nothing_when_row_has_only_key_columns():
    conn = FakeConn()
    upsert(conn, "dim_league", [{"league_shortcut": "bl1"}], ["league_shortcut"])
    assert "DO NOTHING" in conn.statements[0]


# ---------------------------------------------------------------- data-quality rules
def test_there_are_at_least_12_well_formed_quality_rules():
    names = [rule[0] for rule in RULES]
    assert len(RULES) >= 12
    assert len(names) == len(set(names))
    assert {rule[2] for rule in RULES} <= {"ERROR", "WARN"}
    assert any(rule[2] == "ERROR" for rule in RULES)


# ---------------------------------------------------------------- SQL against the database
@pytest.fixture(scope="module")
def engine():
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return eng
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not reachable: {exc}")


def test_team_match_view_points_match_hand_calculation(engine):
    """Three made-up matches in season 2099, rolled back afterwards.

    A beats B 2-0 (A: 3 points), B draws A 1-1 (A: 1), C beats A 3-1 (A: 0).
    By hand: A = 4, B = 1, C = 3.
    """
    conn = engine.connect()
    trans = conn.begin()
    try:
        conn.execute(text(
            "INSERT INTO dim_league VALUES ('bl1', 'test', 1) ON CONFLICT DO NOTHING"))
        for team_id, name in [(900001, "Test A"), (900002, "Test B"), (900003, "Test C")]:
            conn.execute(text("INSERT INTO dim_team (team_id, team_name) VALUES (:i, :n)"),
                         {"i": team_id, "n": name})
        matches = [
            (9000001, 1, 900001, 900002, 2, 0),
            (9000002, 2, 900002, 900001, 1, 1),
            (9000003, 3, 900003, 900001, 3, 1),
        ]
        for match_id, matchday, home, away, hg, ag in matches:
            conn.execute(text(
                "INSERT INTO fact_match (match_id, league_shortcut, season_start_year, matchday,"
                " kickoff_utc, home_team_id, away_team_id, home_goals_ft, away_goals_ft, is_finished)"
                " VALUES (:m, 'bl1', 2099, :md, '2099-08-15T18:30:00Z', :h, :a, :hg, :ag, TRUE)"),
                {"m": match_id, "md": matchday, "h": home, "a": away, "hg": hg, "ag": ag})
        points = dict(conn.execute(text(
            "SELECT team_id, SUM(points) FROM fact_team_match "
            "WHERE season_start_year = 2099 GROUP BY team_id")).fetchall())
    finally:
        trans.rollback()
        conn.close()
    assert points == {900001: 4, 900002: 1, 900003: 3}


def test_real_data_hertha_won_bl2_2010_with_74_points(engine):
    with engine.connect() as conn:
        points = conn.execute(text(
            "SELECT SUM(f.points) FROM fact_team_match f JOIN dim_team t ON t.team_id = f.team_id "
            "WHERE t.team_name = 'Hertha BSC' AND f.league_shortcut = 'bl2' "
            "AND f.season_start_year = 2010")).scalar()
    if points is None:
        pytest.skip("real data not loaded in this database")
    assert points == 74