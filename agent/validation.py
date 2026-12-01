"""Request understanding and safety checks, run BEFORE any tool or plan is generated.

The planner must refuse what it cannot do honestly instead of inventing an
answer: past dates, impossible dates, non-travel requests, unknown places and
impossible routes. A rejected request raises RequestRejected, whose message is
safe to show to the user.
"""
import json
import re
from datetime import date, datetime, timedelta

from common.logger import get_logger
from tools.maps_tool import geocode

logger = get_logger(__name__)

MAX_QUERY_LENGTH = 1000
# Geoapify gives confidence 0 when a name only matches a known ALIAS (Ooty ->
# Udhagamandalam), which is a real place. A value strictly between 0 and this
# threshold is a weak fuzzy guess ("Mars colony" -> "Lumding Railway Colony", 0.3).
MIN_FUZZY_CONFIDENCE = 0.5


class RequestRejected(ValueError):
    """The request can't be planned honestly; str(error) explains why."""


class PlannerUnavailable(RuntimeError):
    """The request couldn't be checked right now (e.g. the LLM is rate-limited); retry later."""


# =========================
# Deterministic date checks (do not depend on the LLM)
# =========================
MONTHS = {
    "january": 1, "february": 2, "march": 3, "april": 4, "may": 5, "june": 6,
    "july": 7, "august": 8, "september": 9, "october": 10, "november": 11,
    "december": 12, "jan": 1, "feb": 2, "mar": 3, "apr": 4, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "sept": 9, "oct": 10, "nov": 11, "dec": 12,
}
_MONTH = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + ")"
_ORD = r"(?:st|nd|rd|th)?"

# (pattern, kind) - tried in this order; each match is blanked out so a later,
# looser pattern can't re-read the same text ("20 December 2026" vs "December 2026").
_DATE_PATTERNS = [
    (re.compile(rf"\b(\d{{1,2}}){_ORD}\s+(?:of\s+)?{_MONTH}\.?,?\s+(\d{{4}})\b", re.I), "dmy"),
    (re.compile(rf"\b{_MONTH}\.?\s+(\d{{1,2}}){_ORD},?\s+(\d{{4}})\b", re.I), "mdy"),
    (re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b"), "iso"),
    (re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{4})\b"), "dmy_numeric"),
    (re.compile(rf"\b{_MONTH}\.?,?\s+(\d{{4}})\b", re.I), "month_year"),
]

_PAST_WORDS = re.compile(
    r"\b(yesterday|last\s+(?:week|month|year)|\d+\s+(?:days?|weeks?|months?|years?)\s+ago)\b",
    re.I,
)


def _find_dates(text: str) -> list[tuple[str, int, int, int | None]]:
    """Return (matched text, year, month, day-or-None) for every explicit date in text."""
    found = []
    working = text
    for pattern, kind in _DATE_PATTERNS:
        for match in pattern.finditer(working):
            g = match.groups()
            if kind == "dmy":
                day, month, year = int(g[0]), MONTHS[g[1].lower()], int(g[2])
            elif kind == "mdy":
                month, day, year = MONTHS[g[0].lower()], int(g[1]), int(g[2])
            elif kind == "iso":
                year, month, day = int(g[0]), int(g[1]), int(g[2])
            elif kind == "dmy_numeric":
                day, month, year = int(g[0]), int(g[1]), int(g[2])
            else:  # month_year
                month, year, day = MONTHS[g[0].lower()], int(g[1]), None
            found.append((match.group(0), year, month, day))
        working = pattern.sub(lambda m: " " * len(m.group(0)), working)
    return found


def check_dates(text: str, today: date | None = None) -> None:
    """Raise RequestRejected for past or invalid dates mentioned in the request."""
    today = today or date.today()

    if _PAST_WORDS.search(text):
        raise RequestRejected(
            "I can only plan future trips, but your request refers to a date in the past. "
            f"Today is {today:%d %b %Y}; please give a future travel date."
        )

    for label, year, month, day in _find_dates(text):
        if day is None:
            if (year, month) < (today.year, today.month):
                raise RequestRejected(
                    f"I can't plan a trip for \"{label}\" because that month is in the past "
                    f"(today is {today:%d %b %Y}). Please choose a future date."
                )
            continue
        try:
            parsed = date(year, month, day)
        except ValueError:
            raise RequestRejected(f"\"{label}\" is not a valid calendar date. Please check the date.")
        if parsed < today:
            raise RequestRejected(
                f"I can't plan a trip for {parsed:%d %b %Y} because that date is in the past "
                f"(today is {today:%d %b %Y}). Please choose a future date."
            )


# =========================
# Understanding the request (LLM extraction + sanity checks)
# =========================
PARSE_PROMPT = """Extract trip details from the user's message. Today's date is {today}.
Reply with ONLY a JSON object, no other text:
{{"is_travel_request": true/false,
  "origin": "place name or null",
  "destination": "place name or null",
  "destination_is_real": true/false,
  "start_date": "YYYY-MM-DD or null",
  "end_date": "YYYY-MM-DD or null",
  "start_month": "YYYY-MM or null",
  "trip_days": number of days or null,
  "reason": "short reason if this is not a usable travel request, else empty"}}

Rules:
- origin/destination: just the place name in English (city, region or country), no extra words; fix obvious typos.
- A message that is only a place name (e.g. "Tokyo") is a travel request for that place.
- When a name is both a famous city and a state/province, and the user means the city, write the city explicitly ("New York" -> "New York City").
- destination_is_real is false for fictional, mythical, made-up or non-Earth places (Atlantis, Narnia, Wakanda, Hogwarts, Mars colony, Moon base, Pandora...). If you are not sure a place really exists on Earth, answer false.
- start_date/end_date: ONLY when the user names a specific day (or "tomorrow", "in 2 weeks"). NEVER choose a day yourself.
- If the user gives only a month ("January 2027", "next March") set start_month to that month and leave start_date null. Seasons or vague times ("monsoon", "summer") leave all date fields null.
- trip_days: the length of the trip in days ("5-day" = 5, "7 nights" = 8); null if not stated.
- Resolve relative dates ("next March", "in 2 weeks") from today's date; use null for anything not stated.
- is_travel_request is false if the message is not about planning a trip, or has no identifiable destination.

Message: {query}"""


def _parse_with_llm(llm, query: str, today: date) -> dict | None:
    """Ask the LLM for structured trip details; None if it fails or returns junk."""
    try:
        reply = llm.invoke(PARSE_PROMPT.format(today=today.isoformat(), query=query)).content
        match = re.search(r"\{.*\}", reply, re.S)
        data = json.loads(match.group(0)) if match else None
        return data if isinstance(data, dict) else None
    except Exception:
        logger.exception("LLM request parsing failed; using the rule-based fallback.")
        return None


def _as_date(value) -> date | None:
    """Parse an ISO date string, or None."""
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except (TypeError, ValueError):
        return None


def _as_month(value) -> tuple[int, int] | None:
    """Parse "YYYY-MM" into (year, month), or None."""
    match = re.fullmatch(r"(\d{4})-(\d{1,2})", str(value or "").strip())
    if match and 1 <= int(match.group(2)) <= 12:
        return int(match.group(1)), int(match.group(2))
    return None


def _as_trip_days(value) -> int | None:
    """A sane trip length (1-60 days), or None."""
    try:
        days = int(value)
    except (TypeError, ValueError):
        return None
    return days if 1 <= days <= 60 else None


_MULTI_STOP = re.compile(r"\s+(?:and|then|plus|via)\s+|\s*[&+,/]\s*", re.IGNORECASE)


def understand_request(llm, query: str, today: date | None = None) -> dict:
    """Validate a user request and extract {origin, destination, start_date, end_date}.

    Raises RequestRejected with a user-facing reason when it can't be planned.
    """
    today = today or date.today()
    query = (query or "").strip()

    if not query:
        raise RequestRejected("Please describe the trip you want to plan.")
    if len(query) > MAX_QUERY_LENGTH:
        raise RequestRejected(f"Your request is too long (max {MAX_QUERY_LENGTH} characters). Please shorten it.")

    check_dates(query, today)

    parsed = _parse_with_llm(llm, query, today)
    if parsed is None:
        # Never guess: with no reliable understanding of the request we can't
        # tell a bad request from a good one, so say the service is unavailable.
        raise PlannerUnavailable("The planner is temporarily unavailable. Please try again in a minute.")

    if not parsed.get("is_travel_request") or not parsed.get("destination"):
        raise RequestRejected(
            parsed.get("reason")
            or "I couldn't find a destination in your message. Tell me where you want to go."
        )
    if parsed.get("destination_is_real") is False:
        raise RequestRejected(
            f"\"{parsed['destination']}\" isn't a real travel destination. Please name a real city, region or country."
        )

    origin = (parsed.get("origin") or "").strip() or None
    # "Varanasi and Ayodhya" -> check every stop, plan around the first one.
    stops = [s.strip() for s in _MULTI_STOP.split(str(parsed["destination"])) if s.strip()]
    destination = stops[0]
    start, end = _as_date(parsed.get("start_date")), _as_date(parsed.get("end_date"))
    month = _as_month(parsed.get("start_month"))
    trip_days = _as_trip_days(parsed.get("trip_days"))

    # The regex check above is the authority on past dates; dates the LLM
    # resolved into the past (without the text saying so) are simply ignored.
    if start and start < today:
        start, end = None, None
    if month and month < (today.year, today.month):
        month = None
    if start:
        month = None  # an exact day always wins over a month
    if start and not end and trip_days:
        end = start + timedelta(days=trip_days - 1)
    elif start and end and not trip_days:
        trip_days = _as_trip_days((end - start).days + 1)
    if start and end and end < start:
        raise RequestRejected("Your return date is before your departure date. Please check your dates.")
    if origin and origin.lower() == destination.lower():
        raise RequestRejected("Your origin and destination are the same place. Where do you want to go?")

    places = []
    for stop in stops:
        place = geocode(stop)
        confidence = place.get("rank", {}).get("confidence", 0) if place else 0
        if place is None or 0 < confidence < MIN_FUZZY_CONFIDENCE:
            raise RequestRejected(
                f"I couldn't find a place called \"{stop}\". Please check the spelling or name a city, region or country."
            )
        places.append(place)

    # Coordinates for the 3D globe. A missing origin is not an error: we just draw no arc.
    try:
        origin_place = geocode(origin) if origin else None
    except Exception:
        origin_place = None

    return {
        "origin": origin,
        "destination": destination.lower(),
        "start_date": start.isoformat() if start else None,
        "end_date": end.isoformat() if end else None,
        "travel_month": f"{month[0]:04d}-{month[1]:02d}" if month else None,
        "trip_days": trip_days,
        "route": {
            "origin": _point(origin, origin_place),
            "destination": _point(destination, places[0]),
        },
    }


def _point(name: str | None, place: dict | None) -> dict | None:
    """{name, lat, lon} for the globe, or None when the geocoder gave no coordinates."""
    if not name or not place or place.get("lat") is None or place.get("lon") is None:
        return None
    return {
        "name": name if name != name.lower() else name.title(),
        "lat": round(float(place["lat"]), 4),
        "lon": round(float(place["lon"]), 4),
    }


def day_labels(start_date: str | None, trip_days: int | None) -> list[str]:
    """Calendar labels for each trip day, e.g. "Day 1 - Fri 15 Jan 2027".

    Computed here, not by the LLM, so the weekdays and dates are always right.
    """
    start = _as_date(start_date)
    if not start or not trip_days:
        return []
    return [
        f"Day {i + 1} - {start + timedelta(days=i):%a %d %b %Y}"
        for i in range(trip_days)
    ]


def month_label(travel_month: str | None) -> str | None:
    """"2027-01" -> "January 2027"."""
    month = _as_month(travel_month)
    return date(month[0], month[1], 1).strftime("%B %Y") if month else None
