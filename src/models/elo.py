"""Elo rating model, parameter fit and honest backtest.

How it works
------------
* Every team has one rating, updated after each match in kickoff order.
* Expected home score = 1 / (1 + 10 ** (-(R_home + home_bonus - R_away) / 400)).
* The update is K x goal-difference multiplier x (actual - expected).
* A team seen for the first time starts at the league average (1500 in 2010).
  A team promoted from bl2 to bl1 also starts at the bl1 league average.
* Rating difference -> win/draw/loss probabilities with an ordered logistic model
  (the draw margin is fitted too).
* K, home_bonus, draw_margin and the goal scale are fitted ONLY on seasons
  2010 to 2018 (2010 is burn-in). Seasons 2019 to 2025 are only used for testing.

No data leakage: a rating_before value only uses matches that kicked off earlier.
"""
import math
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import text

from src.config import SQL_DIR

START_RATING = 1500.0
TRAIN_LAST_SEASON = 2018
TEST_FIRST_SEASON = 2019
SCORE_FROM_SEASON = 2011  # 2010 is burn-in: ratings still settling
K_GRID = [10, 15, 20, 25, 30, 40]
HOME_BONUS_GRID = [0, 20, 40, 60, 80, 100]
MARGIN_GRID = list(range(40, 201, 10))
GOAL_SCALE_GRID = [round(x, 2) for x in np.arange(0.0, 1.51, 0.05)]
LOGISTIC_SCALE = 400 / math.log(10)


# ---------------------------------------------------------------- pure functions
def goal_multiplier(goal_diff):
    """World-football-Elo goal-difference multiplier."""
    diff = abs(goal_diff)
    if diff <= 1:
        return 1.0
    if diff == 2:
        return 1.5
    return (11 + diff) / 8


def expected_home_score(rating_home, rating_away, home_bonus):
    """Expected score of the home team (1 = win, 0.5 = draw, 0 = loss)."""
    return 1.0 / (1.0 + 10 ** (-(rating_home + home_bonus - rating_away) / 400.0))


def probabilities(diff, draw_margin):
    """Win/draw/loss probabilities from d = R_home + home_bonus - R_away.

    Ordered logistic model: returns an array with columns [home, draw, away].
    """
    diff = np.asarray(diff, dtype=float)
    p_home = 1.0 / (1.0 + np.exp(-(diff - draw_margin) / LOGISTIC_SCALE))
    p_away = 1.0 / (1.0 + np.exp(-(-diff - draw_margin) / LOGISTIC_SCALE))
    return np.column_stack([p_home, 1.0 - p_home - p_away, p_away])


def outcome_index(home_goals, away_goals):
    """0 = home win, 1 = draw, 2 = away win."""
    if home_goals > away_goals:
        return 0
    return 1 if home_goals == away_goals else 2


def _league_averages(rating, last_ls, previous_season):
    """Mean rating of the teams that played in each league in the previous season."""
    averages = {}
    for league in ("bl1", "bl2"):
        teams = [t for t, ls in last_ls.items() if ls == (league, previous_season)]
        averages[league] = (sum(rating[t] for t in teams) / len(teams)) if teams else START_RATING
    return averages


def _start_team(team, league, season, rating, last_ls, snapshot):
    """Set the starting rating of a team the first time it plays in a league-season."""
    previous = last_ls.get(team)
    if previous == (league, season):
        return
    if previous is None or (previous[0] == "bl2" and league == "bl1"):
        rating[team] = snapshot.get(league, START_RATING)
    last_ls[team] = (league, season)


def run_elo(matches, k, home_bonus):
    """Run the Elo model over matches (dicts) in kickoff order.

    Each match needs: match_id, league, season, kickoff, home, away, hg, ag.
    Returns one record per match with the ratings BEFORE and AFTER the match.
    The rating before a match is computed from earlier matches only.
    """
    ordered = sorted(matches, key=lambda m: (m["season"], m["kickoff"], m["match_id"]))
    rating, last_ls, snapshot, current_season = {}, {}, {}, None
    records = []
    for m in ordered:
        if m["season"] != current_season:
            current_season = m["season"]
            snapshot = _league_averages(rating, last_ls, current_season - 1)
        for team in (m["home"], m["away"]):
            _start_team(team, m["league"], m["season"], rating, last_ls, snapshot)
        r_home, r_away = rating[m["home"]], rating[m["away"]]
        outcome = outcome_index(m["hg"], m["ag"])
        actual = (1.0, 0.5, 0.0)[outcome]
        k_eff = k * goal_multiplier(m["hg"] - m["ag"])
        delta = k_eff * (actual - expected_home_score(r_home, r_away, home_bonus))
        rating[m["home"]] = r_home + delta
        rating[m["away"]] = r_away - delta
        records.append({
            "match_id": m["match_id"], "league": m["league"], "season": m["season"],
            "home": m["home"], "away": m["away"], "hg": m["hg"], "ag": m["ag"],
            "home_before": r_home, "away_before": r_away,
            "home_after": r_home + delta, "away_after": r_away - delta,
            "k_eff": k_eff, "outcome": outcome,
        })
    return records


# ---------------------------------------------------------------- fitting and backtest
def _arrays(records, home_bonus, from_season=None, to_season=None):
    """Rating differences and outcomes of the records inside a season range."""
    chosen = [r for r in records
              if (from_season is None or r["season"] >= from_season)
              and (to_season is None or r["season"] <= to_season)]
    diff = np.array([r["home_before"] + home_bonus - r["away_before"] for r in chosen])
    outcome = np.array([r["outcome"] for r in chosen], dtype=int)
    return chosen, diff, outcome


def brier_score(probs, outcome):
    """Multi-class Brier score: mean over matches of the sum of squared errors (0 to 2)."""
    onehot = np.zeros_like(probs)
    onehot[np.arange(len(outcome)), outcome] = 1.0
    return float(np.mean(np.sum((probs - onehot) ** 2, axis=1)))


def fit_parameters(matches):
    """Choose K, home bonus, draw margin and goal scale using TRAINING seasons only."""
    train = [m for m in matches if m["season"] <= TRAIN_LAST_SEASON]
    best = None
    for k in K_GRID:
        for home_bonus in HOME_BONUS_GRID:
            records = run_elo(train, k, home_bonus)
            _, diff, outcome = _arrays(records, home_bonus, from_season=SCORE_FROM_SEASON)
            for margin in MARGIN_GRID:
                score = brier_score(probabilities(diff, margin), outcome)
                if best is None or score < best["train_brier"]:
                    best = {"k": float(k), "home_bonus": float(home_bonus),
                            "draw_margin": float(margin), "train_brier": score}

    # goal model for the simulation: Poisson means from the rating difference
    records = run_elo(train, best["k"], best["home_bonus"])
    chosen, _, _ = _arrays(records, best["home_bonus"], from_season=SCORE_FROM_SEASON)
    x = np.array([(r["home_before"] - r["away_before"]) / 400.0 for r in chosen])
    goals_home = np.array([r["hg"] for r in chosen], dtype=float)
    goals_away = np.array([r["ag"] for r in chosen], dtype=float)
    mu_home, mu_away = float(goals_home.mean()), float(goals_away.mean())
    best_scale, best_nll = 0.0, None
    for scale in GOAL_SCALE_GRID:
        lam_h = mu_home * np.exp(scale * x)
        lam_a = mu_away * np.exp(-scale * x)
        nll = float(np.sum(lam_h - goals_home * np.log(lam_h))
                    + np.sum(lam_a - goals_away * np.log(lam_a)))
        if best_nll is None or nll < best_nll:
            best_scale, best_nll = float(scale), nll
    best.update({"goal_scale": best_scale, "mu_home": mu_home, "mu_away": mu_away})
    return best


def evaluate(records, matches, params):
    """Backtest on the TEST seasons: Elo model against the naive baseline.

    Returns (metrics rows, calibration rows).
    """
    train = [m for m in matches if m["season"] <= TRAIN_LAST_SEASON]
    rates = {}
    for league in ("bl1", "bl2"):
        outcomes = [outcome_index(m["hg"], m["ag"]) for m in train if m["league"] == league]
        counts = np.bincount(outcomes, minlength=3) if outcomes else np.array([1, 1, 1])
        rates[league] = counts / counts.sum()

    test, diff, outcome = _arrays(records, params["home_bonus"], from_season=TEST_FIRST_SEASON)
    model_probs = probabilities(diff, params["draw_margin"])
    base_probs = np.array([rates[r["league"]] for r in test])
    leagues = np.array([r["league"] for r in test])

    metrics, calibration = [], []
    for scope in ("bl1", "bl2", "all"):
        mask = np.ones(len(test), dtype=bool) if scope == "all" else leagues == scope
        if not mask.any():
            continue
        for name, probs in (("elo", model_probs), ("baseline", base_probs)):
            metrics.append({
                "league_scope": scope, "model": name, "n_matches": int(mask.sum()),
                "brier": brier_score(probs[mask], outcome[mask]),
                "accuracy": float(np.mean(probs[mask].argmax(axis=1) == outcome[mask])),
            })
        for class_index, class_name in enumerate(("home", "draw", "away")):
            p = model_probs[mask][:, class_index]
            hit = (outcome[mask] == class_index).astype(float)
            bucket = np.minimum((p * 10).astype(int), 9)
            for b in range(10):
                in_bucket = bucket == b
                if in_bucket.any():
                    calibration.append({
                        "league_scope": scope, "outcome_class": class_name, "bucket": b,
                        "n": int(in_bucket.sum()),
                        "mean_pred": float(p[in_bucket].mean()),
                        "actual_freq": float(hit[in_bucket].mean()),
                    })
    return metrics, calibration


# ---------------------------------------------------------------- database step
def _load_matches(conn):
    rows = conn.execute(text(
        "SELECT match_id, league_shortcut, season_start_year, kickoff_utc, home_team_id, "
        "away_team_id, home_goals_ft, away_goals_ft FROM fact_match "
        "WHERE is_finished AND home_goals_ft IS NOT NULL AND away_goals_ft IS NOT NULL "
        "ORDER BY season_start_year, kickoff_utc, match_id"
    )).fetchall()
    return [{"match_id": r.match_id, "league": r.league_shortcut, "season": r.season_start_year,
             "kickoff": r.kickoff_utc, "home": r.home_team_id, "away": r.away_team_id,
             "hg": r.home_goals_ft, "ag": r.away_goals_ft} for r in rows]


def update_elo(engine):
    """Recompute ratings, refit on training seasons, backtest and store everything.

    Idempotent: the same raw data always gives the same tables.
    Returns the number of rows written to elo_rating.
    """
    with engine.begin() as conn:
        conn.exec_driver_sql((SQL_DIR / "04_model_tables.sql").read_text(encoding="utf-8"))
        matches = _load_matches(conn)
    if not matches:
        print("  no finished matches - Elo skipped")
        return 0

    params = fit_parameters(matches)
    records = run_elo(matches, params["k"], params["home_bonus"])
    metrics, calibration = evaluate(records, matches, params)

    elo_rows = []
    for r in records:
        elo_rows.append({"t": r["home"], "m": r["match_id"], "b": round(r["home_before"], 2),
                         "a": round(r["home_after"], 2), "k": round(r["k_eff"], 2)})
        elo_rows.append({"t": r["away"], "m": r["match_id"], "b": round(r["away_before"], 2),
                         "a": round(r["away_after"], 2), "k": round(r["k_eff"], 2)})

    with engine.begin() as conn:
        conn.execute(text("DELETE FROM elo_rating"))
        conn.execute(text(
            "INSERT INTO elo_rating (team_id, match_id, rating_before, rating_after, k_factor) "
            "VALUES (:t, :m, :b, :a, :k)"), elo_rows)
        conn.execute(text("DELETE FROM model_params"))
        conn.execute(text(
            "INSERT INTO model_params (id, k, home_bonus, draw_margin, goal_scale, mu_home, "
            "mu_away, train_seasons, test_seasons, train_brier, fitted_at) VALUES "
            "(1, :k, :home_bonus, :draw_margin, :goal_scale, :mu_home, :mu_away, "
            ":train, :test, :train_brier, :now)"),
            {**params, "train": f"2010-{TRAIN_LAST_SEASON}", "test": f"{TEST_FIRST_SEASON}-2025",
             "now": datetime.now(timezone.utc)})
        conn.execute(text("DELETE FROM model_metrics"))
        conn.execute(text(
            "INSERT INTO model_metrics (league_scope, model, n_matches, brier, accuracy) "
            "VALUES (:league_scope, :model, :n_matches, :brier, :accuracy)"), metrics)
        conn.execute(text("DELETE FROM model_calibration"))
        if calibration:
            conn.execute(text(
                "INSERT INTO model_calibration (league_scope, outcome_class, bucket, n, "
                "mean_pred, actual_freq) VALUES (:league_scope, :outcome_class, :bucket, :n, "
                ":mean_pred, :actual_freq)"), calibration)

    print(f"  fitted: K={params['k']:.0f}, home bonus={params['home_bonus']:.0f}, "
          f"draw margin={params['draw_margin']:.0f}, goal scale={params['goal_scale']:.2f}")
    for m in metrics:
        if m["league_scope"] == "all":
            print(f"  test Brier ({m['model']:8}): {m['brier']:.4f}  accuracy {m['accuracy']:.3f}")
    return len(elo_rows)
