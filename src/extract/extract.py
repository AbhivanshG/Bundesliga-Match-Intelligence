"""Step 1 - Extract: call the OpenLigaDB API and keep every response as a raw file.

Modes
-----
full         every raw file is (re)loaded into the database; only files that
             are missing on disk are downloaded.
incremental  finished historical seasons are skipped. The latest season and
             any season that is incomplete are fetched again, and are loaded
             only if lastUpdateDateTime or the match count changed.
offline      never calls the API; rebuilds the database from the raw files.
"""
import json
import time

import requests

from src.config import (
    BASE_URL,
    FIRST_SEASON,
    LAST_SEASON,
    LEAGUES,
    MATCHES_PER_SEASON,
    RAW_DIR,
    RAW_TABLES_DIR,
)


def get_json(path, attempts=3):
    """Call one OpenLigaDB endpoint. Returns the JSON, or None after all retries fail.

    Waits 1 second after every call (volunteer-run server, be polite).
    """
    for attempt in range(1, attempts + 1):
        try:
            response = requests.get(f"{BASE_URL}/{path}", timeout=30)
            response.raise_for_status()
            return response.json()
        except (requests.exceptions.RequestException, ValueError) as error:
            print(f"  API call failed ({path}), attempt {attempt}/{attempts}: {error}")
        finally:
            time.sleep(1)
    return None


def match_file(league, season):
    """Path of the raw match file, e.g. data/raw/bl1_2024.json."""
    return RAW_DIR / f"{league}_{season}.json"


def table_file(league, season):
    """Path of the raw official-table file."""
    return RAW_TABLES_DIR / f"table_{league}_{season}.json"


def is_complete(matches):
    """A season is complete only with exactly 306 matches, all finished."""
    return len(matches) == MATCHES_PER_SEASON and all(
        m.get("matchIsFinished") for m in matches
    )


def latest_update(matches):
    """Newest lastUpdateDateTime in a list of matches (text, '' if none)."""
    return max((m.get("lastUpdateDateTime") or "" for m in matches), default="")


def _save(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def extract_all(mode, info, offline=False):
    """Fetch what is needed and return the (league, season) pairs to load."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    RAW_TABLES_DIR.mkdir(parents=True, exist_ok=True)
    to_load, failed, rows_fetched = [], [], 0

    for league in LEAGUES:
        for season in range(FIRST_SEASON, LAST_SEASON + 1):
            path = match_file(league, season)
            changed = False
            if not path.exists():
                if not offline:
                    data = get_json(f"getmatchdata/{league}/{season}")
                    if data:
                        _save(path, data)
                        rows_fetched += len(data)
                        changed = True
                    else:
                        failed.append(f"matches {league} {season}")
            elif mode == "incremental" and not offline:
                old = json.loads(path.read_text(encoding="utf-8"))
                if is_complete(old) and season < LAST_SEASON:
                    print(f"  skip {league} {season} (finished historical season)")
                else:
                    data = get_json(f"getmatchdata/{league}/{season}")
                    if data and (
                        len(data) != len(old) or latest_update(data) != latest_update(old)
                    ):
                        _save(path, data)
                        rows_fetched += len(data)
                        changed = True
                        print(f"  changed {league} {season}")
            if path.exists() and (mode == "full" or offline or changed):
                to_load.append((league, season))

    if not offline:
        for league in LEAGUES:
            for season in range(FIRST_SEASON, LAST_SEASON + 1):
                path = table_file(league, season)
                refresh = (not path.exists()) or (
                    mode == "incremental" and season == LAST_SEASON
                )
                if refresh:
                    data = get_json(f"getbltable/{league}/{season}")
                    if data:
                        _save(path, data)
                    elif not path.exists():
                        failed.append(f"table {league} {season}")

    info["rows_extracted"] = rows_fetched
    if failed:
        raise RuntimeError("Could not download: " + ", ".join(failed))
    print(f"  extract done: {rows_fetched} matches downloaded, {len(to_load)} files to load")
    return to_load
