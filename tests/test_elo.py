"""Tests for the Elo model, including the proof that there is no data leakage.

Run with:  python -m pytest -v
"""
import random
from datetime import datetime, timedelta, timezone

import numpy as np
import pytest
from sqlalchemy import text

from src.config import get_engine
from src.models.elo import (
    START_RATING,
    expected_home_score,
    goal_multiplier,
    probabilities,
    run_elo,
)


def match(match_id, league, season, day, home, away, hg, ag):
    return {
        "match_id": match_id, "league": league, "season": season,
        "kickoff": datetime(season, 8, 1, tzinfo=timezone.utc) + timedelta(days=day),
        "home": home, "away": away, "hg": hg, "ag": ag,
    }


def random_matches(seed=7, n=90):
    """90 random bl1 matches between 6 teams over three seasons."""
    rng = random.Random(seed)
    matches = []
    for i in range(n):
        home, away = rng.sample(range(1, 7), 2)
        matches.append(match(i + 1, "bl1", 2010 + i // 30, i % 30,
                             home, away, rng.randint(0, 4), rng.randint(0, 4)))
    return matches


def pre_ratings(records):
    return {r["match_id"]: (r["home_before"], r["away_before"]) for r in records}


def sort_key(m):
    return (m["season"], m["kickoff"], m["match_id"])


# ------------------------------------------------------------ the leakage proof
def test_ratings_never_use_future_results():
    """Scramble the target match and every later match: all ratings used to
    predict the target and the matches before it must stay exactly the same."""
    matches = random_matches()
    base = pre_ratings(run_elo(matches, k=20, home_bonus=60))
    ordered = sorted(matches, key=sort_key)
    for index in range(0, len(ordered), 5):
        target_key = sort_key(ordered[index])
        scrambled = []
        for m in ordered:
            if sort_key(m) >= target_key:
                m = dict(m, hg=m["ag"] + 3, ag=m["hg"])  # different result for target + future
            scrambled.append(m)
        changed = pre_ratings(run_elo(scrambled, k=20, home_bonus=60))
        for m in ordered[: index + 1]:
            assert changed[m["match_id"]] == base[m["match_id"]]


def test_dropping_all_later_matches_does_not_change_a_pre_match_rating():
    matches = random_matches()
    base = pre_ratings(run_elo(matches, k=20, home_bonus=60))
    ordered = sorted(matches, key=sort_key)
    for index in (10, 45, 80):
        truncated = pre_ratings(run_elo(ordered[: index + 1], k=20, home_bonus=60))
        target = ordered[index]["match_id"]
        assert truncated[target] == base[target]


def test_past_results_do_change_later_ratings():
    """Sanity check that the leakage test is meaningful: the past DOES matter."""
    matches = random_matches()
    base = run_elo(matches, k=20, home_bonus=60)
    first = sorted(matches, key=sort_key)[0]
    altered = [dict(m, hg=9, ag=0) if m["match_id"] == first["match_id"] else m for m in matches]
    changed = run_elo(altered, k=20, home_bonus=60)
    assert pre_ratings(base) != pre_ratings(changed)


# ------------------------------------------------------------ Elo mechanics
def test_every_team_starts_at_1500_in_the_first_season():
    records = run_elo([match(1, "bl1", 2010, 0, 1, 2, 2, 0)], k=20, home_bonus=60)
    assert records[0]["home_before"] == START_RATING
    assert records[0]["away_before"] == START_RATING


def test_a_match_moves_points_from_one_team_to_the_other():
    records = run_elo(random_matches(), k=20, home_bonus=60)
    for r in records:
        change = (r["home_after"] - r["home_before"]) + (r["away_after"] - r["away_before"])
        assert change == pytest.approx(0, abs=1e-9)


def test_the_winner_gains_and_the_loser_loses():
    win = run_elo([match(1, "bl1", 2010, 0, 1, 2, 3, 0)], k=20, home_bonus=60)[0]
    loss = run_elo([match(1, "bl1", 2010, 0, 1, 2, 0, 3)], k=20, home_bonus=60)[0]
    assert win["home_after"] > win["home_before"] and win["away_after"] < win["away_before"]
    assert loss["home_after"] < loss["home_before"] and loss["away_after"] > loss["away_before"]


def test_goal_difference_multiplier_values():
    assert goal_multiplier(0) == 1.0
    assert goal_multiplier(1) == 1.0
    assert goal_multiplier(-2) == 1.5
    assert goal_multiplier(3) == pytest.approx(1.75)
    assert goal_multiplier(5) == pytest.approx(2.0)


def test_equal_teams_expect_home_advantage_only():
    assert expected_home_score(1500, 1500, 0) == pytest.approx(0.5)
    assert expected_home_score(1500, 1500, 60) > 0.5


def test_probabilities_sum_to_one_and_follow_rating_difference():
    diffs = np.array([-300, -100, 0, 100, 300], dtype=float)
    probs = probabilities(diffs, draw_margin=90)
    assert probs.sum(axis=1) == pytest.approx(np.ones(5))
    assert (probs >= 0).all()
    assert list(probs[:, 0]) == sorted(probs[:, 0])           # home win rises with difference
    assert list(probs[:, 2]) == sorted(probs[:, 2], reverse=True)


def test_promoted_team_starts_at_the_bl1_league_average():
    matches = [
        match(1, "bl1", 2010, 0, 1, 2, 2, 0), match(2, "bl1", 2010, 1, 2, 3, 3, 2),
        match(3, "bl1", 2010, 2, 3, 4, 1, 1), match(4, "bl1", 2010, 3, 1, 3, 4, 0),
        match(5, "bl1", 2010, 4, 2, 4, 0, 2), match(6, "bl2", 2010, 0, 5, 6, 3, 0),
        match(7, "bl2", 2010, 5, 6, 5, 0, 1),
        match(8, "bl1", 2011, 0, 5, 1, 1, 2),   # team 5 is promoted from bl2
    ]
    records = run_elo(matches, k=20, home_bonus=60)
    final = {}
    for r in records:
        if r["season"] == 2010 and r["league"] == "bl1":
            final[r["home"]] = r["home_after"]
            final[r["away"]] = r["away_after"]
    league_average = sum(final.values()) / len(final)
    promoted = [r for r in records if r["match_id"] == 8][0]
    assert promoted["home_before"] == pytest.approx(league_average)
    assert promoted["away_before"] == pytest.approx(final[1])   # team 1 stays in bl1: no reset


# ------------------------------------------------------------ stored results (database)
@pytest.fixture(scope="module")
def engine():
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return eng
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not reachable: {exc}")


def test_elo_table_has_two_rows_per_match_and_stays_in_range(engine):
    with engine.connect() as conn:
        n_elo = conn.execute(text("SELECT COUNT(*) FROM elo_rating")).scalar()
        if n_elo == 0:
            pytest.skip("Elo has not been computed yet")
        n_matches = conn.execute(text("SELECT COUNT(*) FROM fact_match WHERE is_finished")).scalar()
        out_of_range = conn.execute(text(
            "SELECT COUNT(*) FROM elo_rating WHERE rating_before NOT BETWEEN 1000 AND 2200 "
            "OR rating_after NOT BETWEEN 1000 AND 2200")).scalar()
    assert n_elo == 2 * n_matches
    assert out_of_range == 0
