import json
import re
from pathlib import Path

import httpx

try:
    from backend.core import env, log
    from backend.road_suggest import suggest_roads
except ModuleNotFoundError:
    from core import env, log
    from road_suggest import suggest_roads

CATALOG = json.loads((Path(__file__).parent / "data" / "us_dmas.json").read_text())
BY_SLUG = {d["slug"]: d for d in CATALOG}
STARTER_RADIUS_M = 25000
MAX_DISTANCE_KM = 250
CITY_OVERRIDES = {"tri-cities-tn-va-tn": ["Johnson City", "Kingsport", "Bristol"]}


def _km(a: tuple, b: tuple) -> float:
    from math import asin, cos, radians, sin, sqrt
    dlat, dlng = radians(b[0] - a[0]), radians(b[1] - a[1])
    h = sin(dlat / 2) ** 2 + cos(radians(a[0])) * cos(radians(b[0])) * sin(dlng / 2) ** 2
    return 12742 * asin(sqrt(h))


def market_cities(entry: dict) -> list[str]:
    """City names that appear in the market name, e.g. 'Tyler–Longview (Lufkin–Nacogdoches)' -> 4 cities."""
    if entry["slug"] in CITY_OVERRIDES:
        return CITY_OVERRIDES[entry["slug"]]
    name = entry["name"].split(", ")[0] if "(" not in entry["name"] else entry["name"]
    parts = re.split(r"[–()]| and ", name)
    cities = [p.strip().split(",")[0].strip() for p in parts if p.strip()]
    cities = [entry["principal_city"]] + [c for c in cities if c and c != entry["principal_city"]]
    return list(dict.fromkeys(cities))[:6]


async def starter_areas(entry: dict) -> list[dict]:
    """One circle per city named in the market (geocoded with HERE); falls back to the principal city."""
    areas = []
    key = env("HERE_API_KEY")
    async with httpx.AsyncClient(timeout=15) as client:
        for i, city in enumerate(market_cities(entry)):
            if i == 0:
                lat, lng = entry["lat"], entry["lng"]
            elif key:
                try:
                    r = await client.get("https://geocode.search.hereapi.com/v1/geocode", params={
                        "q": city, "at": f"{entry['lat']},{entry['lng']}", "types": "city", "limit": 1,
                        "in": "countryCode:USA", "apiKey": key})
                    r.raise_for_status()
                    item = (r.json().get("items") or [None])[0]
                except httpx.HTTPError:
                    item = None
                if not item or _km((entry["lat"], entry["lng"]), (item["position"]["lat"], item["position"]["lng"])) > MAX_DISTANCE_KM:
                    continue
                lat, lng = item["position"]["lat"], item["position"]["lng"]
            else:
                continue
            areas.append({"id": f"area_{re.sub(r'[^a-z0-9]+', '_', city.lower())}"[:40], "name": f"{city} area",
                          "geometry": "circle", "lat": round(lat, 5), "lng": round(lng, 5), "radius_m": STARTER_RADIUS_M,
                          "bbox": None, "corridor_polyline": None, "corridor_width_m": 500, "is_default": True,
                          "roads": [], "cities": [city], "neighborhoods": []})
    for area in areas:
        try:
            area["roads"] = await suggest_roads(area)
        except Exception as exc:  # roads are optional; setup still succeeds
            log.warning("road suggestion failed for %s: %s", area["name"], type(exc).__name__)
    return areas
