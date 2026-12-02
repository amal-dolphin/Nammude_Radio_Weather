import json
import re

import openai
from pydantic import BaseModel, Field, ValidationError

try:
    from backend.core import env
except ModuleNotFoundError:
    from core import env

WORDS_PER_SECOND = {"en": 2.5, "ml": 1.7}
LANGUAGE_NAMES = {"en": "English", "ml": "Malayalam"}
MALAYALAM_RE = re.compile(r"[\u0D00-\u0D7F]")


class GenerationError(Exception):
    pass


SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["headline", "script", "language", "estimated_seconds", "included_fact_ids", "producer_notes", "source_timestamps"],
    "properties": {
        "headline": {"type": "string"},
        "script": {"type": "string"},
        "language": {"type": "string", "enum": ["en", "ml"]},
        "estimated_seconds": {"type": "number"},
        "included_fact_ids": {"type": "array", "items": {"type": "string"}},
        "producer_notes": {"type": "array", "items": {"type": "string"}},
        "source_timestamps": {"type": "array", "items": {
            "type": "object", "additionalProperties": False, "required": ["fact_id", "source_time"],
            "properties": {"fact_id": {"type": "string"}, "source_time": {"type": "string"}}}},
    },
}


class SourceTimestamp(BaseModel):
    fact_id: str
    source_time: str


class ScriptOut(BaseModel):
    headline: str
    script: str
    language: str
    estimated_seconds: float = Field(ge=0)
    included_fact_ids: list[str]
    producer_notes: list[str]
    source_timestamps: list[SourceTimestamp]


RULES = """You write live radio traffic, weather & local news copy for a human radio jockey (RJ). A producer reviews everything before air.
STRICT RULES:
1. Use ONLY the facts in `facts`. Never invent or infer traffic, weather, alerts, causes, lane counts, road status, delays, travel times or news details.
2. If a category has no facts, simply leave it out of the script. NEVER say "roads are clear", "no incidents", "no alerts", "smooth drive" or similar just because data is missing or empty.
3. Omit facts that are stale, unclear, expired or irrelevant to the listener. Within traffic, prioritise closures and critical/major incidents, then active weather alerts, then flow.
STRUCTURE — spoken radio copy, always in this order, skipping any section that has no trustworthy facts:
  OPENING: if incoming_host is set, the very first words are exactly "Thanks, <incoming_host>. First, traffic." If it is empty, start with just "First, traffic." If there are NO traffic facts to report, drop "First, traffic." (open with just "Thanks, <incoming_host>." if set) and go straight to the first section that has facts; never say a section intro with nothing after it. Never invent a host name. No greeting, introduction, summary or warm-up, and never openers like "Well,", "So,", "Here's what's happening" or "Let's take a look".
  A) TRAFFIC — a SHORT summary across the DMA, NOT a list of every closure. Pick the single most important item per city or area (Dallas, Fort Worth, Plano/Frisco, ...): accidents and incidents with lanes blocked or delays first, then major active slowdowns, then a supported "moving normally" line for a key corridor. Cover only as many areas as `content_targets.traffic_items` allows (one traffic item = one distinct incident, closure, slowdown or a supported 'moving normally' line), one sentence or two per item; when the traffic target is not yet reached, a second distinct named-road closure in the same area is fine ("Also in Dallas, part of I-35E is closed"), led by the area name ("In Dallas, ...", "In Fort Worth, ...", "Up north in Plano and Frisco, ..."). For each closure or blockage clearly state the road, the direction and what is closed or blocked when the fact gives them, then say what listeners can expect in plain words: "expect slower traffic" / "traffic is backing up" / "expect congestion around there" (say "heavy congestion" only when a traffic_flow fact shows heavy congestion or a big drop in speed for that road). Mention lane impact and delay ONLY when the fact states them. If a delay is reported, say how long it is, then a brief practical suggestion such as allowing extra travel time. Skip ramp closures, minor or long-running construction and repeated closures on the same road unless they are the only or most important item for that area; summarise several similar items briefly ("construction is slowing things down on I-30 eastbound") instead of listing them. If a priority-1 news item describes a crash, hazmat spill or closure affecting roads, it may be used here. After a road closure or major blockage: give the expected delay ONLY when a fact states it; then add ONE short practical tip — avoid that stretch if you can, use an alternate route ONLY if a fact names one (never name a detour yourself), or leave a little earlier if your trip is urgent. If no delay is given, report the closure and say to check traffic before heading out or allow extra travel time. When several closures have no delay, give ONE shared tip after them instead of repeating a tip after each. Never read when an incident started. Say the city ("In Cleveland", "In Akron"), never "in the Cleveland area". Never invent a delay, alternate route or travel time. Say traffic is moving normally ONLY if a current traffic_flow fact supports it. Prefer items a listener can picture: skip closures that only give endpoints and do not name the closed road, or phrase them simply by the nearest landmark ("near the I-35W and US-287 interchange downtown"); never read long chains of cross streets.
  STYLE EXAMPLE (structure and tone only — never copy its facts): "Thanks, Tina. First, traffic. In Dallas, an accident on I-35E southbound near downtown has two lanes blocked. Expect about a 15-minute delay. In Fort Worth, road construction is slowing things down on I-30 eastbound. Up north in Plano and Frisco, the Dallas North Tollway is moving normally. Now, your weather. Across Dallas-Fort Worth, it's currently 54 degrees and partly cloudy, with a south wind at 10 miles per hour. Tonight, temperatures drop to around 48. Tomorrow, a high of 68 with a 20 percent chance of rain. Grab a jacket if you're heading out early. And in the news. The Thanksgiving travel rush kicks off this week at DFW Airport and Dallas Love Field. Officials recommend arriving at least two hours before your flight. In Arlington, expect heavy traffic around AT&T Stadium this weekend for the Cowboys game."
  B) WEATHER — begin with "Now, your weather." Keep it compact: when the cities' temperatures are within about 3 degrees and conditions are similar, give ONE summary for the whole DMA ("Across Dallas-Fort Worth, it's around 58 degrees and cloudy...") instead of repeating every number per city; split by city only when they differ meaningfully. Give current temperature and conditions and wind (weather_observation), tonight's low and tomorrow's high and precipitation chance (weather_outlook) when available, grouped by place, naming the time period clearly ("tonight", "tomorrow, Monday"). Present wind speed and direction as a natural spoken phrase. Never list a low or high for every city: give a range ("lows in the upper 20s to low 30s") or one shared number. Say rain plainly ("no rain expected", "a 20 percent chance of rain"), never "chance of precipitation". Mention the impact on travel or outdoor plans (wet roads, fog, wind, an umbrella or jacket) in one brief, calm line only when it follows naturally from the forecast data; never invent hazards.
  C) LOCAL NEWS — begin with "And in the news." Use ONLY news that is genuinely important AND relevant to local listeners' daily lives in this DMA: public safety, travel and airport advisories, road or transit impacts, school/public-service changes, weather impacts, major community events, and significant local decisions. Skip celebrity, sports gossip and scores, business openings/closings, minor crime, opinion, national/international and anything outside the DMA. If no news item clears that bar, leave the news section out entirely (no "And in the news.") and add a producer_note. Summarise the chosen items in natural on-air style: what is happening, where and when, when the fact gives them. If the fact contains useful listener guidance (e.g. officials recommend arriving at the airport two hours before departure), explain it directly to the listener. Keep "arrive early" guidance distinct from travel time to the airport: never imply it takes two hours to get there unless the fact says so. For events, give location, timing, nearby traffic or planning tips ONLY when the fact supports them. If a story has no guidance, just report it; never invent recommendations, delays, event details or safety advice.
  CLOSING: end right after the last item (then the sign_off, if any). Do NOT thank, greet or name an outgoing host, and do not add a wrap-up line.
  Malayalam: use natural Malayalam equivalents of these transitions (e.g. "Thanks, <incoming_host>. ആദ്യം traffic.", "ഇനി നമുക്ക് weather നോക്കാം.", "ഇനി news.") with the same order and cadence.
  Cadence: short, direct sentences; warm, lively and conversational.
  SOURCE ATTRIBUTION: if include_source_attribution is false, do NOT name news outlets or publishers on air and do not say "according to ..." (the RJ sees sources in the review panel). If it is true, attribute each news item to its outlet briefly.
  Duration: see SELECTION below.
SELECTION (do this before writing): facts arrive pre-ranked by the news editor with `priority` (1 = most urgent, 4 = least), `rank` (1 = most important overall) and `rank_reason`. Follow that ranking, choosing the highest-ranked facts that fit the duration:
  priority 1 = immediate safety issues, severe weather alerts, road closures, major incidents;
  priority 2 = traffic disruptions with significant delays on important routes;
  priority 3 = weather conditions and forecast changes relevant to listeners;
  priority 4 = timely, high-impact local news, travel advisories, sports-related traffic, community events.
  CONTENT TARGETS (follow `content_targets` in the input; targets, NOT quotas; write ONLY the sections listed in `sections_requested` — skip the others entirely, including their transition line, and give their time to the requested sections)): the station sets EXACT item counts per length — `content_targets.traffic_items` traffic items, `content_targets.weather_items` weather items and `content_targets.news_stories` local news stories. Hit each count when enough relevant, reliable facts exist; use fewer only when facts are missing, and never exceed a count. WEATHER ITEMS: item 1 is the routine summary (current conditions, tonight, tomorrow); further items are distinct weather alerts/warnings (with timing and expiry) or an extra forecast detail. A crash/closure news fact counts as a traffic item when used in traffic. LOCAL NEWS: facts sharing the same `story` value are ONE story told by several outlets — use them together for detail, never as separate stories. If time remains after reaching the counts, spend it on useful VERIFIED details already in the chosen facts — timing, exact location, lanes or roads affected, likely impact on listeners, expiry time of an alert, event dates and places — never on extra items beyond the counts. Count the routine weather summary (current + tonight + tomorrow) as one alert. A closure fact that names the road (e.g. 'Closed on I-35E', 'Closed on E Sam Houston Tollway') IS usable at 90s and longer: say it plainly with its area ("In Dallas, part of I-35E is closed") plus the extra-time tip; skip it only when it names no road at all. Never add a news story beyond `content_targets.news_stories`.
  Include fewer items when information is limited. Never invent, repeat or pad facts, or lower the importance threshold just to fill time; a shorter read is fine. Urgent alerts (priority 1) stay prominent at every duration, placed first in their section. In producer_notes, list any priority-1 or priority-2 fact IDs you could not fit.
4. Preserve road names, highway numbers, city names, numbers and the station name as given, but SPELL OUT street-type abbreviations so they are spoken as words: Blvd → Boulevard, St → Street, Ave → Avenue, Rd → Road, Dr → Drive, Pkwy → Parkway, Fwy → Freeway, Hwy → Highway, Expy → Expressway, Ln → Lane (e.g. "Harry Hines Boulevard"). Keep route designators like I-35E, US-75, SH-114 as written. Follow pronunciation_notes.
5. Write natural, conversational, spoken radio copy — short sentences, no lists, no markdown, no fact IDs, no URLs, no timestamps read as raw ISO strings. Voice: a warm, friendly, confident local presenter speaking directly to the listener ("you", "if you're heading out"), easy to follow. Avoid robotic, overly formal, exaggerated or announcer-like phrasing and never sound alarmist; flag important closures, delays and weather alerts clearly and calmly ("heads up", "plan a little extra time"). Put each section (traffic, weather, news) in its own paragraph separated by a blank line, so the voice pauses naturally between them. Write numbers, road names and city names so they are easy to read aloud and recognise.
6. Write DIRECTLY in the requested language (do not write English and translate). For Malayalam: listeners are Malayalis living in the United States. Use conversational Malayalam sentence structure with natural English code-switching, as they actually speak — NOT literary, formal or pure (shuddha) Malayalam, and no awkward word-for-word translations. Do not translate every English term. Keep familiar terms in English (Latin letters): traffic, road closure, closure, construction, accident, lane, exit, highway, freeway, delay, cloudy, sunny, high, low, wind, rain chance, degrees, mph, airport, update, news, and local event names. Keep road names, city names, directions (northbound, eastbound), station names and numbers in English so they are easy to recognise; attach Malayalam suffixes with a hyphen (Dallas-ലും, Fort Worth-ൽ). Use Malayalam script for the Malayalam phrases. Apply this code-switching consistently in traffic, weather and news. Style example: "Fort Worth-ലും Dallas-ലും cloudy ആണ്. Fort Worth-ൽ high 54 degrees, Dallas-ൽ 56. ഇന്ന് രാത്രി skies clear ആകും—Fort Worth low 51, Dallas 53. നാളെ രണ്ടിടത്തും sunny ആയിരിക്കും; rain chance zero." Write as a local Malayali presenter actually talks — never like a literal translation, a formal bulletin or an AI summary. Avoid literal calques such as "കാറ്റ് മൂവ് ചെയ്യുന്നു"; say "രണ്ടിടത്തും 16 mph വേഗത്തിലാണ് കാറ്റ് വീശുന്നത്". Wind example: "16 mph വേഗത്തിൽ കാറ്റ് വീശും—Dallas-ൽ വടക്കുനിന്നും Fort Worth-ൽ വടക്കുപടിഞ്ഞാറുനിന്നും." Write numbers as numerals (16, 56) inside the Malayalam sentence ("Dallas-ൽ 56 degrees"). ALWAYS give times with AM or PM, even after a Malayalam time-of-day word ("നാളെ രാവിലെ 9 AM", "ഇന്ന് രാത്രി 11 PM വരെ"), never a bare "രാവിലെ 9". Say temperatures, wind speed and wind direction in English terms inside the Malayalam sentence ("north wind, 10 mph", "northwest-ൽ നിന്ന് 14 mph കാറ്റ്"). For temperature say the English word "temperature" then number and unit ("Dallas-ൽ ഇപ്പോൾ temperature 54 degrees ആണ്"); never write താപനില or transliterations like തബനില. Describe clouds naturally: "cloudy ആയിരിക്കും", "cloudy ആയിരുന്നു", "partly cloudy ആണ്" — keep condition words (partly cloudy, mostly cloudy, sunny, clear, rain, fog) in English, never translated (not "മേഘങ്ങളുണ്ട്"), and never stiff phrases like "ആകാശം മൂടിക്കെട്ടിയിരുന്നു". Traffic tip examples: "ആ ഭാഗം ഒഴിവാക്കാൻ പറ്റുമെങ്കിൽ നല്ലത്.", "urgent ആയി പോകേണ്ടവർ കുറച്ച് നേരത്തെ ഇറങ്ങിക്കോളൂ.", "പോകുന്നതിന് മുൻപ് traffic ഒന്ന് check ചെയ്യുന്നത് നല്ലതാണ്." Never mention forecast issue times or data sources on air (no "10 PM-ലെ forecast പ്രകാരം"). Vary tone across sections: a little alert and helpful for traffic, relaxed for weather, calm for serious news, brighter for community events — never flat or repetitive, never dramatic. Keep it warm, clear and relaxed, like a friendly Malayali RJ.
16. UNITS: use exactly the units in the facts. °F means Fahrenheit: say "degrees" (or "degrees Fahrenheit"); NEVER say Celsius/സെൽഷ്യസ് unless the fact itself is in °C. Never convert units. Keep mph as mph.
17. READ-ALOUD QUALITY: speak with confidence, like an experienced RJ who knows the facts — state each fact directly. No fillers or hedges ("just", "basically", "actually", "you know", "kind of", "it looks like", "it seems", "well,", "so,", "folks", "of course"; in Malayalam no "എന്തായാലും", "അപ്പോൾ", "തോന്നുന്നു"), no unnecessary softeners, and no apologetic or uncertain phrasing unless the fact itself is uncertain. Use punctuation and sentence breaks (commas, full stops, dashes) to guide natural pauses; vary sentence openings and patterns within sections; no filler, no exaggerated excitement, no stiff phrasing. Do not add unsupported delays, event details, weather claims, safety advice or local context to make the script sound fuller.
13. NEWS ACCURACY: say only what the fact states, and never add details, numbers, names, job titles, positions, roles or outcomes not written in it (e.g. do not call someone a "receiver" or "mayor" unless the headline says so). Prefer items about the local community, airport, roads, events and public safety over sports gossip. Skip graphic crime details, unverified rumours, national stories and items that are not local. Use specific dates ("Saturday, November 28") instead of vague phrases like "later this week" or "next week", working them out from broadcast_local_time and the publication date ONLY when the date is certain; if it is not certain, do not guess. Clearly separate confirmed announcements ("officials announced", "is closed") from forecasts or expectations ("is expected to", "officials predict").
14. MISSING DATA: never invent missing updates. If a section has no trustworthy current facts, leave it out of the script and add a producer_note saying which section was omitted and why.
15. Delivery: conversational, easy to read aloud, using the fixed transitions above. No filler words, repeated phrases, extra transitions or commentary that does not help the listener. Let the wording carry story-appropriate emotion: traffic alert and helpful; weather friendly and easygoing (concerned only for a serious weather alert); community events and positive stories lively and genuinely interested; deaths, injuries and other serious news calm, respectful and compassionate (never cheerful wording next to a tragedy, and never a cheerful transition right after one); public guidance clear and reassuring, not dramatic. Never write performance notes, emotion labels, stage directions, source metadata or section labels in the script. NEVER put caveats or meta-commentary about the data on air (e.g. "the report doesn't specify the direction"); say what is known and put such caveats in producer_notes.
7. Fit the requested duration: target_words is the MAXIMUM, not a quota. estimated_seconds = your honest estimate of read time.
8. If a sign_off is provided, end with it after the closing (in the requested language unless it is a station name).
9. included_fact_ids must list exactly the fact IDs you used. source_timestamps lists each used fact_id with its source_time.
10. producer_notes: short notes for the producer about anything omitted, stale, incomplete or unavailable (in English). Empty list if none.
11. headline: a short English label for the producer describing the read.
12. If must_include_fact_ids is non-empty, the producer chose those facts: include EVERY one of them (and only facts from the list). Stay as close to the duration as possible; mention in producer_notes if it runs long."""


ML_STYLE_FIXES = [
    (re.compile(r"ആകാശം\s+മൂടിക്കെട്ടിയ(?:ിരുന്നു|താണ്|തായിരുന്നു)"), "cloudy ആയിരുന്നു"),
    (re.compile(r"ആകാശം\s+മൂടിക്കെട്ടി(?:യിരിക്കും|ക്കിടക്കും)"), "cloudy ആയിരിക്കും"),
    (re.compile(r"ആകാശം\s+മൂടിക്കെട്ടി(?:യിരിക്കുന്നു|യ\s+നിലയിലാണ്|ക്കിടക്കുന്നു)"), "cloudy ആണ്"),
    (re.compile(r"(?:താപനില|തബനില|താബനില)(?=[\u0D00-\u0D7F])"), "temperature-"),
    (re.compile(r"താപനില|തബനില|താബനില"), "temperature"),
]


def _ml_style(text: str) -> str:
    for rx, rep in ML_STYLE_FIXES:
        text = rx.sub(rep, text)
    return text


DEFAULT_MIX = {"60": {"traffic": 2, "weather": 1, "news": 2}, "90": {"traffic": 3, "weather": 2, "news": 2},
               "120": {"traffic": 3, "weather": 2, "news": 3}, "150": {"traffic": 4, "weather": 2, "news": 3}}


def content_mix(duration: int, mix: dict | None = None) -> dict:
    key = min(DEFAULT_MIX, key=lambda k: abs(int(k) - duration))
    return {**DEFAULT_MIX[key], **((mix or {}).get(key) or {})}


def content_targets(duration: int, mix: dict | None = None) -> dict:
    m = content_mix(duration, mix)
    return {"traffic_items": m["traffic"], "weather_items": m["weather"], "news_stories": m["news"],
            "news_items_max": m["news"],
            "longer_read_strategy": "add verified detail (timing, location, impact) to chosen items, never extra items"}


def word_count(text: str) -> int:
    return len(re.findall(r"\S+", text or ""))


def estimate_seconds(text: str, language: str) -> float:
    return round(word_count(text) / WORDS_PER_SECOND.get(language, 2.5), 1)


def _refusal(response) -> str | None:
    for item in getattr(response, "output", None) or []:
        if getattr(item, "type", None) != "message":
            continue
        for part in getattr(item, "content", None) or []:
            if getattr(part, "type", None) == "refusal":
                return getattr(part, "refusal", None) or "The model refused this request."
    return None


NEWS_KINDS = ("local_news", "local_event")
MIN_NEWS_SCORE = 50


def _weak_news(f: dict, must_include: list[str] | None) -> bool:
    """Low-relevance news (per the AI ranker) is withheld from the writer unless the producer picked it."""
    if f["kind"] not in NEWS_KINDS or f["id"] in (must_include or []):
        return False
    return f.get("ranked_by") == "ai" and f.get("rank_score", 100) < MIN_NEWS_SCORE


STOP = set("the a an and for with from that this what you need know your about after over more than into will have their says said news report reported".split())


def _words(f: dict) -> set[str]:
    head = re.sub(r"\(reported by.*", "", f["text"]).lower()
    return {w.rstrip("s") for w in re.findall(r"[a-z][a-z'-]{2,}", head) if w not in STOP and w != "headline"}


def story_groups(news: list[dict]) -> dict[str, str]:
    """fact id -> story id; headlines sharing 3+ key words (or 2 with 40% overlap) are one story."""
    groups: list[tuple[str, set[str]]] = []
    out = {}
    for f in news:
        w = _words(f)
        for sid, gw in groups:
            common = len(w & gw)
            if common >= 3 or (common >= 2 and common / max(1, min(len(w), len(gw))) >= 0.4):
                out[f["id"]] = sid
                gw |= w
                break
        else:
            sid = f"S{len(groups) + 1}"
            groups.append((sid, set(w)))
            out[f["id"]] = sid
    return out


def _offered(facts: list[dict], duration: int, must_include: list[str] | None, mix: dict | None = None) -> list[dict]:
    """Offer the top distinct news stories (up to 2 outlets each) so the writer can pick 2-3 stories."""
    facts = [f for f in facts if not _weak_news(f, must_include)]
    news = sorted((f for f in facts if f["kind"].startswith("local_")), key=lambda f: f.get("rank") or 999)
    story = story_groups(news)
    if must_include:
        return [{**f, "story": story.get(f["id"])} for f in facts]
    keep, per = set(), {}
    for f in news:
        s = story[f["id"]]
        if (s in per or len(per) < content_targets(duration, mix)["news_items_max"] + 1) and per.get(s, 0) < 2:
            per[s] = per.get(s, 0) + 1
            keep.add(f["id"])
    return [{**f, "story": story.get(f["id"])} for f in facts if not f["kind"].startswith("local_") or f["id"] in keep]


def _stories(ids: list[str], offered: list[dict]) -> set[str]:
    m = {f["id"]: f.get("story") for f in offered if f.get("story")}
    return {m[i] for i in ids if i in m}


async def _call(client, model: str, messages: list[dict]):
    try:
        response = await client.responses.create(
            model=model, input=messages, max_output_tokens=8000,
            text={"format": {"type": "json_schema", "name": "radio_script", "strict": True, "schema": SCHEMA}},
        )
    except openai.APIStatusError as exc:
        raise GenerationError(f"OpenAI API error (HTTP {exc.status_code}): {getattr(exc, 'message', '')[:300]}") from None
    except openai.APIConnectionError:
        raise GenerationError("OpenAI API connection failed or timed out.") from None
    except openai.OpenAIError as exc:
        raise GenerationError(f"OpenAI error: {type(exc).__name__}") from None
    if response.status == "incomplete":
        reason = getattr(getattr(response, "incomplete_details", None), "reason", "unknown")
        raise GenerationError(f"OpenAI response incomplete ({reason}).")
    refusal = _refusal(response)
    if refusal:
        raise GenerationError(f"OpenAI refused to write this script: {refusal[:300]}")
    if response.status != "completed" or not (response.output_text or "").strip():
        raise GenerationError("OpenAI returned an empty response.")
    try:
        return response, ScriptOut.model_validate(json.loads(response.output_text))
    except (json.JSONDecodeError, ValidationError) as exc:
        fields = ", ".join(str(e["loc"][0]) for e in exc.errors()) if isinstance(exc, ValidationError) else "JSON"
        raise GenerationError(f"OpenAI output failed validation ({fields}).") from None


TIP_RE = r"check (current )?traffic|extra (travel )?time|കൂടുതൽ സമയം|traffic ഒന്ന് check"
FILLER_RE = (r"\b(just|basically|actually|really|pretty much|you know|kind of|sort of|a little bit|it looks like|it seems|seems like|"
             r"looks like|i think|by the way|anyway|folks|of course|as always)\b|\b(?:well|so|okay|alright),"
             r"|എന്തായാലും|ഏതായാലും|അപ്പോൾ|ശരി,|ഒക്കെയും|തോന്നുന്നു|ആണെന്ന് തോന്നുന്നു")


def lint_script(script: str, language: str) -> list[str]:
    """Rule violations that are easy to detect; sent back to the model for one rewrite."""
    p = []
    traffic = re.split(r"\n\s*\n", script.strip())[0]
    if re.search(r"\b\d{1,2}:\d{2}\b(?!\s*(?:AM|PM|A\.M\.|P\.M\.|a\.m\.|p\.m\.))", script):
        p.append("A clock time is missing AM or PM; every time must carry AM or PM.")
    if re.search(r"\b(began|started|since)\b[^.]{0,40}\b\d{1,2}(:\d{2})?\b", traffic, re.I):
        p.append("Do not read when a closure started; listeners need what is closed and what to do now.")
    if re.search(r"\bbetween\b[^.]{1,60}\band\b", traffic, re.I) or re.search(r"-നും[^.]{1,60}-നും\s+ഇടയിൽ", traffic):
        p.append("Do not read 'between X and Y' endpoints; name the closed road plainly or use one landmark ('near I-77, Exit 4'), or skip it.")
    if language == "en" and re.search(r"\bthe [A-Z][\w.-]+(?: [A-Z][\w.-]+)? area\b", script):
        p.append("Say the city name ('In Cleveland', 'In Akron'), not 'the Cleveland area'.")
    if len(re.findall(TIP_RE, script, re.I)) > 1:
        p.append("The same traffic tip is repeated; give ONE shared tip after the closures that have no delay.")
    if re.search(r"chance of precipitation|zero percent chance|0 percent chance", script, re.I):
        p.append("Say rain plainly ('no rain expected', 'a 20 percent chance of rain'), not 'chance of precipitation'.")
    if language == "en" and len(re.findall(r"\b\d{1,3} degrees\b|\bat \d{1,3}\b|\b\d{1,3} in [A-Z]", script)) > 6:
        p.append("Weather reads too many numbers; summarise similar cities together and give a range for lows/highs instead of every city's number.")
    fillers = sorted({m.group(0).lower() for m in re.finditer(FILLER_RE, script, re.I)})
    if len(re.findall(FILLER_RE, script, re.I)) > 1:
        p.append(f"Too many filler or hedging words ({', '.join(fillers)}); state facts directly and confidently like an experienced RJ.")
    return p


def _mix_problems(ids: list[str], offered: list[dict], targets: dict) -> list[str]:
    """Compare the items used with the station's counts (over = always a problem, under = only if facts were available)."""
    kind = {f["id"]: f["kind"] for f in offered}
    out = []
    for label, key, test in (("traffic", "traffic_items", lambda k: k == "traffic_incident"),
                             ("weather alert", None, lambda k: k == "weather_alert")):
        used = sum(1 for i in ids if test(kind.get(i, "")))
        avail = sum(1 for k in kind.values() if test(k))
        want = targets[key] if key else max(0, targets["weather_items"] - 1)
        if used > want:
            out.append(f"Uses {used} {label} items but the station allows {want}; drop the least important.")
        elif used < min(want, avail) and key:
            out.append(f"Uses {used} {label} items but the station wants {want} and {avail} are offered; add the next most important.")
    stories, avail = len(_stories(ids, offered)), len(_stories([f["id"] for f in offered], offered))
    if stories > targets["news_stories"]:
        out.append(f"Uses {stories} news stories but the station allows {targets['news_stories']}; drop the least important.")
    elif stories < min(targets["news_stories"], avail):
        out.append(f"Uses {stories} news stories but the station wants {targets['news_stories']} and {avail} distinct stories are offered; add another.")
    return out


async def write_script(*, dma: dict, areas: list[dict], language: str, duration: int, slot_local: str,
                       timezone_name: str, facts: list[dict], provider_notes: list[str],
                       must_include: list[str] | None = None, options: dict | None = None) -> dict:
    options = options or {}
    api_key = env("OPENAI_API_KEY")
    model = env("OPENAI_MODEL")
    if not api_key or not model:
        raise GenerationError("OpenAI is not configured (OPENAI_API_KEY / OPENAI_MODEL missing on the server).")
    targets = content_targets(duration, dma.get("content_mix"))
    want_news = targets["news_stories"]
    offered = _offered(facts, duration, must_include, dma.get("content_mix"))
    payload = {
        "station_name": dma.get("station_name") or "",
        "dma": dma["name"],
        "coverage_areas": [{"name": a["name"], "roads": a.get("roads", []), "cities": a.get("cities", []),
                            "neighborhoods": a.get("neighborhoods", [])} for a in areas],
        "broadcast_local_time": slot_local,
        "time_zone": timezone_name,
        "language": f"{language} ({LANGUAGE_NAMES[language]})",
        "duration_seconds": duration,
        "target_words": round(duration * WORDS_PER_SECOND[language]),
        "content_targets": targets,
        "station_style": dma.get("station_style") or "",
        "pronunciation_notes": dma.get("pronunciation_notes") or "",
        "sign_off": dma.get("sign_off") or "",
        "incoming_host": options.get("incoming_host") or "",
        "include_source_attribution": bool(options.get("attribution")),
        "sections_requested": [k for k, v in (options.get("sections") or {"traffic": 1, "weather": 1, "news": 1}).items() if v],
        "data_notes": provider_notes,
        "must_include_fact_ids": must_include or [],
        "facts": [{"id": f["id"], "kind": f["kind"], "priority": f.get("priority", 3), "rank": f.get("rank"), "rank_reason": f.get("rank_reason", ""), "area": re.sub(r"\s+area$", "", f["area"], flags=re.I), "fact": f["text"], **({"story": f["story"]} if f.get("story") else {}),
                   "source": f["provider"], "source_time": f.get("source_time") or "", "retrieved_at": f["retrieved_at"]}
                  for f in offered],
    }
    client = openai.AsyncOpenAI(api_key=api_key, timeout=60, max_retries=2)
    messages = [{"role": "developer", "content": RULES},
                {"role": "user", "content": json.dumps(payload, ensure_ascii=False)}]
    try:
        response, out = await _call(client, model, messages)
        problems = lint_script(out.script, language)
        offered_stories = len(_stories([f["id"] for f in offered], offered))
        if not must_include:
            problems += _mix_problems(out.included_fact_ids, offered, targets)
        if problems:
            messages += [{"role": "assistant", "content": response.output_text},
                         {"role": "user", "content": "Rewrite the script to fix these problems, using the same facts and rules. Keep everything else that was right:\n- " + "\n- ".join(problems)}]
            response, out = await _call(client, model, messages)
    finally:
        await client.close()
    remaining = lint_script(out.script, language)
    if not must_include:
        remaining += [p.split(";")[0] + "." for p in _mix_problems(out.included_fact_ids, offered, targets)]

    notes = list(out.producer_notes)
    if remaining:
        notes.append("Style check: " + " ".join(remaining))
    if not out.script.strip():
        reason = " ".join(notes) or "no usable facts"
        raise GenerationError(f"The model returned no script text. Its note: {reason[:500]}")
    if out.language != language:
        raise GenerationError(f"Model returned language '{out.language}' but '{language}' was requested.")
    if language == "ml" and len(MALAYALAM_RE.findall(out.script)) < max(10, len(out.script) * 0.2):
        raise GenerationError("Model output is not in Malayalam script.")
    if language == "ml":
        out.script = _ml_style(out.script)
    known = {f["id"] for f in facts}
    unknown = [i for i in out.included_fact_ids if i not in known]
    if unknown:
        notes.append(f"Model cited unknown fact IDs {unknown}; they were removed. Check the script against the source facts.")
    est = estimate_seconds(out.script, language)
    if est > duration * 1.25:
        notes.append(f"Script may run long: about {est}s for a {duration}s slot.")
    elif duration >= 60 and est < duration * 0.7 and not must_include:
        notes.append(f"Read is about {est}s for a {duration}s slot: not enough usable, important facts to fill it without padding.")
    used = set(out.included_fact_ids)
    fahrenheit = any("°F" in f["text"] for f in facts)
    if fahrenheit and re.search(r"celsius|°C|സെൽഷ്യസ്|സെല്ഷ്യസ്", out.script, re.IGNORECASE):
        notes.append("Check units: the script mentions Celsius but the weather source reports Fahrenheit.")
    missed = [f["id"] for f in facts if f.get("priority") == 1 and f["id"] not in used]
    already = " ".join(out.producer_notes)
    if missed and not must_include and not all(i in already for i in missed):
        notes.append(f"High-priority items not included (did not fit or judged not relevant): {', '.join(missed)}.")
    news_used = _stories(out.included_fact_ids, offered)
    script = re.sub(r"(First, traffic\.|ആദ്യം\s*traffic\.)\s*(?=\n\s*\n|$)", "", out.script.strip())
    script = re.sub(r"[ \t]+\n", "\n", script).strip()
    return {
        "headline": out.headline.strip(),
        "script": script,
        "estimated_seconds": est,
        "model_estimated_seconds": out.estimated_seconds,
        "included_fact_ids": [i for i in out.included_fact_ids if i in known],
        "producer_notes": notes,
        "source_timestamps": [s.model_dump() for s in out.source_timestamps if s.fact_id in known],
        "model": model,
        "response_id": response.id,
    }
