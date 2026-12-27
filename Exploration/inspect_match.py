import json
from pathlib import Path

matches = json.loads(Path("data/raw/bl1_2024.json").read_text())
m = matches[0]

print("TEAM1:", json.dumps(m["team1"], indent=2, ensure_ascii=False))
print("LOCATION:", json.dumps(m["location"], indent=2, ensure_ascii=False))
print("GROUP:", json.dumps(m["group"], indent=2, ensure_ascii=False))
print("LEAGUE:", m["leagueName"], m["leagueId"], m["leagueSeason"])
print("VIEWERS:", m["numberOfViewers"])
print("KICKOFF:", m["matchDateTimeUTC"], "| UPDATED:", m["lastUpdateDateTime"])
print("GOALS (first 2):", json.dumps(m["goals"][:2], indent=2, ensure_ascii=False))