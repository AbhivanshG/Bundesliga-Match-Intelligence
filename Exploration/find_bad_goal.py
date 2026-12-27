import json
from pathlib import Path

for path in sorted(Path("data/raw").glob("*.json")):
    for m in json.loads(path.read_text(encoding="utf-8")):
        for g in m.get("goals") or []:
            if g.get("scoreTeam1") is None or g.get("scoreTeam2") is None:
                print(path.stem, m["matchID"], m["team1"]["teamName"], "vs", m["team2"]["teamName"])
                print(json.dumps(g, indent=2, ensure_ascii=False))