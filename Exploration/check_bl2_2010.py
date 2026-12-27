import json
from pathlib import Path

table = json.loads(Path("data/raw_tables/table_bl2_2010.json").read_text(encoding="utf-8"))
for t in table[:5]:
    print(t["teamName"], "| points:", t["points"], "| matches:", t["matches"],
          "| won:", t["won"], "| goals:", t["goals"])