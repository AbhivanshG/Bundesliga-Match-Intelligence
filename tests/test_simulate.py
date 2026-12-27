"""Tests for the Monte Carlo simulation and the match predictor.

Run with:  python -m pytest -v
"""
import time

import numpy as np
import pytest
from sqlalchemy import text

from src.config import get_engine
from src.models.predict import most_likely_scorelines, scoreline_matrix, win_draw_loss
from src.models.simulate import poisson_means, simulate_table

PARAMS = {"home_bonus": 60, "draw_margin": 110, "goal_scale": 0.75,
          "mu_home": 1.6, "mu_away": 1.3}


def round_robin(n_teams):
    """All home/away fixtures between n_teams teams (306 fixtures for 18 teams)."""
    pairs = [(h, a) for h in range(n_teams) for a in range(n_teams) if h != a]
    return np.array([p[0] for p in pairs]), np.array([p[1] for p in pairs])


def run(ratings, points=None, fixtures=None, n_sims=4000, seed=1):
    n = len(ratings)
    fix_home, fix_away = round_robin(n) if fixtures is None else fixtures
    lam_h, lam_a = poisson_means(np.array(ratings)[fix_home], np.array(ratings)[fix_away], PARAMS) \
        if len(fix_home) else (np.array([]), np.array([]))
    zeros = np.zeros(n)
    return simulate_table(zeros if points is None else points, zeros, zeros,
                          fix_home, fix_away, lam_h, lam_a, n_sims, np.random.default_rng(seed))


def test_probabilities_add_up_over_the_whole_league():
    result = run([1500 + 10 * i for i in range(18)])
    assert result["p_title"].sum() == pytest.approx(1.0)
    assert result["p_top4"].sum() == pytest.approx(4.0)
    assert result["p_relegation"].sum() == pytest.approx(3.0)


def test_stronger_team_is_more_likely_to_win_the_title():
    ratings = [1500] * 17 + [1700]
    result = run(ratings)
    assert result["p_title"][17] > 3 * result["p_title"][0]
    assert result["p_relegation"][17] < result["p_relegation"][0]


def test_stronger_team_has_more_expected_points():
    result = run([1400] + [1500] * 16 + [1650])
    assert result["expected_points"][17] > result["expected_points"][8] > result["expected_points"][0]


def test_finished_season_has_a_certain_champion():
    points = np.arange(18, dtype=float) * 3          # team 17 leads by 3 points
    empty = (np.array([], dtype=int), np.array([], dtype=int))
    result = run([1500] * 18, points=points, fixtures=empty, n_sims=500)
    assert result["p_title"][17] == 1.0
    assert result["p_relegation"][:3].tolist() == [1.0, 1.0, 1.0]
    assert result["expected_points"].tolist() == points.tolist()


def test_same_seed_gives_the_same_result():
    ratings = [1500 + 7 * i for i in range(18)]
    first, second = run(ratings, seed=5), run(ratings, seed=5)
    assert first["p_title"].tolist() == second["p_title"].tolist()


def test_ten_thousand_simulations_of_a_full_season_are_fast():
    """Vectorised: 10,000 simulations x 306 fixtures must not need a Python loop."""
    start = time.time()
    run([1500] * 18, n_sims=10_000)
    assert time.time() - start < 15


def test_poisson_means_follow_rating_difference():
    equal_home, equal_away = poisson_means(1500, 1500, PARAMS)
    strong_home, strong_away = poisson_means(1700, 1500, PARAMS)
    assert equal_home > equal_away                    # home advantage in goals
    assert strong_home > equal_home and strong_away < equal_away


def test_win_draw_loss_adds_up_and_favours_the_stronger_home_team():
    even = win_draw_loss(1500, 1500, PARAMS)
    strong = win_draw_loss(1700, 1500, PARAMS)
    assert sum(even.values()) == pytest.approx(1.0)
    assert even["home"] > even["away"]                # home bonus
    assert strong["home"] > even["home"]


def test_scoreline_matrix_is_a_probability_table():
    matrix = scoreline_matrix(1600, 1500, PARAMS, max_goals=10)
    assert matrix.shape == (11, 11)
    assert matrix.sum() == pytest.approx(1.0, abs=0.001)
    best = most_likely_scorelines(matrix, n=3)
    assert len(best) == 3 and best[0][2] >= best[1][2] >= best[2][2]


# ---------------------------------------------------------------- stored results (database)
@pytest.fixture(scope="module")
def engine():
    try:
        eng = get_engine()
        with eng.connect() as conn:
            conn.execute(text("SELECT 1"))
        return eng
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"database not reachable: {exc}")


def test_stored_p_title_sums_to_one_for_every_simulation(engine):
    with engine.connect() as conn:
        total = conn.execute(text("SELECT COUNT(*) FROM sim_results")).scalar()
        if total == 0:
            pytest.skip("simulation has not been run yet")
        bad = conn.execute(text(
            "SELECT COUNT(*) FROM (SELECT 1 FROM sim_results "
            "GROUP BY league_shortcut, season_start_year, as_of_matchday "
            "HAVING ABS(SUM(p_title) - 1) > 0.001) x")).scalar()
    assert bad == 0
