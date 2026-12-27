"""Step 2 - Transform: flatten the nested OpenLigaDB JSON into table-shaped rows.

Results are identified by resultName, never by resultTypeID, because one
league-season (bl2 2010) uses typeID 0 for everything.
"""

HALFTIME_NAMES = {"Halbzeit", "Halbzeitergebnis"}
FINAL_NAME = "Endergebnis"


def parse_scores(match):
    """Return ((home_ht, away_ht), (home_ft, away_ft)). Missing values are None."""
    halftime, final = (None, None), (None, None)
    for result in match.get("matchResults") or []:
        scores = (result.get("pointsTeam1"), result.get("pointsTeam2"))
        if result.get("resultName") == FINAL_NAME:
            final = scores
        elif result.get("resultName") in HALFTIME_NAMES:
            halftime = scores
    return halftime, final


def parse_team(team):
    """One row for dim_team."""
    return {
        "team_id": team["teamId"],
        "team_name": team["teamName"],
        "short_name": team.get("shortName"),
        "icon_url": team.get("teamIconUrl"),
    }


def parse_venue(location):
    """One row for dim_venue, or None when the match has no venue."""
    if not location or location.get("locationID") is None:
        return None
    return {
        "venue_id": location["locationID"],
        "city": location.get("locationCity"),
        "stadium": location.get("locationStadium"),
    }


def parse_match(match, league, season, venue_id):
    """One row for fact_match, or None when the kickoff time is missing."""
    kickoff = match.get("matchDateTimeUTC") or match.get("matchDateTime")
    if kickoff is None:
        return None
    (ht_home, ht_away), (ft_home, ft_away) = parse_scores(match)
    return {
        "match_id": match["matchID"],
        "league_shortcut": league,
        "season_start_year": season,
        "matchday": match["group"]["groupOrderID"],
        "kickoff_utc": kickoff,
        "home_team_id": match["team1"]["teamId"],
        "away_team_id": match["team2"]["teamId"],
        "home_goals_ht": ht_home,
        "away_goals_ht": ht_away,
        "home_goals_ft": ft_home,
        "away_goals_ft": ft_away,
        "is_finished": bool(match["matchIsFinished"]),
        "attendance": match.get("numberOfViewers"),
        "venue_id": venue_id,
        "last_update_utc": match.get("lastUpdateDateTime"),
    }


def parse_goal(goal, match_id):
    """One row for fact_goal, or None for an empty placeholder goal."""
    if goal.get("scoreTeam1") is None or goal.get("scoreTeam2") is None:
        return None
    return {
        "goal_id": goal["goalID"],
        "match_id": match_id,
        "minute": goal.get("matchMinute"),
        "scorer_id": goal.get("goalGetterID"),
        "scorer_name": goal.get("goalGetterName"),
        "score_home_after": goal["scoreTeam1"],
        "score_away_after": goal["scoreTeam2"],
        "is_penalty": bool(goal.get("isPenalty")),
        "is_own_goal": bool(goal.get("isOwnGoal")),
        "is_overtime": bool(goal.get("isOvertime")),
    }


def flatten_matches(league, season, matches):
    """Turn the list of match objects of one league-season into table rows."""
    teams, venues, match_rows, goal_rows = {}, {}, [], []
    skipped = {"no_kickoff": 0, "bad_goal": 0}
    for match in matches:
        for team in (match["team1"], match["team2"]):
            teams[team["teamId"]] = parse_team(team)
        venue = parse_venue(match.get("location"))
        if venue:
            venues[venue["venue_id"]] = venue
        row = parse_match(match, league, season, venue["venue_id"] if venue else None)
        if row is None:
            skipped["no_kickoff"] += 1
            continue
        match_rows.append(row)
        for goal in match.get("goals") or []:
            parsed = parse_goal(goal, match["matchID"])
            if parsed is None:
                skipped["bad_goal"] += 1
            else:
                goal_rows.append(parsed)
    return {
        "teams": teams,
        "venues": venues,
        "matches": match_rows,
        "goals": goal_rows,
        "skipped": skipped,
    }
