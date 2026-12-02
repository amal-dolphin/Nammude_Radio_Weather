import re
import xml.etree.ElementTree as ET
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime

import httpx

try:
    from backend.providers import describe_http_error
except ModuleNotFoundError:
    from providers import describe_http_error

PROVIDER = "Google News"
FEED = "https://news.google.com/rss/search"
MAX_NEWS = 6
MAX_EVENTS = 4
SKIP_SOURCES = {"realtor.com", "zillow", "redfin", "trulia", "homes.com", "apartments.com", "loopnet", "maxpreps", "legacy.com", "flightradar24", "flightaware"}
SKIP_WORDS = ("obituary", "zone forecast", "game recap", "game discussion", "game thread", "how to watch", "how to stream", "odds", "prediction")
SKIP_SOURCE_WORDS = ("athletics", "sports illustrated", "yahoo sports", "espn", "blog", "cbs sports", "fox sports", "on3", "247sports")
ADDRESS_RE = re.compile(r"^\d+\s+\S.*\b\d{5}\b")
EVENT_TERMS = "(airport OR TSA OR festival OR parade OR concert OR \"road closure\" OR \"this weekend\" OR fair OR marathon)"


def _places(dma_name: str) -> tuple[str, str]:
    city, _, state = dma_name.partition(",")
    city = re.sub(r"\s*\([^)]*\)", "", city)
    names = [c.strip() for c in re.split(r"[–—/-]", city) if c.strip()]
    return " OR ".join(f'"{n}"' for n in names[:3]) or f'"{city.strip()}"', state.strip()


def market_query(dma_name: str) -> str:
    places, state = _places(dma_name)
    return f"({places}) {state} when:1d".strip()


def events_query(dma_name: str) -> str:
    places, state = _places(dma_name)
    return f"({places}) {state} {EVENT_TERMS} when:3d".replace("  ", " ")


def _approved(source: str, approved: list[str]) -> bool:
    s = source.lower()
    return not approved or any(a.lower().strip() in s for a in approved if a.strip())


def _parse(xml_text: str, now: datetime, max_age: timedelta, limit: int, approved: list[str], seen: dict) -> list[dict]:
    items = []
    for it in ET.fromstring(xml_text).iter("item"):
        title = (it.findtext("title") or "").strip()
        source = (it.findtext("source") or "").strip()
        if source and title.endswith(f" - {source}"):
            title = title[: -len(source) - 3].strip()
        source = source.split(" - ")[0].split(" | ")[0].strip()
        try:
            published = parsedate_to_datetime(it.findtext("pubDate") or "")
        except (TypeError, ValueError):
            continue
        key = re.sub(r"\W+", " ", title.lower()).strip()
        words = {w for w in key.split() if len(w) > 3}
        if not title or key in seen["keys"] or any(len(words & s) >= max(3, 0.6 * min(len(words), len(s))) for s in seen["words"]):
            continue
        if now - published > max_age or source.lower() in SKIP_SOURCES or source.lower().startswith("legacy") \
                or any(w in source.lower() for w in SKIP_SOURCE_WORDS):
            continue
        if ADDRESS_RE.match(title) or any(w in key for w in SKIP_WORDS) or not _approved(source, approved):
            continue
        seen["keys"].add(key)
        seen["words"].append(words)
        items.append({"headline": title, "source": source, "published": published.astimezone(timezone.utc).isoformat(),
                      "link": (it.findtext("link") or "").strip()})
        if len(items) >= limit:
            break
    return items


_FEED_CACHE: dict[str, tuple[float, str]] = {}
FEED_TTL = 600


async def _feed(client: httpx.AsyncClient, q: str) -> str:
    import asyncio, time
    hit = _FEED_CACHE.get(q)
    if hit and time.monotonic() - hit[0] < FEED_TTL:
        return hit[1]
    for attempt in range(3):
        r = await client.get(FEED, params={"q": q, "hl": "en-US", "gl": "US", "ceid": "US:en"})
        if r.status_code != 429 or attempt == 2:
            break
        await asyncio.sleep(1.5 * (attempt + 1))
    r.raise_for_status()
    _FEED_CACHE[q] = (time.monotonic(), r.text)
    return r.text


async def fetch_news(dma_name: str, approved: list[str] | None = None) -> dict:
    now = datetime.now(timezone.utc)
    approved = approved or []
    result = {"ok": False, "error": None, "items": [], "events": [], "retrieved_at": now.isoformat(),
              "query": market_query(dma_name), "approved_sources": approved}
    seen = {"keys": set(), "words": []}
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            news_xml = await _feed(client, result["query"])
            result["items"] = _parse(news_xml, now, timedelta(hours=24), MAX_NEWS, approved, seen)
            result["ok"] = True
            try:
                events_xml = await _feed(client, events_query(dma_name))
                result["events"] = _parse(events_xml, now, timedelta(days=3), MAX_EVENTS, approved, seen)
            except Exception as exc:
                result["error"] = f"events search failed: {describe_http_error(PROVIDER, exc)}"
    except ET.ParseError:
        result["error"] = f"{PROVIDER}: feed could not be read"
    except Exception as exc:
        result["error"] = describe_http_error(PROVIDER, exc)
    return result
