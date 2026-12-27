import json
import time
from pathlib import Path
import requests

OUT_DIR = Path("data/raw_tables")
OUT_DIR.mkdir(parents=True, exist_ok=True)

for league in ["bl1", "bl2"]:
    for season in range(2010, 2026):
        target = OUT_DIR / f"table_{league}_{season}.json"
        if target.exists():
            continue
        try:
            response = requests.get(
                f"https://api.openligadb.de/getbltable/{league}/{season}", timeout=30
            )
            response.raise_for_status()
            data = response.json()
            target.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
            print(league, season, len(data), "teams")
        except requests.exceptions.RequestException as error:
            print("Failed:", league, season, error)
        time.sleep(1)

# show one entry so we can see the exact field names
sample = json.loads((OUT_DIR / "table_bl1_2024.json").read_text(encoding="utf-8"))
print(json.dumps(sample[0], indent=2, ensure_ascii=False))