import requests, json

url = "https://api.openligadb.de/getmatchdata/bl1/2024"
r = requests.get(url, timeout=30)
print(r.status_code)
matches = r.json()
print(len(matches), "matches")
print(json.dumps(matches[0], indent=2)[:3000])