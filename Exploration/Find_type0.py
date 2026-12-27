import json
from pathlib import Path

for file in sorted(Path("data/raw").glob("*.json")):
    matches = json.loads(file.read_text())
    count = sum(
        1 for m in matches
        for r in m["matchResults"] if r["resultTypeID"] == 0
    )
    if count:
        print(file.stem, "has", count, "results with typeID 0")
        print(json.dumps(matches[0]["matchResults"], indent=2))