"""Find a map position for each place in data/areas.json and data/places_extra.json, once.

Uses OpenStreetMap's Nominatim service within its usage policy: at most one
request a second, an identifying User-Agent, and results kept in
data/coords.json so each name is looked up only once. Run it after the area
list grows:  python tools/geocode.py

Positions are approximate: a locality name can match a street or a colony of
the same name. Only matches inside the Hyderabad metro area are kept.
"""

import json
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AREAS = ROOT / "data" / "areas.json"
COORDS = ROOT / "data" / "coords.json"
USER_AGENT = "HyderabadWaterAlerts/0.1 (+https://github.com/gayathri202/water-alerts)"
# west, north, east, south: the Hyderabad metro area and its outskirts
VIEWBOX = (78.05, 17.75, 78.80, 17.10)
GOOD_TYPES = {"suburb", "neighbourhood", "quarter", "residential", "village", "hamlet", "locality",
              "city_district", "town", "isolated_dwelling", "administrative", "city", "allotments"}


def lookup(name: str):
    q = urllib.parse.urlencode({
        "q": f"{name}, Hyderabad, Telangana, India", "format": "jsonv2", "limit": 3,
        "viewbox": ",".join(map(str, VIEWBOX)), "bounded": 1, "countrycodes": "in",
    })
    req = urllib.request.Request(f"https://nominatim.openstreetmap.org/search?{q}", headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=30) as r:
        results = json.load(r)
    for res in results:
        if res.get("type") in GOOD_TYPES or res.get("category") in ("place", "boundary", "landuse"):
            return [round(float(res["lat"]), 5), round(float(res["lon"]), 5)]
    return None  # only a street, shop or other non-area match: leave it off the map rather than guess


def main(limit=None):
    sys.path.insert(0, str(ROOT))
    from wateralerts.areas import load_gazetteer  # includes data/places_extra.json
    areas = load_gazetteer(str(AREAS))
    coords = json.loads(COORDS.read_text(encoding="utf-8")) if COORDS.exists() else {}
    todo = [a for a in areas if a["id"] not in coords]
    if limit:
        todo = todo[:limit]
    print(f"{len(todo)} places to look up")
    for i, a in enumerate(todo, 1):
        try:
            coords[a["id"]] = lookup(a["name"])
        except Exception as e:  # stop politely on errors; the rest are tried next run
            print("stopped:", e)
            break
        if i % 25 == 0:
            COORDS.write_text(json.dumps(coords, indent=0, sort_keys=True), encoding="utf-8")
            print(i, "done")
        time.sleep(1.1)  # Nominatim allows at most one request a second
    COORDS.write_text(json.dumps(coords, indent=0, sort_keys=True), encoding="utf-8")
    found = sum(1 for v in coords.values() if v)
    print(f"{found} of {len(coords)} places have a position")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
