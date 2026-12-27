"""Monte Carlo season simulation.

For a league-season and a matchday m ("as of m"), the matches of matchdays 1..m
count as played (real results). All fixtures after matchday m are simulated
10,000 times with Poisson goals whose means come from the Elo ratings at that
moment:  lambda_home = mu_home * exp(scale * (R_home - R_away) / 400),
         lambda_away = mu_away * exp(-scale * (R_home - R_away) / 400).

Everything is vectorised with numpy: no Python loop over simulations.
Simplification: ratings are held fixed during one simulated season.
Final table order: points, goal difference, goals scored, then a coin flip.
"""
from bisect import bisect_right
from datetime import datetime, timezone

import numpy as np
from sqlalchemy import text

N_SIMS = 10_000
TOP_N = 4
RELEGATION_N = 3


def poisson_means(rating_home, rating_away, params):
    """Expected goals of the home and the away team from the Elo rating difference."""
    x = (np.asarray(rating_home, dtype=float) - np.asarray(rating_away, dtype=float)) / 400.0
    lam_home = float(params["mu_home"]) * np.exp(float(params["goal_scale"]) * x)
    lam_away = float(params["mu_away"]) * np.exp(-float(params["goal_scale"]) * x)
    return lam_home, lam_away


def simulate_table(points, goal_diff, goals_for, fix_home, fix_away,
                   lam_home, lam_away, n_sims, rng):
    """Simulate the remaining fixtures n_sims times and rank the teams each time.

    points, goal_diff, goals_for: current numbers per team (arrays, one per team)
    fix_home, fix_away: team index of home/away team for each remaining fixture
    lam_home, lam_away: Poisson means for each remaining fixture
    Returns dict of arrays (one value per team): expected_points, p_title,
    p_top4, p_relegation.
    """
    n_teams = len(points)
    n_fix = len(fix_home)
    points = np.asarray(points, dtype=np.float64)
    goal_diff = np.asarray(goal_diff, dtype=np.float64)
    goals_for = np.asarray(goals_for, dtype=np.float64)

    if n_fix:
        fix_home = np.asarray(fix_home, dtype=int)
        fix_away = np.asarray(fix_away, dtype=int)
        hg = rng.poisson(lam_home, size=(n_sims, n_fix)).astype(np.float32)
        ag = rng.poisson(lam_away, size=(n_sims, n_fix)).astype(np.float32)
        home_onehot = np.zeros((n_fix, n_teams), dtype=np.float32)
        away_onehot = np.zeros((n_fix, n_teams), dtype=np.float32)
        home_onehot[np.arange(n_fix), fix_home] = 1.0
        away_onehot[np.arange(n_fix), fix_away] = 1.0
        draw = (hg == ag).astype(np.float32)
        home_pts = (hg > ag) * np.float32(3.0) + draw
        away_pts = (ag > hg) * np.float32(3.0) + draw
        final_pts = points + (home_pts @ home_onehot + away_pts @ away_onehot)
        final_gd = goal_diff + ((hg - ag) @ home_onehot + (ag - hg) @ away_onehot)
        final_gf = goals_for + (hg @ home_onehot + ag @ away_onehot)
    else:
        final_pts = np.tile(points, (n_sims, 1))
        final_gd = np.tile(goal_diff, (n_sims, 1))
        final_gf = np.tile(goals_for, (n_sims, 1))

    final_pts = final_pts.astype(np.float64)
    score = (final_pts * 1e6 + final_gd.astype(np.float64) * 1e3
             + final_gf.astype(np.float64) + rng.random((n_sims, n_teams)))
    order = np.argsort(-score, axis=1)        # team indices, best first
    rank = np.argsort(order, axis=1)          # position of each team (0 = champion)
    return {
        "expected_points": final_pts.mean(axis=0),
        "p_title": (rank == 0).mean(axis=0),
        "p_top4": (rank < TOP_N).mean(axis=0),
        "p_relegation": (rank >= n_teams - RELEGATION_N).mean(axis=0),
    }


# ---------------------------------------------------------------- database part
def _load_params(conn):
    row = conn.execute(text(
        "SELECT k, home_bonus, draw_margin, goal_scale, mu_home, mu_away FROM model_params"
    )).mappings().first()
    return dict(row) if row else None


def _season_inputs(conn, league, season):
    matches = conn.execute(text(
        "SELECT match_id, matchday, home_team_id, away_team_id, home_goals_ft, away_goals_ft, "
        "is_finished FROM fact_match WHERE league_shortcut = :l AND season_start_year = :s "
        "ORDER BY matchday, kickoff_utc, match_id"), {"l": league, "s": season}).fetchall()
    ratings = conn.execute(text(
        "SELECT e.team_id, m.matchday, e.rating_before, e.rating_after "
        "FROM elo_rating e JOIN fact_match m ON m.match_id = e.match_id "
        "WHERE m.league_shortcut = :l AND m.season_start_year = :s "
        "ORDER BY m.matchday, m.kickoff_utc, e.match_id"), {"l": league, "s": season}).fetchall()
    return matches, ratings


def simulate_season(engine, league, season, params, n_sims=N_SIMS):
    """Simulate a league-season as of every matchday 0..max and store sim_results."""
    with engine.connect() as conn:
        matches, ratings = _season_inputs(conn, league, season)
    teams = sorted({m.home_team_id for m in matches} | {m.away_team_id for m in matches})
    if len(teams) < TOP_N + RELEGATION_N or not ratings:
        print(f"  {league} {season}: not enough data, skipped")
        return 0
    index = {t: i for i, t in enumerate(teams)}
    n_teams = len(teams)
    last_matchday = max(m.matchday for m in matches)

    per_team = {t: [] for t in teams}                       # (matchday, before, after)
    for r in ratings:
        per_team[r.team_id].append((r.matchday, float(r.rating_before), float(r.rating_after)))
    for entries in per_team.values():
        entries.sort()
    matchdays_of = {t: [e[0] for e in per_team[t]] for t in teams}

    def ratings_as_of(m):
        out = np.empty(n_teams)
        for t in teams:
            entries = per_team[t]
            pos = bisect_right(matchdays_of[t], m)
            out[index[t]] = entries[pos - 1][2] if pos > 0 else entries[0][1]
        return out

    points = np.zeros(n_teams)
    goal_diff = np.zeros(n_teams)
    goals_for = np.zeros(n_teams)
    run_at = datetime.now(timezone.utc)
    rows = []
    league_code = 1 if league == "bl1" else 2
    for m in range(0, last_matchday + 1):
        if m > 0:                                           # add the real results of matchday m
            for match in matches:
                if match.matchday == m and match.is_finished:
                    h, a = index[match.home_team_id], index[match.away_team_id]
                    hg, ag = match.home_goals_ft, match.away_goals_ft
                    points[h] += 3 if hg > ag else 1 if hg == ag else 0
                    points[a] += 3 if ag > hg else 1 if hg == ag else 0
                    goal_diff[h] += hg - ag
                    goal_diff[a] += ag - hg
                    goals_for[h] += hg
                    goals_for[a] += ag
        remaining = [x for x in matches if x.matchday > m]
        rating = ratings_as_of(m)
        fix_home = [index[x.home_team_id] for x in remaining]
        fix_away = [index[x.away_team_id] for x in remaining]
        lam_h, lam_a = poisson_means(rating[fix_home], rating[fix_away], params) if remaining \
            else (np.array([]), np.array([]))
        rng = np.random.default_rng([season, m, league_code])   # reproducible
        result = simulate_table(points, goal_diff, goals_for, fix_home, fix_away,
                                lam_h, lam_a, n_sims, rng)
        for t in teams:
            i = index[t]
            rows.append({
                "l": league, "s": season, "m": m, "t": t,
                "ep": round(float(result["expected_points"][i]), 1),
                "pt": round(float(result["p_title"][i]), 4),
                "p4": round(float(result["p_top4"][i]), 4),
                "pr": round(float(result["p_relegation"][i]), 4),
                "n": n_sims, "run": run_at,
            })

    with engine.begin() as conn:                            # replace this league-season as a set
        conn.execute(text("DELETE FROM sim_results WHERE league_shortcut = :l "
                          "AND season_start_year = :s"), {"l": league, "s": season})
        conn.execute(text(
            "INSERT INTO sim_results (league_shortcut, season_start_year, as_of_matchday, team_id, "
            "expected_points, p_title, p_top4, p_relegation, n_sims, run_at) VALUES "
            "(:l, :s, :m, :t, :ep, :pt, :p4, :pr, :n, :run)"), rows)
    print(f"  simulated {league} {season}: {last_matchday + 1} matchdays x {n_teams} teams "
          f"x {n_sims} simulations")
    return len(rows)


def simulate_latest(engine, n_sims=N_SIMS):
    """Pipeline step: simulate the latest season (both leagues) and two bl1 seasons before it."""
    with engine.connect() as conn:
        params = _load_params(conn)
        latest = conn.execute(text(
            "SELECT MAX(season_start_year) FROM fact_match WHERE is_finished")).scalar()
    if params is None or latest is None:
        print("  no Elo parameters yet - simulation skipped")
        return 0
    targets = [("bl1", latest), ("bl2", latest), ("bl1", latest - 1), ("bl1", latest - 2)]
    return sum(simulate_season(engine, league, season, params, n_sims)
               for league, season in targets)
