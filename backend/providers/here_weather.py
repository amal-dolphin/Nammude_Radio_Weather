import asyncio
from datetime import timedelta

import httpx

try:
    from backend.core import env, iso, now_utc, parse_iso
    from backend.providers import area_center, describe_http_error
except ModuleNotFoundError:
    from core import env, iso, now_utc, parse_iso
    from providers import area_center, describe_http_error

BASE = "https://weather.hereapi.com/v3/report"
PROVIDER = "HERE Destination Weather v3"
OBS_STALE_AFTER = timedelta(minutes=90)
FORECAST_HOURS = 3


async def _product(client: httpx.AsyncClient, product: str, lat: float, lng: float, units: str) -> dict:
    params = {"products": product, "location": f"{lat},{lng}", "units": units, "lang": "en-US", "apiKey": env("HERE_API_KEY")}
    if product == "observation":
        params["oneObservation"] = "true"
    r = await client.get(BASE, params=params)
    r.raise_for_status()
    return r.json()


def _place(data: dict) -> dict:
    places = data.get("places") or []
    return places[0] if places else {}


def _num(v):
    try:
        return float(v)
    except (TypeError, ValueError):
        return None


def _observation(place: dict, area: str, retrieved: str) -> dict | None:
    obs = (place.get("observations") or [None])[0]
    if not obs:
        return None
    return {
        "area": area, "time": obs.get("time"), "condition": obs.get("description") or obs.get("skyDesc"),
        "temperature": _num(obs.get("temperature")), "wind_speed": _num(obs.get("windSpeed")),
        "wind_desc": obs.get("windDescShort") or obs.get("windDesc"),
        "precip_chance": _num(obs.get("precipitationProbability")),
        "source_time": obs.get("time"), "retrieved_at": retrieved,
    }


def _forecasts(place: dict, area: str, retrieved: str) -> list[dict]:
    groups = place.get("hourlyForecasts") or []
    items = (groups[0].get("forecasts") if groups else None) or []
    now = now_utc() - timedelta(minutes=5)
    out = []
    for f in items:
        t = parse_iso(f.get("time"))
        if not t or t < now:
            continue
        out.append({
            "area": area, "time": f.get("time"), "condition": f.get("description") or f.get("skyDesc"),
            "temperature": _num(f.get("temperature")), "wind_speed": _num(f.get("windSpeed")),
            "wind_desc": f.get("windDescShort") or f.get("windDesc"),
            "precip_chance": _num(f.get("precipitationProbability")),
            "source_time": f.get("time"), "retrieved_at": retrieved,
        })
        if len(out) >= FORECAST_HOURS:
            break
    return out


def _alerts(place: dict, area: str, retrieved: str) -> list[dict]:
    out = []
    for a in place.get("alerts") or []:
        if not (a.get("description") or a.get("type")):
            continue
        segs = a.get("timeSegments") or [{}]
        out.append({
            "name": a.get("description") or a.get("type") or "Weather alert", "severity": a.get("severity") or a.get("type"),
            "areas": [area], "valid_from": segs[0].get("startTime") or a.get("validFromTime"),
            "valid_until": segs[-1].get("endTime") or a.get("validUntilTime"),
            "source": "HERE alerts", "retrieved_at": retrieved,
        })
    nws = place.get("nwsAlerts") or {}
    for kind in ("warnings", "watches", "advisories"):
        for a in nws.get(kind) or []:
            out.append({
                "name": a.get("description") or kind[:-1].title(),
                "place": a.get("name"),
                "category": next((c for c in ("warning", "watch", "advisory", "statement") if c in (a.get("description") or "").lower()), ""),
                "message": _clip(" ".join((a.get("message") or "").split()), 280),
                "severity": a.get("severity") or kind[:-1],
                "areas": [area] + [c.get("name") for c in (a.get("county") or a.get("counties") or []) if isinstance(c, dict) and c.get("name")],
                "valid_from": a.get("validFromTimeLocal") or a.get("validFromTime"),
                "valid_until": a.get("validUntilTimeLocal") or a.get("validUntilTime"),
                "source": "NWS via HERE", "retrieved_at": retrieved,
            })
    return out


def _outlook(seg_place: dict, day_place: dict, area: str, retrieved: str) -> list[dict]:
    """Tonight's low (evening/night segments of the first day) and tomorrow's high/precip."""
    out = []
    city = ((day_place.get("place") or seg_place.get("place") or {}).get("address") or {}).get("city") or area
    segs = (((seg_place.get("extendedDailyForecasts") or [{}])[0]).get("forecasts")) or []
    days = (((day_place.get("dailyForecasts") or [{}])[0]).get("forecasts")) or []
    first_day = (segs[0].get("time") or "")[:10] if segs else ""
    night = [s for s in segs if (s.get("time") or "")[:10] == first_day and s.get("daySegment") in ("evening", "night")
             and _num(s.get("temperature")) is not None]
    if night:
        last = night[-1]
        out.append({"area": area, "place": city, "period": "tonight", "date": first_day,
                    "low": min(_num(s["temperature"]) for s in night), "high": None,
                    "precip_chance": max((p for p in (_num(s.get("precipitationProbability")) for s in night) if p is not None), default=None),
                    "condition": last.get("description") or last.get("skyDesc"), "source_time": last.get("time"),
                    "retrieved_at": retrieved})
    tomorrow = next((d for d in days if (d.get("time") or "")[:10] > first_day), None) if first_day else (days[1] if len(days) > 1 else None)
    if tomorrow:
        out.append({"area": area, "place": city, "period": "tomorrow", "date": (tomorrow.get("time") or "")[:10],
                    "low": _num(tomorrow.get("lowTemperature")), "high": _num(tomorrow.get("highTemperature")),
                    "precip_chance": _num(tomorrow.get("precipitationProbability")),
                    "condition": tomorrow.get("description") or tomorrow.get("skyDesc"), "source_time": tomorrow.get("time"),
                    "retrieved_at": retrieved})
    return out


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[:limit]
    end = cut.rfind(". ")
    return cut[:end + 1] if end > limit // 2 else cut.rsplit(" ", 1)[0] + "…"


def _alert_active(a: dict) -> bool:
    until = parse_iso(a.get("valid_until"))
    return until is None or until > now_utc()


async def fetch_weather(areas: list[dict], units: str) -> dict:
    """Return {ok, error, observations, forecasts, alerts, alert_status, stale, retrieved_at, units}."""
    retrieved = iso()
    unit_labels = {"temperature": "°F", "wind": "mph"} if units == "imperial" else {"temperature": "°C", "wind": "km/h"}
    base = {"observations": [], "forecasts": [], "outlooks": [], "alerts": [], "area_status": [], "retrieved_at": retrieved,
            "units": unit_labels, "stale": False, "alert_errors": []}
    if not env("HERE_API_KEY"):
        return {**base, "ok": False, "error": f"{PROVIDER}: HERE_API_KEY is not configured."}
    alerts: dict[tuple, dict] = {}
    errors, alert_errors = [], set()
    async with httpx.AsyncClient(timeout=15) as client:
        for area in areas:
            lat, lng = area_center(area)
            status = {"area": area["name"], "observation_ok": False, "forecast_ok": False, "errors": []}
            obs_r, fc_r, al_r, nws_r, seg_r, day_r = await asyncio.gather(
                *[_product(client, p, lat, lng, units) for p in ("observation", "forecastHourly", "alerts", "nwsAlerts",
                                                                 "forecast7days", "forecast7daysSimple")],
                return_exceptions=True)
            if isinstance(seg_r, Exception) or isinstance(day_r, Exception):
                bad = seg_r if isinstance(seg_r, Exception) else day_r
                status["errors"].append(describe_http_error(f"{PROVIDER} daily forecast", bad))
            else:
                base["outlooks"].extend(_outlook(_place(seg_r), _place(day_r), area["name"], retrieved))
            if isinstance(obs_r, Exception):
                status["errors"].append(describe_http_error(f"{PROVIDER} observation", obs_r))
            elif (o := _observation(_place(obs_r), area["name"], retrieved)):
                status["observation_ok"] = True
                base["observations"].append(o)
            if isinstance(fc_r, Exception):
                status["errors"].append(describe_http_error(f"{PROVIDER} forecastHourly", fc_r))
            else:
                status["forecast_ok"] = True
                base["forecasts"].extend(_forecasts(_place(fc_r), area["name"], retrieved))
            for label, res in (("alerts", al_r), ("nwsAlerts", nws_r)):
                if isinstance(res, Exception):
                    alert_errors.add(describe_http_error(f"{PROVIDER} {label} (optional product)", res))
                    continue
                for a in _alerts(_place(res), area["name"], retrieved):
                    if not _alert_active(a):
                        continue
                    key = (a["name"], a.get("place"), a.get("valid_until"))
                    if key in alerts:
                        alerts[key]["areas"] = sorted(set(alerts[key]["areas"]) | set(a["areas"]))
                    else:
                        alerts[key] = a
            errors.extend(status["errors"])
            base["area_status"].append(status)

    newest_obs = max((parse_iso(o["time"]) for o in base["observations"] if parse_iso(o["time"])), default=None)
    base["stale"] = bool(newest_obs and now_utc() - newest_obs > OBS_STALE_AFTER)
    base["alerts"] = list(alerts.values())
    base["alert_errors"] = sorted(alert_errors)
    ok = bool(base["observations"] or base["forecasts"])
    return {**base, "ok": ok, "error": "; ".join(errors) if errors else None}
