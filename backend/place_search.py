"""Place type-ahead for coverage areas (HERE Autosuggest), biased to and limited around the market."""
import httpx

try:
    from backend.core import env
    from backend.dma_catalog import _km
except ModuleNotFoundError:
    from core import env
    from dma_catalog import _km

US_CENTER = (39.83, -98.58)
MAX_KM_FROM_MARKET = 250
RADIUS_BY_KIND = {"neighborhood": 5000, "city": 15000, "county": 40000}


def _kind(item: dict) -> str | None:
    if item.get("resultType") == "administrativeArea":
        return "county" if item.get("administrativeAreaType") == "county" else None
    if item.get("resultType") == "locality":
        return "neighborhood" if item.get("localityType") in ("district", "subdistrict") else "city"
    return None


async def suggest_places(q: str, near: tuple[float, float] | None) -> list[dict]:
    center = near or US_CENTER
    async with httpx.AsyncClient(timeout=10) as client:
        r = await client.get("https://autosuggest.search.hereapi.com/v1/autosuggest", params={
            "q": q, "at": f"{center[0]},{center[1]}", "in": "countryCode:USA", "limit": 20, "apiKey": env("HERE_API_KEY")})
        r.raise_for_status()
    out = []
    for item in r.json().get("items") or []:
        kind, pos = _kind(item), item.get("position")
        if not kind or not pos:
            continue
        km = _km(center, (pos["lat"], pos["lng"]))
        if near and km > MAX_KM_FROM_MARKET:
            continue
        addr = item.get("address") or {}
        parts = [p.strip() for p in item.get("title", "").replace(", United States", "").split(",")]
        state = addr.get("stateCode") or (parts[-1] if len(parts) > 1 and len(parts[-1]) == 2 else None)
        city = addr.get("city") or (parts[1] if kind == "neighborhood" and len(parts) > 2 else (parts[0] if kind == "city" else None))
        name = parts[0]
        out.append({"title": ", ".join(parts), "name": name, "city": city, "state": state, "kind": kind, "lat": round(pos["lat"], 5),
                    "lng": round(pos["lng"], 5), "distance_km": round(km), "radius_m": RADIUS_BY_KIND[kind]})
    return out[:8]
