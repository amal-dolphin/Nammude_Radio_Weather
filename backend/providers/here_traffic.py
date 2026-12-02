import asyncio
from datetime import timedelta

import httpx

try:
    from backend.core import env, iso, now_utc, parse_iso
    from backend.providers import ProviderError, describe_http_error
except ModuleNotFoundError:
    from core import env, iso, now_utc, parse_iso
    from providers import ProviderError, describe_http_error

BASE = "https://data.traffic.hereapi.com/v7"
PROVIDER = "HERE Traffic v7"
CRITICALITY_RANK = {"critical": 0, "major": 1, "minor": 2, "lowImpact": 3}
STALE_AFTER = timedelta(minutes=20)
MAX_INCIDENTS = 12
MAX_FLOW = 6
PLANNED_TYPES = {"construction", "plannedEvent", "laneRestriction"}


def road_tokens(areas: list[dict]) -> set[str]:
    out = set()
    for a in areas:
        for road in a.get("roads", []):
            for part in road.replace(")", "").split("("):
                if len(part.strip()) >= 3:
                    out.add(part.strip().lower())
    return out


def geometry_param(area: dict) -> str:
    g = area.get("geometry", "circle")
    if g == "bbox":
        b = area["bbox"]
        return f"bbox:{b['west']},{b['south']},{b['east']},{b['north']}"
    if g == "corridor":
        return f"corridor:{area['corridor_polyline']};r={int(area.get('corridor_width_m') or 500)}"
    return f"circle:{area['lat']},{area['lng']};r={int(area['radius_m'])}"


async def _get(client: httpx.AsyncClient, path: str, area: dict) -> dict:
    r = await client.get(f"{BASE}{path}", params={
        "in": geometry_param(area), "locationReferencing": "shape", "apiKey": env("HERE_API_KEY")})
    r.raise_for_status()
    return r.json()


def _text(v) -> str:
    return ((v or {}).get("value") or "").strip() if isinstance(v, dict) else (v or "").strip()


def _normalize_incidents(data: dict, area: dict, retrieved: str) -> list[dict]:
    out = []
    now = now_utc()
    for r in data.get("results", []) or []:
        d = r.get("incidentDetails") or {}
        loc = r.get("location") or {}
        end = parse_iso(d.get("endTime"))
        if end and end < now:
            continue
        iid = str(d.get("originalId") or d.get("id") or "")
        if not iid:
            continue
        out.append({
            "incident_id": iid,
            "areas": [area["name"]],
            "location": (loc.get("description") or "").strip(),
            "description": _text(d.get("description")) or _text(d.get("summary")),
            "type": d.get("type") or "other",
            "severity": d.get("criticality") or "unknown",
            "road_closed": bool(d.get("roadClosed")),
            "start_time": d.get("startTime"),
            "end_time": d.get("endTime"),
            "provider_updated": d.get("entryTime") or data.get("sourceUpdated"),
            "retrieved_at": retrieved,
        })
    return out


def _normalize_flow(data: dict, area: dict, retrieved: str, units: str) -> list[dict]:
    out = []
    factor, unit = (2.23694, "mph") if units == "imperial" else (3.6, "km/h")
    for r in data.get("results", []) or []:
        desc = ((r.get("location") or {}).get("description") or "").strip()
        f = r.get("currentFlow") or {}
        jam = f.get("jamFactor")
        if not desc or jam is None:
            continue
        closed = f.get("traversability") == "closed"
        if not closed and (jam < 5 or (f.get("confidence") is not None and f["confidence"] < 0.6)):
            continue
        speed = f.get("speed")
        free = f.get("freeFlow")
        out.append({
            "location": desc, "area": area["name"], "jam_factor": round(jam, 1), "closed": closed,
            "speed": round(speed * factor) if speed is not None else None,
            "free_flow": round(free * factor) if free is not None else None,
            "speed_unit": unit, "provider_updated": data.get("sourceUpdated"), "retrieved_at": retrieved,
        })
    return out


async def fetch_traffic(areas: list[dict], units: str) -> dict:
    """Return {ok, error, incidents, flow, area_status, source_updated, retrieved_at, stale}."""
    retrieved = iso()
    if not env("HERE_API_KEY"):
        return {"ok": False, "error": f"{PROVIDER}: HERE_API_KEY is not configured.", "incidents": [], "flow": [],
                "area_status": [], "retrieved_at": retrieved, "source_updated": None, "stale": False}
    incidents: dict[str, dict] = {}
    flow: dict[str, dict] = {}
    area_status, sources = [], []
    async with httpx.AsyncClient(timeout=15) as client:
        for area in areas:
            status = {"area": area["name"], "incidents_ok": False, "flow_ok": False, "errors": []}
            inc_res, flow_res = await asyncio.gather(_get(client, "/incidents", area), _get(client, "/flow", area),
                                                     return_exceptions=True)
            if isinstance(inc_res, Exception):
                status["errors"].append(describe_http_error(f"{PROVIDER} /incidents", inc_res))
            else:
                status["incidents_ok"] = True
                status["incident_count"] = len(inc_res.get("results") or [])
                if inc_res.get("sourceUpdated"):
                    sources.append(inc_res["sourceUpdated"])
                for inc in _normalize_incidents(inc_res, area, retrieved):
                    text = f"{inc['location']} {inc['description']}".strip().lower()
                    key = f"{inc['type']}|{inc['road_closed']}|{text}" if text else inc["incident_id"]
                    if key in incidents:
                        existing = incidents[key]
                        existing["areas"] = sorted(set(existing["areas"]) | set(inc["areas"]))
                    else:
                        incidents[key] = inc
            if isinstance(flow_res, Exception):
                status["errors"].append(describe_http_error(f"{PROVIDER} /flow", flow_res))
            else:
                status["flow_ok"] = True
                for item in _normalize_flow(flow_res, area, retrieved, units):
                    prev = flow.get(item["location"])
                    if prev is None or item["jam_factor"] > prev["jam_factor"]:
                        flow[item["location"]] = item
            area_status.append(status)

    tokens = road_tokens(areas)

    def rank(i):
        text = f"{i['location']} {i['description']}".lower()
        sev = 0 if i["road_closed"] else CRITICALITY_RANK.get(i["severity"], 4)
        on_key_road = any(t in text for t in tokens)
        planned = i["type"] in PLANNED_TYPES
        recency = -(parse_iso(i["provider_updated"]) or now_utc()).timestamp()
        return (sev > 1, not on_key_road, sev, planned, recency)

    ranked = sorted(incidents.values(), key=rank)
    any_inc_ok = any(s["incidents_ok"] for s in area_status)
    errors = [e for s in area_status for e in s["errors"]]
    source_updated = max(sources) if sources else None
    stale = bool(source_updated and parse_iso(source_updated) and now_utc() - parse_iso(source_updated) > STALE_AFTER)
    return {
        "ok": any_inc_ok,
        "error": "; ".join(errors) if errors else None,
        "incidents": ranked[:MAX_INCIDENTS],
        "incidents_dropped": max(0, len(ranked) - MAX_INCIDENTS),
        "flow": sorted(flow.values(), key=lambda f: (not f["closed"], -f["jam_factor"]))[:MAX_FLOW],
        "area_status": area_status,
        "source_updated": source_updated,
        "retrieved_at": retrieved,
        "stale": stale,
    }


__all__ = ["fetch_traffic", "ProviderError"]
