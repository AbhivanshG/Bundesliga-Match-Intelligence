"""Match predictor: win/draw/loss probabilities and scoreline probabilities for two teams."""
import math

import numpy as np

from src.models.elo import probabilities


def win_draw_loss(rating_home, rating_away, params):
    """Home win, draw and away win probabilities from the Elo ordered-logistic model."""
    diff = rating_home + float(params["home_bonus"]) - rating_away
    p_home, p_draw, p_away = probabilities(diff, float(params["draw_margin"]))[0]
    return {"home": float(p_home), "draw": float(p_draw), "away": float(p_away)}


def _poisson_pmf(mean, max_goals):
    return np.array([math.exp(-mean) * mean ** k / math.factorial(k)
                     for k in range(max_goals + 1)])


def scoreline_matrix(rating_home, rating_away, params, max_goals=6):
    """Probability of every scoreline: rows = home goals, columns = away goals.

    Independent Poisson goals; the means come from the Elo rating difference.
    """
    x = (rating_home - rating_away) / 400.0
    lam_home = float(params["mu_home"]) * math.exp(float(params["goal_scale"]) * x)
    lam_away = float(params["mu_away"]) * math.exp(-float(params["goal_scale"]) * x)
    return np.outer(_poisson_pmf(lam_home, max_goals), _poisson_pmf(lam_away, max_goals))


def most_likely_scorelines(matrix, n=3):
    """The n most likely scorelines as (home_goals, away_goals, probability)."""
    flat = np.argsort(matrix, axis=None)[::-1][:n]
    return [(int(i // matrix.shape[1]), int(i % matrix.shape[1]), float(matrix.flat[i]))
            for i in flat]
