"""Future-date flight handling: never show today's flights as if they were for a later date."""
from datetime import date

import pytest

from tools import flight_tool
from tools.flight_tool import NO_FLIGHTS_PREFIX, flight_search_links, future_flight_note

TODAY = date(2026, 12, 1)


def note(start_date, origin="Delhi", destination="goa", month=None):
    return future_flight_note(origin, destination, start_date, today=TODAY, travel_month=month)


@pytest.mark.parametrize("start", ["2026-12-01", "2026-12-02"])
def test_live_flights_are_valid_for_today_and_tomorrow(start):
    assert note(start) is None


@pytest.mark.parametrize("start", ["2026-12-03", "2026-12-20", "2027-01-15", "2027-12-31", "2028-03-01"])
def test_future_dates_get_a_note_not_flights(start):
    result = note(start)
    assert result.startswith(NO_FLIGHTS_PREFIX)
    assert start in result


def test_note_contains_real_search_links_for_the_exact_date():
    result = note("2027-01-15")
    assert "https://www.google.com/travel/flights?q=Flights%20from%20DEL%20to%20GOI%20on%202027-01-15" in result
    assert "https://www.skyscanner.co.in/transport/flights/del/goi/270115/" in result


def test_note_has_no_links_when_a_place_is_unknown():
    result = note("2027-01-15", destination="atlantis")
    assert result.startswith(NO_FLIGHTS_PREFIX)
    assert "http" not in result


def test_note_explains_the_limitation():
    assert "only covers flights from today until tomorrow" in note("2027-01-15")


def test_month_only_request_never_invents_a_day():
    """'January 2027' is a month, not a date: no flights, no made-up day, month-wide search links."""
    result = note(None, origin="Mumbai", destination="new york", month="2027-01")
    assert result.startswith(NO_FLIGHTS_PREFIX)
    assert "January 2027" in result and "you gave a month" in result
    assert "BOM -> JFK" in result
    assert "Flights%20from%20BOM%20to%20JFK%20in%20January%202027" in result
    assert "2027-01-01" not in result  # the bug: it used to pick 01 Jan


@pytest.mark.parametrize("month", ["2026-12", "2027-01", "2027-06", "2028-02"])
def test_any_month_gets_a_note_even_the_current_one(month):
    assert note(None, month=month).startswith(NO_FLIGHTS_PREFIX)


def test_no_date_and_no_month_gets_a_note_not_todays_flights():
    result = note(None)
    assert result.startswith(NO_FLIGHTS_PREFIX) and "no travel date was given" in result


def test_exact_date_wins_over_month():
    assert "15 Jan 2027" in note("2027-01-15", month="2027-01")


def test_search_links_format():
    links = flight_search_links("BOM", "DXB", "2027-02-09")
    assert len(links) == 2
    assert "BOM" in links[0] and "DXB" in links[0] and "2027-02-09" in links[0]
    assert links[1].endswith("/bom/dxb/270209/")


# ---------- route_schedule: which flights usually fly a route ----------
class _Reply:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def _row(airline, number, dep, arr, codeshared=None):
    return {"airline": {"name": airline}, "flight": {"iata": number, "codeshared": codeshared},
            "departure": {"scheduled": f"2026-12-02T{dep}:00+00:00"}, "arrival": {"scheduled": f"2026-12-02T{arr}:00+00:00"}}


@pytest.fixture
def live(monkeypatch):
    flight_tool._SCHEDULE_CACHE.clear()
    monkeypatch.setattr(flight_tool, "API_KEY", "test-key")
    calls = []

    class Live:
        reply = {"data": []}

    def fake_get(url, params=None, timeout=None):
        calls.append(params)
        if isinstance(Live.reply, Exception):
            raise Live.reply
        return _Reply(Live.reply)

    monkeypatch.setattr(flight_tool.requests, "get", fake_get)
    Live.calls = calls
    return Live


def test_route_schedule_lists_each_flight_once_earliest_first(live):
    live.reply = {"data": [_row("IndiGo", "6E357", "19:20", "21:50"), _row("Air India", "AI487", "07:40", "10:05"), _row("IndiGo", "6E357", "19:20", "21:50")]}
    assert flight_tool.route_schedule("DEL", "GOI") == [
        {"airline": "Air India", "number": "AI487", "departs": "07:40", "arrives": "10:05"},
        {"airline": "IndiGo", "number": "6E357", "departs": "19:20", "arrives": "21:50"},
    ]


def test_route_schedule_skips_codeshares(live):
    live.reply = {"data": [_row("IndiGo", "6E5341", "05:00", "07:30"), _row("Air France", "AF3789", "05:00", "07:30", codeshared={"airline_iata": "6e"})]}
    assert [f["number"] for f in flight_tool.route_schedule("DEL", "GOI")] == ["6E5341"]


def test_route_schedule_asks_for_the_route_and_caches(live):
    live.reply = {"data": [_row("IndiGo", "6E357", "19:20", "21:50")]}
    flight_tool.route_schedule("DEL", "GOI")
    flight_tool.route_schedule("DEL", "GOI")
    assert len(live.calls) == 1 and live.calls[0]["dep_iata"] == "DEL" and live.calls[0]["arr_iata"] == "GOI"


@pytest.mark.parametrize("reply", [{"error": {"code": "usage_limit_reached"}}, {"data": []}, {}, flight_tool.requests.exceptions.ConnectionError("down")])
def test_route_schedule_is_empty_when_nothing_can_be_fetched(live, reply):
    live.reply = reply
    assert flight_tool.route_schedule("DEL", "GOI") == []


def test_route_schedule_without_a_key_makes_no_request(live, monkeypatch):
    monkeypatch.setattr(flight_tool, "API_KEY", None)
    assert flight_tool.route_schedule("DEL", "GOI") == [] and live.calls == []
