"""Outbound and return flights with fares for future dates (Travelpayouts / Aviasales Data API, free).

For one route and month it gives the cheapest flight found for each day: airline, flight number,
departure time, number of stops, duration and fare. These are CACHED results from recent searches, not
live availability, and the API does not say WHERE a flight stops (only how many stops). Popular routes
(Delhi-Goa, Delhi-Dubai) are well covered; quiet routes often have nothing.
"""
import os
import time
from datetime import date, timedelta

import requests

from common.logger import get_logger
from tools import flight_tool

logger = get_logger(__name__)

TICKETS_URL = "https://api.travelpayouts.com/aviasales/v3/prices_for_dates"
AIRLINES_URL = "https://api.travelpayouts.com/data/en/airlines.json"
CACHE_TTL_SECONDS = 3 * 3600
NEAREST_GAP_DAYS = 3  # how far from the wanted return day we still offer a return flight
DISCLAIMER = (
    "These are the cheapest flights travel sites recently saw (cached, not live availability). "
    "Prices and times can change, and the fare data does not say where a stop is. Confirm on the booking site."
)
_cache: dict[tuple, tuple[float, object]] = {}


def _cached(key: tuple):
    entry = _cache.get(key)
    return entry[1] if entry and time.time() - entry[0] < CACHE_TTL_SECONDS else None


def _store(key: tuple, value):
    _cache[key] = (time.time(), value)
    return value


def _headers() -> dict | None:
    token = (os.getenv("TRAVELPAYOUTS_TOKEN") or "").strip()
    return {"X-Access-Token": token} if token else None  # in a header, never in the URL


def airline_name(code: str) -> str:
    """"6E" -> "IndiGo" (falls back to the code if the name list can't be loaded)."""
    names = _cached(("airlines",))
    if names is None:
        try:
            rows = requests.get(AIRLINES_URL, timeout=30).json()
            names = _store(("airlines",), {r["code"]: r["name"] for r in rows if r.get("code") and r.get("name")})
        except (requests.exceptions.RequestException, ValueError, TypeError, KeyError):
            names = {}
    return names.get(code, code)


def month_tickets(origin_iata: str, dest_iata: str, month: str) -> dict[str, dict]:
    """The cheapest one-way flight for each day of `month` ("YYYY-MM"), keyed by date. {} if none/unavailable.

    Each ticket: {date, price (INR), airline (code), flight_number, departs (local ISO time), stops,
    duration_min, from_airport, to_airport}.
    """
    headers = _headers()
    if headers is None:
        return {}
    key = ("tickets", origin_iata, dest_iata, month)
    hit = _cached(key)
    if hit is not None:
        return hit

    try:
        payload = requests.get(
            TICKETS_URL,
            params={
                "origin": origin_iata, "destination": dest_iata, "departure_at": month, "one_way": "true",
                "currency": "inr", "sorting": "price", "unique": "false", "limit": 100,
            },
            headers=headers,
            timeout=30,
        ).json()
    except (requests.exceptions.RequestException, ValueError):
        logger.exception("Flight fare request failed.")
        return {}
    if not payload.get("success"):
        logger.warning(f"Flight fare API error: {payload.get('error') or payload.get('message')}")
        return {}

    rows_by_day: dict[str, dict[str, dict]] = {}
    for row in payload.get("data") or []:
        departs, price = str(row.get("departure_at") or ""), row.get("price")
        day = departs[:10]
        if not day.startswith(month) or not isinstance(price, (int, float)):
            continue
        ticket = {
            "date": day, "price": int(price), "airline": row.get("airline"), "flight_number": row.get("flight_number"),
            "departs": departs, "stops": row.get("transfers"), "duration_min": row.get("duration") or row.get("duration_to"),
            "from_airport": row.get("origin_airport") or origin_iata, "to_airport": row.get("destination_airport") or dest_iata,
        }
        flight_id = f"{ticket['airline']}{ticket['flight_number']}"
        day_rows = rows_by_day.setdefault(day, {})
        if flight_id not in day_rows or ticket["price"] < day_rows[flight_id]["price"]:
            day_rows[flight_id] = ticket
    by_day: dict[str, dict] = {}
    for day, day_rows in rows_by_day.items():
        ranked = sorted(day_rows.values(), key=lambda t: t["price"])
        by_day[day] = {**ranked[0], "same_day": sorted(ranked[1:], key=lambda t: t["departs"])}
    return _store(key, by_day)


def rupees(amount: int) -> str:
    """12345 -> "₹12,345" (Indian grouping: 123456 -> "₹1,23,456")."""
    digits = str(int(amount))
    if len(digits) <= 3:
        return f"₹{digits}"
    head, tail = digits[:-3], digits[-3:]
    groups = []
    while len(head) > 2:
        groups.insert(0, head[-2:])
        head = head[:-2]
    if head:
        groups.insert(0, head)
    return "₹" + ",".join(groups + [tail])


def _place(iata: str) -> str:
    """"DEL" -> "Indira Gandhi International Airport (DEL)"."""
    name = (flight_tool.AIRPORTS.get(iata) or {}).get("name")
    return f"{name} ({iata})" if name else iata


def format_leg(label: str, ticket: dict) -> str:
    """One flight as the text block the UI turns into a flight card."""
    airline = ticket.get("airline") or ""
    flight = f"{airline} {ticket.get('flight_number') or ''}".strip() or "unknown"
    return (
        "Kind: leg\n"
        f"Leg: {label}\n"
        f"Date: {ticket['date']}\n"
        f"From: {_place(ticket['from_airport'])}\n"
        f"To: {_place(ticket['to_airport'])}\n"
        f"Airline: {airline_name(airline) if airline else 'Unknown airline'}\n"
        f"Flight: {flight}\n"
        f"Departs: {ticket['departs'][11:16] or 'unknown'}\n"
        f"Stops: {ticket['stops'] if ticket['stops'] is not None else 'unknown'}\n"
        f"Duration: {ticket['duration_min'] or 'unknown'}\n"
        f"Fare: {ticket['price']}"
    )


def _closest(tickets: dict[str, dict], wanted: str, max_gap: int | None = None) -> dict | None:
    """The ticket on `wanted`, else the nearest day with one (within `max_gap` days if given)."""
    if wanted in tickets:
        return tickets[wanted]
    goal = date.fromisoformat(wanted)
    gap, best = min(((abs((date.fromisoformat(d) - goal).days), d) for d in tickets), default=(None, None))
    if best is None or (max_gap is not None and gap > max_gap):
        return None
    return tickets[best]


def _with_return(out_ticket: dict, length: int | None, dep_iata: str, arr_iata: str) -> tuple[dict | None, int]:
    """(return ticket near day out + length, total price) for an outbound ticket; (None, outbound price) if none."""
    if length is None:
        return None, out_ticket["price"]
    wanted = (date.fromisoformat(out_ticket["date"]) + timedelta(days=length)).isoformat()
    back = _closest(month_tickets(arr_iata, dep_iata, wanted[:7]), wanted, NEAREST_GAP_DAYS)
    return back, out_ticket["price"] + (back["price"] if back else 0)


MAX_OTHER_FLIGHTS = 5


def same_day_text(ticket: dict) -> str:
    """Markdown list of the other flights with fares seen on the same day and route ("" if none)."""
    others = ticket.get("same_day") or []
    if not others:
        return ""
    rows = []
    for o in others[:MAX_OTHER_FLIGHTS]:
        stops = o["stops"]
        stop_text = "non-stop" if stops == 0 else f"{stops} stop{'s' if stops != 1 else ''}" if stops is not None else "stops unknown"
        rows.append(f"- {airline_name(o['airline'] or '')} {o['airline'] or ''}{o['flight_number'] or ''}: departs {o['departs'][11:16]}, {stop_text}, from {rupees(o['price'])}")
    head = f"**More flights on {ticket['date']} ({ticket['from_airport']} → {ticket['to_airport']})**"
    return head + "\n" + "\n".join(rows)


def other_flights_text(dep_iata: str, arr_iata: str, skip_number: str | None) -> str:
    """Markdown list of the other flights that usually fly dep -> arr ("" if none are known)."""
    skip = (skip_number or "").replace(" ", "")
    flights = [f for f in flight_tool.route_schedule(dep_iata, arr_iata) if f["number"] != skip][:MAX_OTHER_FLIGHTS]
    if not flights:
        return ""
    rows = [f"- {f['airline']} {f['number']}: departs {f['departs']}" + (f", arrives {f['arrives']}" if f["arrives"] else "") for f in flights]
    return (f"**More flights on {dep_iata} → {arr_iata}** (their usual daily schedule, seen in live data; fares not shown, "
            "and the cheapest-fare flight above may be one of them):\n" + "\n".join(rows))


def fare_plan(
    origin: str, destination: str, start_date: str | None, end_date: str | None,
    travel_month: str | None, trip_days: int | None,
) -> dict | None:
    """Flights-tab entries (outbound + return flight, and a note), or None when there is nothing to show.

    Returns {"entries": [...], "suggested_date": str | None}. With a date, that day (or the nearest day
    with a flight) is used. With only a month, the day with the cheapest outbound + return is chosen and
    suggested. The return is `trip_days - 1` days later (or on `end_date`).
    """
    dep_iata, arr_iata = flight_tool.parse_route(f"flights from {origin} to {destination}")
    month = travel_month or (start_date[:7] if start_date else None)
    if not (dep_iata and arr_iata and month):
        return None
    outbound = month_tickets(dep_iata, arr_iata, month)
    if not outbound:
        return None

    length = (trip_days - 1) if trip_days else (
        (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days if start_date and end_date else None
    )
    year, number = (int(part) for part in month.split("-"))
    label = date(year, number, 1).strftime("%B %Y")

    if start_date:
        first = _closest(outbound, start_date)
        back, _ = _with_return(first, length, dep_iata, arr_iata)
        suggested = first["date"] if first["date"] != start_date else None
        summary = (f"Your date {start_date} has a flight." if not suggested else
                   f"No flight with a fare was found for {start_date}; the nearest day with one is {first['date']}.")
    else:
        # the day with the cheapest outbound + return together (the 10 cheapest outbound days are tried)
        options = [(_with_return(t, length, dep_iata, arr_iata), t) for t in sorted(outbound.values(), key=lambda t: t["price"])[:10]]
        options.sort(key=lambda option: (option[0][0] is None and length is not None, option[0][1], option[1]["date"]))
        (back, _), first = options[0]
        suggested = first["date"]
        summary = f"Flights were found on {len(outbound)} days in {label}. The cheapest trip starts on {suggested}."

    total = first["price"] + (back["price"] if back else 0)
    if back:
        summary += f" Outbound {rupees(first['price'])} + return {rupees(back['price'])} = about {rupees(total)} in total."
        if first["to_airport"] != back["from_airport"]:
            summary += (f" Heads-up: you arrive at {first['to_airport']} but the return leaves from {back['from_airport']} "
                        "(a city with two airports), so plan the transfer.")
    elif length is not None:
        summary += " No return flight with a fare was found near the return day; check the links below for the way back."
    else:
        summary += f" Fare from {rupees(first['price'])}. Tell me how many days you stay (or the return date) and I will add the return flight."

    links = flight_tool.links_block(origin, destination, suggested or start_date, None if (suggested or start_date) else travel_month)
    more = [same_day_text(first) or other_flights_text(dep_iata, arr_iata, f"{first['airline']}{first['flight_number']}")]
    if back:
        more.append(same_day_text(back) or other_flights_text(arr_iata, dep_iata, f"{back['airline']}{back['flight_number']}"))
    note = "\n\n".join(part for part in (f"{flight_tool.NOTE_PREFIX} {summary} {DISCLAIMER}", *more, links) if part)
    cards = [format_leg("Outbound", first)] + ([format_leg("Return", back)] if back else [])
    return {"entries": cards + [note], "suggested_date": suggested}
