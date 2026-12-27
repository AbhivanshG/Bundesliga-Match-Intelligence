import json
from pathlib import Path
from collections import Counter

RAW_DIR = Path("data/raw")

result_types = Counter()
unfinished = []
no_results = 0
shown = 0

for file in sorted(RAW_DIR.glob("*.json")):
    matches = json.loads(file.read_text())
    for m in matches:
        if not m["matchIsFinished"]:
            unfinished.append(file.stem)
        if not m["matchResults"]:
            no_results += 1
        for r in m["matchResults"]:
            result_types[(r["resultTypeID"], r["resultName"])] += 1
        # print the results of 3 matches so we can read them
        if shown < 3 and m["matchResults"]:
            print(file.stem, m["team1"]["teamName"], "vs", m["team2"]["teamName"])
            print(json.dumps(m["matchResults"], indent=2))
            shown += 1

print("\nResult types found (typeID, name): count")
for key, count in result_types.items():
    print(key, count)

print("\nUnfinished matches:", len(unfinished))
print(Counter(unfinished))
print("Matches with no results at all:", no_results)