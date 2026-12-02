from datetime import datetime
from zoneinfo import ZoneInfo

try:
    from backend.providers.google_news import PROVIDER as NEWS_PROVIDER, fetch_news
    from backend.providers.here_traffic import PROVIDER as TRAFFIC_PROVIDER, fetch_traffic
    from backend.providers.here_weather import PROVIDER as WEATHER_PROVIDER, fetch_weather
except ModuleNotFoundError:
    from providers.google_news import PROVIDER as NEWS_PROVIDER, fetch_news
    from providers.here_traffic import PROVIDER as TRAFFIC_PROVIDER, fetch_traffic
    from providers.here_weather import PROVIDER as WEATHER_PROVIDER, fetch_weather

TYPE_LABELS = {
    "accident": "Crash", "construction": "Construction", "disabledVehicle": "Disabled vehicle",
    "roadHazard": "Road hazard", "roadClosure": "Road closure", "laneRestriction": "Lane restriction",
    "congestion": "Congestion", "plannedEvent": "Planned event", "massEvent": "Event traffic", "weather": "Weather-related",
}


def _round(v):
    return None if v is None else round(v)


def _incident_fact(i: int, inc: dict, tz: str | None = None) -> dict:
    parts = [f"{TYPE_LABELS.get(inc['type'], inc['type'])}:"]
    if inc["location"]:
        parts.append(f"{inc['location']} —")
    parts.append(inc["description"] or "(provider gave no location description)")
    parts.append(f"(severity: {inc['severity']}{', ROAD CLOSED' if inc['road_closed'] else ''}"
                 f"{', started ' + _date(inc['start_time'], tz) if inc.get('start_time') else ''})")
    return {"id": f"T{i}", "kind": "traffic_incident", "provider": TRAFFIC_PROVIDER, "area": ", ".join(inc["areas"]),
            "text": " ".join(parts), "source_time": inc["provider_updated"], "retrieved_at": inc["retrieved_at"], "data": inc}


def _flow_fact(i: int, f: dict) -> dict:
    level = "closed" if f["closed"] else ("heavy congestion" if f["jam_factor"] >= 8 else "slow traffic")
    speed = f" (current speed about {f['speed']} {f['speed_unit']}, normal about {f['free_flow']} {f['speed_unit']})" \
        if f["speed"] is not None and f["free_flow"] is not None and not f["closed"] else ""
    return {"id": f"F{i}", "kind": "traffic_flow", "provider": TRAFFIC_PROVIDER, "area": f["area"],
            "text": f"{level.capitalize()} on {f['location']}{speed}", "source_time": f["provider_updated"],
            "retrieved_at": f["retrieved_at"], "data": f}


def _hour(value: str | None) -> str:
    try:
        return datetime.fromisoformat(value).strftime("%-I %p, %a %b %-d")
    except (TypeError, ValueError):
        return value or "later"


def _date(value: str | None, tz: str | None = None) -> str:
    try:
        d = datetime.fromisoformat(value.replace("Z", "+00:00"))
        if tz and d.tzinfo:
            d = d.astimezone(ZoneInfo(tz))
        return d.strftime("%a %b %-d, %-I:%M %p %Z").replace(" , ", ", ").strip()
    except (TypeError, ValueError):
        return value or "date not given"


def _outlook_text(o: dict, units: dict) -> str:
    day = datetime.fromisoformat(o["date"]).strftime("%A %b %-d") if o.get("date") else ""
    label = f"{'Tonight' if o['period'] == 'tonight' else 'Tomorrow'} ({day}) forecast for {o['place']}"
    bits = [label]
    if o.get("condition"):
        bits.append(o["condition"])
    if o.get("high") is not None:
        bits.append(f"high {_round(o['high'])}{units['temperature']}")
    if o.get("low") is not None:
        bits.append(f"low {_round(o['low'])}{units['temperature']}")
    if o.get("precip_chance") is not None:
        bits.append(f"{_round(o['precip_chance'])}% chance of precipitation")
    return ", ".join(bits)


def _wx_text(w: dict, units: dict, label: str) -> str:
    bits = [label]
    if w.get("condition"):
        bits.append(w["condition"])
    if w.get("temperature") is not None:
        bits.append(f"{_round(w['temperature'])}{units['temperature']}")
    if w.get("wind_speed") is not None:
        bits.append(f"wind {w.get('wind_desc') or ''} {_round(w['wind_speed'])} {units['wind']}".replace("  ", " "))
    if w.get("precip_chance") is not None:
        bits.append(f"{_round(w['precip_chance'])}% chance of precipitation")
    return ", ".join(bits)


async def gather_facts(areas: list[dict], units: str, dma: dict | None = None) -> dict:
    """Fetch providers and build the compact fact list sent to the model."""
    dma = dma or {}
    dma_name, tz = dma.get("name", ""), dma.get("timezone")
    traffic = await fetch_traffic(areas, units)
    weather = await fetch_weather(areas, units)
    news = await fetch_news(dma_name, dma.get("news_sources") or []) if dma_name else None
    facts: list[dict] = []
    facts += [_incident_fact(n + 1, inc, tz) for n, inc in enumerate(traffic["incidents"])]
    facts += [_flow_fact(n + 1, f) for n, f in enumerate(traffic["flow"])]
    for n, a in enumerate(weather["alerts"], 1):
        where = f" for {a['place']}" if a.get("place") else ""
        msg = f": {a['message']}" if a.get("message") else ""
        facts.append({"id": f"A{n}", "kind": "weather_alert", "provider": f"{WEATHER_PROVIDER} ({a['source']})",
                      "area": ", ".join(a["areas"]), "text": f"{a['name']}{where} (NWS{' ' + a['category'] if a.get('category') else ''}), valid until {_date(a.get('valid_until'), tz) if a.get('valid_until') else 'not stated'}{msg}",
                      "source_time": a.get("valid_from"), "retrieved_at": a["retrieved_at"], "data": a})
    for n, o in enumerate(weather["observations"], 1):
        facts.append({"id": f"W{n}", "kind": "weather_observation", "provider": WEATHER_PROVIDER, "area": o["area"],
                      "text": _wx_text(o, weather["units"], "Current conditions"), "source_time": o["source_time"],
                      "retrieved_at": o["retrieved_at"], "data": o})
    for n, f in enumerate(weather["forecasts"], 1):
        facts.append({"id": f"H{n}", "kind": "weather_forecast", "provider": WEATHER_PROVIDER, "area": f["area"],
                      "text": _wx_text(f, weather["units"], f"Hourly forecast for {f['area']} at {_hour(f['time'])}"), "source_time": f["source_time"],
                      "retrieved_at": f["retrieved_at"], "data": f})
    for n, o in enumerate(weather.get("outlooks", []), 1):
        facts.append({"id": f"D{n}", "kind": "weather_outlook", "provider": WEATHER_PROVIDER, "area": o["area"] if o["place"].lower() in o["area"].lower() else f"{o['place']} ({o['area']})",
                      "text": _outlook_text(o, weather["units"]), "source_time": o["source_time"],
                      "retrieved_at": o["retrieved_at"], "data": o})
    news_items = [("local_news", i) for i in (news or {}).get("items", [])] + [("local_event", i) for i in (news or {}).get("events", [])]
    for n, (kind, item) in enumerate(news_items, 1):
        outlet = item["source"] or "unknown outlet"
        facts.append({"id": f"N{n}", "kind": kind, "provider": f"{NEWS_PROVIDER} ({outlet})", "area": dma_name.split(",")[0],
                      "text": f"Headline: {item['headline']} (reported by {outlet}, published {_date(item['published'], tz)})",
                      "source_time": item["published"], "retrieved_at": news["retrieved_at"], "data": item})

    notes = []
    if news and not news["ok"]:
        notes.append(f"Local news unavailable: {news['error']}")
    elif news and not news_items:
        notes.append("No local news or event headlines from approved, current sources were found; the news section was left out.")
    if not traffic["ok"]:
        notes.append(f"Traffic data unavailable: {traffic['error']}")
    elif traffic["error"]:
        notes.append(f"Traffic data incomplete: {traffic['error']}")
    if traffic.get("stale"):
        notes.append(f"Traffic feed may be stale (provider last updated {traffic['source_updated']}).")
    if traffic["ok"] and not traffic["incidents"]:
        notes.append("Traffic provider returned no incidents for the selected areas. This does NOT confirm roads are clear.")
    if traffic.get("incidents_dropped"):
        notes.append(f"{traffic['incidents_dropped']} lower-priority incidents from the traffic feed were not considered (only the top incidents are passed on).")
    if not weather["ok"]:
        notes.append(f"Weather data unavailable: {weather['error']}")
    elif weather["error"]:
        notes.append(f"Weather data incomplete: {weather['error']}")
    if weather.get("stale"):
        notes.append("Weather observation may be stale (older than 90 minutes).")
    for e in weather.get("alert_errors", []):
        notes.append(f"Alert product setup issue: {e}")

    provider_status = {
        "traffic": {"provider": TRAFFIC_PROVIDER, "ok": traffic["ok"], "error": traffic["error"], "stale": traffic["stale"],
                    "source_updated": traffic["source_updated"], "retrieved_at": traffic["retrieved_at"],
                    "areas": traffic["area_status"], "incident_count": len(traffic["incidents"]), "flow_count": len(traffic["flow"])},
        "weather": {"provider": WEATHER_PROVIDER, "ok": weather["ok"], "error": weather["error"], "stale": weather["stale"],
                    "retrieved_at": weather["retrieved_at"], "areas": weather["area_status"],
                    "alert_errors": weather["alert_errors"], "alert_count": len(weather["alerts"]), "units": weather["units"]},
    }
    if news:
        provider_status["news"] = {"provider": NEWS_PROVIDER, "ok": news["ok"], "error": news["error"], "stale": False,
                                   "retrieved_at": news["retrieved_at"], "query": news["query"], "item_count": len(news_items),
                                   "approved_sources": news["approved_sources"]}
    return {"facts": rank_facts(facts), "notes": notes, "provider_status": provider_status}


SAFETY_WORDS = ("evacuat", "shelter", "boil water", "hazmat", "wildfire", "flood", "tornado", "amber alert",
                "power outage", "shut down", "closed", "warning", "gas leak", "water main")
KIND_ORDER = {"weather_alert": 0, "traffic_incident": 1, "traffic_flow": 2, "weather_observation": 3,
              "weather_outlook": 4, "weather_forecast": 5, "local_event": 6, "local_news": 7}


ALERT_WORDS = ("warning", "watch", "advisory", "tornado", "flood", "storm", "hurricane", "freeze", "heat", "winter", "fire", "wind")
URGENT_INCIDENTS = {"accident", "roadHazard", "disabledVehicle", "weather", "massEvent"}


def _age_hours(value: str | None) -> float:
    try:
        start = datetime.fromisoformat((value or "").replace("Z", "+00:00"))
        return (datetime.now(start.tzinfo) - start).total_seconds() / 3600
    except ValueError:
        return 9999


def _priority(f: dict) -> int:
    d = f.get("data") or {}
    kind = f["kind"]
    big = d.get("severity") in ("critical", "major")
    if kind == "weather_alert":
        name = f"{d.get('name', '')} {d.get('category', '')}".lower()
        return 1 if d.get("category") in ("warning", "watch") or any(w in name for w in ALERT_WORDS[:2]) else 2
    if kind == "traffic_incident":
        if d.get("type") in URGENT_INCIDENTS:
            return 1 if big or d.get("road_closed") else 2
        ongoing = "construction" in (d.get("description") or "").lower() or _age_hours(d.get("start_time")) > 72
        if d.get("type") == "roadClosure":
            return 2 if ongoing else 1
        return 2 if big else 3
    if kind == "traffic_flow":
        return 2 if d.get("closed") or (d.get("jam_factor") or 0) >= 8 else 3
    if kind.startswith("weather"):
        return 3
    head = (d.get("headline") or "").lower()
    return 1 if any(w in head for w in SAFETY_WORDS) else 4


def rank_facts(facts: list[dict]) -> list[dict]:
    """Tag each fact with a priority tier (1 = most urgent) and order the pool by tier."""
    for f in facts:
        f["priority"] = _priority(f)
    ranked = sorted(enumerate(facts), key=lambda p: (p[1]["priority"], KIND_ORDER.get(p[1]["kind"], 9), p[0]))
    for n, (_, f) in enumerate(ranked, 1):
        f["rank"] = n
    return [f for _, f in ranked]
