import json
from pathlib import Path

HALFTIME_NAMES = {"Halbzeit", "Halbzeitergebnis"}

def parse_scores(match):
    """Return ((home_ht, away_ht), (home_ft, away_ft)). Missing values are None."""
    halftime = (None, None)
    final = (None, None)
    for result in match["matchResults"]:
        name = result["resultName"]
        scores = (result["pointsTeam1"], result["pointsTeam2"])
        if name == "Endergebnis":
            final = scores
        elif name in HALFTIME_NAMES:
            halftime = scores
    return halftime, final

total = missing_final = missing_ht = 0
for file in sorted(Path("data/raw").glob("*.json")):
    for match in json.loads(file.read_text()):
        halftime, final = parse_scores(match)
        total += 1
        if final[0] is None:
            missing_final += 1
        if halftime[0] is None:
            missing_ht += 1

print("Matches checked:", total)
print("Missing final score:", missing_final)
print("Missing halftime score:", missing_ht)