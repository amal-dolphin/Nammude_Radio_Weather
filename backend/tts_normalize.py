"""Turns an approved script into pronunciation-ready text for text-to-speech."""
import re

from num2words import num2words

STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California", "CO": "Colorado",
    "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho",
    "IL": "Illinois", "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire", "NJ": "New Jersey",
    "NM": "New Mexico", "NY": "New York", "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma",
    "OR": "Oregon", "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "D.C.",
}
ROUTE_PREFIX = {"I": "Interstate", "IH": "Interstate", "US": "U.S. Route", "SH": "State Highway", "SR": "State Route",
                "FM": "Farm to Market", "RM": "Ranch to Market", "CR": "County Road", "PA": "Pennsylvania Route",
                **{k: f"{v} Route" for k, v in STATES.items() if k not in ("PA",)}}
NAMED_ROUTES = ("Loop", "Beltway", "Spur", "Highway", "Route", "Exit", "Interstate", "Tollway", "Farm to Market")
SUFFIX = {"E": "East", "W": "West", "N": "North", "S": "South"}
MONTHS = {"jan": "January", "feb": "February", "mar": "March", "apr": "April", "may": "May", "jun": "June",
          "jul": "July", "aug": "August", "sep": "September", "sept": "September", "oct": "October", "nov": "November",
          "dec": "December"}
STREET_TYPES = {"blvd": "Boulevard", "ave": "Avenue", "pkwy": "Parkway", "fwy": "Freeway", "hwy": "Highway",
                "expy": "Expressway", "tpke": "Turnpike", "rd": "Road", "ln": "Lane", "st": "Street", "dr": "Drive"}
BOUND = {"NB": "northbound", "SB": "southbound", "EB": "eastbound", "WB": "westbound"}
UNITS = {"mph": "miles per hour", "km/h": "kilometers per hour", "kph": "kilometers per hour", "kts": "knots",
         "kt": "knots", "ft": "feet", "mi": "miles", "in": "inches"}
SAFE_CAPS = {"U.S.", "A.M.", "P.M.", "NWS", "TSA", "FAA", "NFL", "NBA", "MLB", "NHL", "FBI", "ICE", "DMV", "ER",
             "RJ", "TV", "UK", "USA", "NASA", "AC", "OK"}
MALAYALAM_ORDINAL = r"(?:ാമത്തെ|ാമത്|ാം)"


def words(n: str | int | float) -> str:
    s = str(n).replace(",", "")
    if s.startswith("-"):
        return "minus " + words(s[1:])
    return (num2words(float(s)) if "." in s else num2words(int(s))).replace(",", "")


def route_words(num: str) -> str:
    n = int(num)
    if n < 100:
        return num2words(n)
    if n < 1000:
        head, rest = divmod(n, 100)
        if rest == 0:
            return f"{num2words(head)} hundred"
        return f"{num2words(head)}-{'oh-' + num2words(rest) if rest < 10 else num2words(rest)}"
    head, rest = divmod(n, 100)
    return f"{num2words(head)}-{'hundred' if rest == 0 else ('oh-' + num2words(rest) if rest < 10 else num2words(rest))}"


def apply_pronunciations(text: str, rules: list[dict]) -> str:
    table = {(r.get("term") or "").strip().lower(): (r.get("say") or "").strip() for r in rules or []}
    table = {k: v for k, v in table.items() if k and v}
    if not table:
        return text
    pattern = "|".join(re.escape(k) for k in sorted(table, key=len, reverse=True))
    return re.sub(rf"(?<!\w)(?:{pattern})(?!\w)", lambda m: table[m.group(0).lower()], text, flags=re.IGNORECASE)


def _route(m: re.Match) -> str:
    prefix, num, suf, kind = m.group(1), m.group(2), m.group(3), (m.group(4) or "").upper()
    name = ROUTE_PREFIX.get(prefix.upper())
    if not name:
        return m.group(0)
    spoken = f"{route_words(num)}{' ' + SUFFIX[suf] if suf else ''}"
    if kind == "LOOP":
        return f"Loop {spoken}"
    if kind == "SPUR":
        return f"Spur {spoken}"
    return f"{name} {spoken}{' Business' if kind in ('BR', 'BUS') else ''}{' Toll' if kind == 'TOLL' else ''}"


def _fraction(m: re.Match) -> str:
    a, b = int(m.group(1)), int(m.group(2))
    if (a, b) == (24, 7):
        return "twenty-four seven"
    if b == 2:
        return "one half" if a == 1 else f"{num2words(a)} halves"
    if b == 4:
        return "a quarter" if a == 1 else f"{num2words(a)} quarters"
    den = num2words(b, to="ordinal")
    return f"{num2words(a)} {den}{'s' if a != 1 else ''}"


def _unit_word(sym: str) -> str:
    s = sym.replace(" ", "")
    return " percent" if s == "%" else " degrees Celsius" if s.endswith("C") else " degrees"


def _clock(h: str, mnt: str) -> str:
    minute = int(mnt)
    if minute == 0:
        return f"{num2words(int(h))} o'clock"
    return f"{num2words(int(h))} {'oh ' + num2words(minute) if minute < 10 else num2words(minute)}"


def _ml_meridiem(word: str, hour: int) -> str:
    """AM/PM from a Malayalam time-of-day word (രാവിലെ 9 → 9 AM, രാത്രി 11 → 11 PM, രാത്രി 2 → 2 AM)."""
    if word in ("രാവിലെ", "പുലർച്ചെ"):
        return "AM"
    if word == "രാത്രി" and (hour == 12 or hour < 5):
        return "AM"
    return "PM"


def _time(m: re.Match) -> str:
    hour, minute, ap = int(m.group(1)), m.group(2), m.group(3).upper()
    spoken = num2words(hour)
    if minute and minute != "00":
        spoken += f" {'oh ' + num2words(int(minute)) if int(minute) < 10 else num2words(int(minute))}"
    return f"{spoken} {ap}.M."


def _date(m: re.Match) -> str:
    out = f"{MONTHS[m.group(1).lower()[:4].rstrip('.') if m.group(1).lower().startswith('sept') else m.group(1).lower()[:3]]} {num2words(int(m.group(2)), to='ordinal')}"
    return out + (f", {num2words(int(m.group(3)), to='year')}" if m.group(3) else "")


def _street(m: re.Match) -> str:
    return STREET_TYPES[m.group(1).lower()]


def _number(m: re.Match) -> str:
    s = m.group(0)
    if re.fullmatch(r"(19|20)\d\d", s):
        return num2words(int(s), to="year")
    return words(s)


def normalize(text: str, glossary: list[dict] | None = None) -> str:
    t = apply_pronunciations(text, glossary or [])
    t = re.sub(r"\b(IH|I|US|SH|SR|FM|RM|CR|[A-Z]{2})[- ]?(\d{1,4})([NSEW])?(?:-(LOOP|BR|BUS|SPUR|TOLL))?(?![\w])",
               lambda m: _route(m) if m.group(1).upper() in ROUTE_PREFIX else m.group(0), t)
    t = re.sub(rf"\b({'|'.join(NAMED_ROUTES)})\s+(\d{{1,4}})([NSEW])?\b",
               lambda m: f"{m.group(1)} {route_words(m.group(2))}{' ' + SUFFIX[m.group(3)] if m.group(3) else ''}", t, flags=re.IGNORECASE)
    t = re.sub(r"\b(NB|SB|EB|WB)\b", lambda m: BOUND[m.group(1)], t)
    t = re.sub(rf"\b(\d{{3,4}})\s+(?=(?:{'|'.join(NAMED_ROUTES)}|Freeway|Parkway)\b)", lambda m: f"{route_words(m.group(1))} ", t)
    t = re.sub(r"(രാവിലെ|പുലർച്ചെ|ഉച്ചയ്ക്ക്|ഉച്ചക്ക്|ഉച്ച|വൈകുന്നേരം|വൈകിട്ട്|രാത്രി)\s*(\d{1,2})(:\d{2})?(?!\s*[:\d])(?!\s*[AaPp]\.?\s?[Mm])",
               lambda m: f"{m.group(1)} {m.group(2)}{m.group(3) or ''} {_ml_meridiem(m.group(1), int(m.group(2)))}", t)
    t = re.sub(r"\b(\d{1,2})(?::(\d{2}))?\s*([AaPp])\.?\s?[Mm]\b\.?", _time, t)
    t = re.sub(r"\b(\d{1,2}):(\d{2})\b", lambda m: _clock(m.group(1), m.group(2)), t)
    t = re.sub(r"\b(Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sept|Sep|Oct|Nov|Dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?\b(?:,?\s+(\d{4}))?",
               _date, t)
    t = re.sub(r"\$(\d[\d,]*(?:\.\d+)?)", lambda m: f"{words(m.group(1))} dollars", t)
    t = re.sub(r"(?<![\w/])(\d{1,2})/(\d{1,2})(?![\w/])", _fraction, t)
    t = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*[–—-]\s*(\d[\d,]*(?:\.\d+)?)\s*(%|°\s*[CF]\b|°)",
               lambda m: f"{words(m.group(1))} to {words(m.group(2))}{_unit_word(m.group(3))}", t)
    t = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*[–—-]\s*(\d[\d,]*(?:\.\d+)?)(?=\s*(?:%|°|percent|degrees|knots|kts?|feet|ft|mph|miles|inches|lanes|minutes|hours|[a-zA-Z\u0D00-\u0D7F]))",
               lambda m: f"{words(m.group(1))} to {words(m.group(2))}", t)
    t = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*%", lambda m: f"{words(m.group(1))} percent", t)
    t = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*°\s*C\b", lambda m: f"{words(m.group(1))} degrees Celsius", t)
    t = re.sub(r"(-?\d[\d,]*(?:\.\d+)?)\s*°(?:\s*F\b)?", lambda m: f"{words(m.group(1))} degrees", t)
    t = re.sub(r"(?<=[\d\s])(mph|km/h|kph|kts|kt|ft|mi)\b", lambda m: UNITS[m.group(1)], t, flags=re.IGNORECASE)
    t = re.sub(r"(\d+)(st|nd|rd|th)\b", lambda m: num2words(int(m.group(1)), to="ordinal").replace(" and ", " ").replace(",", ""), t)
    t = re.sub(rf"(\d+)\s*-?\s*{MALAYALAM_ORDINAL}", lambda m: num2words(int(m.group(1)), to="ordinal").replace(" and ", " ").replace(",", ""), t)
    t = re.sub(r"(?<=[A-Za-z0-9] )(Blvd|BLVD|Ave|AVE|Pkwy|PKWY|Fwy|FWY|Hwy|HWY|Expy|EXPY|Tpke|Rd|RD|Ln|LN|St|ST|Dr|DR)\.?(?![A-Za-z])(?! [A-Z][a-z])",
               _street, t)
    t = re.sub(r"(?<![\w.])-?\d[\d,]*(?:\.\d+)?(?!\w)|(?<![\w.])\d+(?=[-\u0D00-\u0D7F])", _number, t)
    t = re.sub(r"\s*&\s*", " and ", t)
    t = re.sub(r"(?<=[A-Za-z])\s*/\s*(?=[A-Za-z])", " and ", t)
    return re.sub(r"[ \t]{2,}", " ", t)


def warnings(spoken: str) -> list[dict]:
    out, seen = [], set()

    def add(token: str, msg: str):
        if token not in seen:
            seen.add(token)
            out.append({"token": token, "message": msg})

    for sym in re.findall(r"[%°#@$&/+=*~^|\\<>]", spoken):
        add(sym, f"Unexpanded symbol \u201c{sym}\u201d may be skipped or read oddly.")
    for num in re.findall(r"\d+", spoken):
        add(num, f"Number \u201c{num}\u201d was not turned into words.")
    for ab in re.findall(r"\b(?:Blvd|Ave|Pkwy|Fwy|Hwy|Expy|Rd|Ln|St|Dr|mph|kts)\b\.?", spoken):
        add(ab, f"Abbreviation \u201c{ab}\u201d may be mispronounced.")
    for caps in re.findall(r"(?<![\w.])[A-Z]{2,6}(?![\w.])", spoken):
        if caps not in SAFE_CAPS:
            add(caps, f"\u201c{caps}\u201d may be spelled out letter by letter. Add it to the pronunciation guide if needed.")
    return out
