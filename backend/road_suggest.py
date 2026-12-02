"""Suggest an area's important roads from real HERE Traffic v7 flow data (major road classes only)."""
import re
from collections import Counter

import httpx

try:
    from backend.core import env
    from backend.providers.here_traffic import BASE, geometry_param
except ModuleNotFoundError:
    from core import env
    from providers.here_traffic import BASE, geometry_param

NUMBERED = re.compile(r"^(I|US|[A-Z]{2}|SR|SH|FM|CR)-\d+[A-Z]?(-(LOOP|ALT|BUS|SPUR|BYP))?$")
NOT_HIGHWAY = ("NF-", "FR-", "CR-")
TITLE_SHORT = {"FWY", "HWY", "PKY", "RD", "ST", "AVE", "DR", "SAM", "OLD", "NEW", "THE", "AND", "OF", "BLVD"}
NAMED = re.compile(r"\b(TOLLWAY|BELTWAY|BELT|TURNPIKE|TPKE|PKWY|PARKWAY|FWY|FREEWAY|EXPY|EXPRESSWAY|HWY|BYPASS|LOOP)\b", re.I)
DIRECTION = re.compile(r"\s+(NORTHBOUND|SOUTHBOUND|EASTBOUND|WESTBOUND|INNER LOOP|OUTER LOOP)\b.*$", re.I)
TYPE_RANK = {"I": 0, "US": 1}
MAX_ROADS = 12


def _segments(desc: str) -> list[str]:
    desc = re.split(r"\s+AND\s+", desc, flags=re.I)[0]
    out = []
    for seg in desc.split("/"):
        seg = DIRECTION.sub("", seg).strip()
        if not seg or seg.lower().startswith("exit"):
            continue
        seg = seg.upper() if NUMBERED.match(seg.upper()) else seg
        if NUMBERED.match(seg):
            if not seg.startswith(NOT_HIGHWAY):
                out.append(seg)
        elif NAMED.search(seg):
            name = " ".join(w.capitalize() if w.isupper() and (len(w) > 3 or w in TITLE_SHORT) else w for w in seg.split())
            out.append(re.sub(r"^[NSEW]\s+|\s+[NSEW]$", "", name))
    return out


def rank_roads(descriptions: list[str]) -> list[str]:
    counts = Counter(s for d in descriptions for s in dict.fromkeys(_segments(d)))
    if not counts:
        return []

    def key(item):
        road, n = item
        prefix = road.split("-")[0] if NUMBERED.match(road) else None
        return (TYPE_RANK.get(prefix, 2 if prefix else 3), -n, road)

    numbered = [r for r, n in sorted(counts.items(), key=key) if n >= 2 and NUMBERED.match(r)]
    named = [r for r, n in counts.most_common() if n >= 2 and not NUMBERED.match(r)][:4]
    return numbered[:MAX_ROADS - len(named)] + named


async def _flow_descriptions(client: httpx.AsyncClient, area: dict, classes: str) -> list[str]:
    r = await client.get(f"{BASE}/flow", params={"in": geometry_param(area), "locationReferencing": "shape",
                                                 "functionalClasses": classes, "apiKey": env("HERE_API_KEY")})
    r.raise_for_status()
    return [(x.get("location") or {}).get("description") or "" for x in r.json().get("results") or []]


async def suggest_roads(area: dict) -> list[str]:
    """Raises httpx.HTTPError on provider failure; callers decide how to surface it."""
    if not env("HERE_API_KEY"):
        raise RuntimeError("HERE_API_KEY is not configured")
    async with httpx.AsyncClient(timeout=30) as client:
        roads = rank_roads(await _flow_descriptions(client, area, "1,2"))
        if len(roads) < 3:  # smaller towns: include the next road class
            roads = rank_roads(await _flow_descriptions(client, area, "1,2,3"))
    return roads
