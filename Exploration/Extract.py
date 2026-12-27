import json
import time
from pathlib import Path
import requests

BASE_URL = "https://api.openligadb.de"
RAW_DIR = Path("data/raw")
RAW_DIR.mkdir(parents=True, exist_ok=True)

def get_data(path):
    """Call one OpenLigaDB endpoint and return the JSON, or None on failure."""
    try:
        response = requests.get(f"{BASE_URL}/{path}", timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.exceptions.RequestException as error:
        print(f"Failed: {path} -> {error}")
        return None
    finally:
        time.sleep(1)

for league in ["bl1", "bl2"]:
    for season in range(2010, 2026):
        target = RAW_DIR / f"{league}_{season}.json"
        if target.exists():
            continue
        matches = get_data(f"getmatchdata/{league}/{season}")
        if matches:
            target.write_text(json.dumps(matches))
            print(league, season, len(matches), "matches")