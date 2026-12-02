"""Outbound + return flights from the fare API (Travelpayouts mocked)."""
import pytest

from tools import fare_tool


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


def row(day, price, airline="6E", number="6676", stops=1, duration=375, time="12:30", frm="DEL", to="GOI"):
    """One ticket as the API returns it."""
    return {"departure_at": f"{day}T{time}:00+05:30", "price": price, "airline": airline, "flight_number": number,
            "transfers": stops, "duration": duration, "origin_airport": frm, "destination_airport": to}


@pytest.fixture(autouse=True)
def clean(monkeypatch):
    fare_tool._cache.clear()
    monkeypatch.setenv("TRAVELPAYOUTS_TOKEN", "test-token")
    monkeypatch.setattr(fare_tool.flight_tool, "route_schedule", lambda dep, arr: [])   # the route schedule has its own tests


@pytest.fixture
def api(monkeypatch):
    """Fake API. api.data maps (origin, destination, month) -> rows; api.calls records the requests."""
    calls = []

    class Api:
        data: dict = {}
        error = None

    def fake_get(url, params=None, headers=None, timeout=None):
        calls.append((url, params, headers))
        if Api.error:
            raise Api.error
        if url == fare_tool.AIRLINES_URL:
            return FakeResponse([{"code": "6E", "name": "IndiGo"}, {"code": "AI", "name": "Air India"}])
        rows = Api.data.get((params["origin"], params["destination"], params["departure_at"]))
        return FakeResponse({"success": True, "data": rows or []})

    monkeypatch.setattr(fare_tool.requests, "get", fake_get)
    Api.calls = calls
    return Api


def ticket_calls(api):
    return [c for c in api.calls if c[0] == fare_tool.TICKETS_URL]


# ---------- month_tickets ----------
def test_the_cheapest_flight_of_each_day_is_kept_with_all_its_details(api):
    api.data = {("DEL", "GOI", "2027-02"): [row("2027-02-05", 9000), row("2027-02-05", 7500, airline="AI", number="487", stops=0, duration=160, time="09:05")]}
    ticket = fare_tool.month_tickets("DEL", "GOI", "2027-02")["2027-02-05"]
    other = ticket.pop("same_day")
    assert ticket == {"date": "2027-02-05", "price": 7500, "airline": "AI", "flight_number": "487", "departs": "2027-02-05T09:05:00+05:30",
                      "stops": 0, "duration_min": 160, "from_airport": "DEL", "to_airport": "GOI"}
    assert [o["price"] for o in other] == [9000]


def test_other_flights_of_the_same_day_are_listed_with_time_stops_and_fare(api):
    api.data = {("DEL", "GOI", "2027-02"): [row("2027-02-05", 9000), row("2027-02-05", 7500, airline="AI", number="487", stops=0)]}
    text = fare_tool.same_day_text(fare_tool.month_tickets("DEL", "GOI", "2027-02")["2027-02-05"])
    assert "More flights on 2027-02-05" in text and "₹9,000" in text


def test_the_request_is_one_way_for_that_route_and_month_with_the_token_in_a_header(api):
    api.data = {("DEL", "GOI", "2027-02"): [row("2027-02-05", 9000)]}
    fare_tool.month_tickets("DEL", "GOI", "2027-02")
    _, params, headers = ticket_calls(api)[0]
    assert (params["origin"], params["destination"], params["departure_at"], params["one_way"], params["currency"]) == ("DEL", "GOI", "2027-02", "true", "inr")
    assert headers["X-Access-Token"] == "test-token" and "token" not in params


def test_other_months_and_junk_rows_are_ignored(api):
    api.data = {("DEL", "GOI", "2027-02"): [row("2027-03-01", 5000), row("2027-02-02", 8000), {"departure_at": "2027-02-03T10:00:00+05:30"}, row("2027-02-04", "cheap"), {}]}
    assert list(fare_tool.month_tickets("DEL", "GOI", "2027-02")) == ["2027-02-02"]


def test_a_repeat_lookup_comes_from_the_cache(api):
    api.data = {("DEL", "GOI", "2027-02"): [row("2027-02-05", 9000)]}
    fare_tool.month_tickets("DEL", "GOI", "2027-02")
    fare_tool.month_tickets("DEL", "GOI", "2027-02")
    assert len(ticket_calls(api)) == 1


def test_without_a_token_nothing_is_requested(api, monkeypatch):
    monkeypatch.delenv("TRAVELPAYOUTS_TOKEN")
    assert fare_tool.month_tickets("DEL", "GOI", "2027-02") == {} and api.calls == []


def test_network_errors_give_no_tickets(api):
    api.error = fare_tool.requests.exceptions.ConnectionError("down")
    assert fare_tool.month_tickets("DEL", "GOI", "2027-02") == {}


def test_an_unsuccessful_answer_gives_no_tickets(monkeypatch):
    monkeypatch.setattr(fare_tool.requests, "get", lambda *a, **k: FakeResponse({"success": False, "error": "bad token"}))
    assert fare_tool.month_tickets("DEL", "GOI", "2027-02") == {}


# ---------- names and formatting ----------
def test_airline_codes_become_names_and_unknown_codes_stay_as_codes(api):
    assert fare_tool.airline_name("6E") == "IndiGo" and fare_tool.airline_name("ZZ") == "ZZ"
    assert len([c for c in api.calls if c[0] == fare_tool.AIRLINES_URL]) == 1   # the list is fetched once


def test_airline_names_fall_back_to_the_code_when_the_list_is_unavailable(api):
    api.error = fare_tool.requests.exceptions.ConnectionError("down")
    assert fare_tool.airline_name("6E") == "6E"


@pytest.mark.parametrize("amount, text", [(50, "₹50"), (1000, "₹1,000"), (7724, "₹7,724"), (123456, "₹1,23,456"), (10000000, "₹1,00,00,000")])
def test_rupees_use_indian_grouping(amount, text):
    assert fare_tool.rupees(amount) == text


def test_a_leg_block_has_everything_the_traveller_needs(api):
    block = fare_tool.format_leg("Outbound", fare_tool.month_tickets("DEL", "GOI", "2027-02") or
                                 {"date": "2027-02-23", "price": 7724, "airline": "6E", "flight_number": "6676", "departs": "2027-02-23T12:30:00+05:30",
                                  "stops": 1, "duration_min": 375, "from_airport": "DEL", "to_airport": "GOI"})
    for line in ("Kind: leg", "Leg: Outbound", "Date: 2027-02-23", "Airline: IndiGo", "Flight: 6E 6676", "Departs: 12:30", "Stops: 1", "Duration: 375", "Fare: 7724"):
        assert line in block
    assert "From: Indira Gandhi International Airport (DEL)" in block and "(GOI)" in block   # full airport names, not just codes


# ---------- fare_plan ----------
def plan(**kw):
    args = dict(origin="Delhi", destination="goa", start_date=None, end_date=None, travel_month="2027-02", trip_days=5)
    args.update(kw)
    return fare_tool.fare_plan(**args)


def legs(result):
    """[(label, date, from code, to code)] of the leg cards in a plan."""
    out = []
    for entry in result["entries"]:
        if entry.startswith("Kind: leg"):
            f = dict(line.split(": ", 1) for line in entry.splitlines())
            out.append((f["Leg"], f["Date"], f["From"].split("(")[-1].rstrip(")"), f["To"].split("(")[-1].rstrip(")")))
    return out


def note(result):
    return result["entries"][-1]


@pytest.fixture
def february(api):
    api.data = {
        ("DEL", "GOI", "2027-02"): [row("2027-02-04", 7757), row("2027-02-10", 8000, airline="AI", number="487", stops=0, duration=160), row("2027-02-23", 7724)],
        ("GOI", "DEL", "2027-02"): [row("2027-02-08", 6500, frm="GOI", to="DEL"), row("2027-02-14", 7000, frm="GOI", to="DEL"), row("2027-02-27", 6900, frm="GOI", to="DEL")],
    }
    return api


def test_a_date_with_a_trip_length_gets_an_outbound_and_a_return_flight(february):
    result = plan(start_date="2027-02-10", travel_month=None)
    assert legs(result) == [("Outbound", "2027-02-10", "DEL", "GOI"), ("Return", "2027-02-14", "GOI", "DEL")]
    assert result["suggested_date"] is None
    assert "Outbound ₹8,000 + return ₹7,000 = about ₹15,000" in note(result)
    assert "cached" in note(result) and "where a stop is" in note(result)


def test_the_return_is_trip_days_minus_one_days_later(february):
    assert legs(plan(start_date="2027-02-04", travel_month=None, trip_days=5))[1][1] == "2027-02-08"


def test_an_end_date_sets_the_return_day_when_there_is_no_trip_length(february):
    result = plan(start_date="2027-02-10", end_date="2027-02-14", travel_month=None, trip_days=None)
    assert legs(result)[1][1] == "2027-02-14"


def test_a_date_without_a_flight_uses_the_nearest_day_and_suggests_it(february):
    result = plan(start_date="2027-02-09", travel_month=None, trip_days=None)
    assert legs(result)[0][1] == "2027-02-10" and result["suggested_date"] == "2027-02-10"
    assert "No flight with a fare was found for 2027-02-09; the nearest day with one is 2027-02-10" in note(result)


def test_the_nearest_return_day_is_used_when_the_exact_one_has_no_flight(february):
    result = plan(start_date="2027-02-04", travel_month=None, trip_days=6)      # wants a return on 02-09; nearest is 02-08
    assert legs(result)[1][1] == "2027-02-08"


def test_a_return_day_too_far_from_any_flight_is_left_out_and_says_so(february):
    result = plan(start_date="2027-02-10", travel_month=None, trip_days=11)     # wants 02-20; nothing within 3 days
    assert [leg[0] for leg in legs(result)] == ["Outbound"]
    assert "No return flight with a fare was found" in note(result)


def test_with_only_a_month_the_cheapest_outbound_plus_return_is_chosen(february):
    result = plan()
    # 02-23 is the cheapest outbound but its return (02-27 is within reach: 6900) works; 02-04 + 02-08 = 14257, 02-23 + 02-27 = 14624
    assert legs(result)[0][1] == "2027-02-04" and result["suggested_date"] == "2027-02-04"
    assert "The cheapest trip starts on 2027-02-04" in note(result) and "Flights were found on 3 days in February 2027" in note(result)


def test_a_cheap_outbound_without_a_return_loses_to_a_complete_trip(api):
    api.data = {
        ("DEL", "GOI", "2027-02"): [row("2027-02-01", 5000), row("2027-02-15", 9000)],
        ("GOI", "DEL", "2027-02"): [row("2027-02-19", 6000, frm="GOI", to="DEL")],
    }
    result = plan()
    assert legs(result)[0][1] == "2027-02-15" and legs(result)[1][1] == "2027-02-19"   # 02-01 has no return near 02-05


def test_without_a_trip_length_only_the_outbound_is_shown_and_it_asks_for_the_days(february):
    result = plan(trip_days=None)
    assert [leg[0] for leg in legs(result)] == ["Outbound"] and "how many days you stay" in note(result)


def test_a_trip_that_returns_in_the_next_month_looks_there_for_the_return(api):
    api.data = {
        ("DEL", "GOI", "2027-02"): [row("2027-02-26", 7000)],
        ("GOI", "DEL", "2027-03"): [row("2027-03-02", 6500, frm="GOI", to="DEL")],
    }
    assert legs(plan(start_date="2027-02-26", travel_month=None, trip_days=5))[1][1] == "2027-03-02"


def test_the_note_links_to_a_real_search_for_the_chosen_date(february):
    assert "google.com/travel/flights" in note(plan(start_date="2027-02-10", travel_month=None)) and "2027-02-10" in note(plan(start_date="2027-02-10", travel_month=None))


def test_no_tickets_means_no_plan(api):
    assert plan() is None


@pytest.mark.parametrize("kw", [dict(destination="atlantis"), dict(travel_month=None, start_date=None)])
def test_an_unknown_route_or_no_date_is_never_looked_up(api, kw):
    assert plan(**kw) is None and api.calls == []


def test_a_different_return_airport_is_pointed_out(api):
    api.data = {
        ("DEL", "GOI", "2027-02"): [row("2027-02-10", 8000, to="GOX")],
        ("GOI", "DEL", "2027-02"): [row("2027-02-14", 7000, frm="GOI", to="DEL")],
    }
    assert "you arrive at GOX but the return leaves from GOI" in note(plan(start_date="2027-02-10", travel_month=None))


def test_the_same_airport_both_ways_needs_no_warning(february):
    assert "Heads-up" not in note(plan(start_date="2027-02-10", travel_month=None))


# ---------- more flights on the same route ----------
def schedule(*items):
    return lambda dep, arr: [{"airline": a, "number": n, "departs": d, "arrives": r} for a, n, d, r in items if (dep, arr) in (("DEL", "GOI"), ("GOI", "DEL"))]


def test_other_flights_on_the_route_are_listed_without_the_featured_one(february, monkeypatch):
    monkeypatch.setattr(fare_tool.flight_tool, "route_schedule", schedule(("IndiGo", "6E2271", "18:50", "21:20"), ("Air India", "AI999", "07:40", "10:05"), ("IndiGo", "6E357", "19:20", "21:50")))
    text = note(plan(start_date="2027-02-10", travel_month=None, trip_days=None))
    assert "More flights on DEL → GOI" in text
    assert "- Air India AI999: departs 07:40, arrives 10:05" in text and "- IndiGo 6E357: departs 19:20, arrives 21:50" in text
    assert "usual daily schedule" in text and "fares not shown" in text


def test_the_featured_flight_is_not_repeated_in_the_list(february, monkeypatch):
    featured = fare_tool.month_tickets("DEL", "GOI", "2027-02")["2027-02-10"]
    number = f"{featured['airline']}{featured['flight_number']}"
    monkeypatch.setattr(fare_tool.flight_tool, "route_schedule", schedule(("Air India", number, "09:00", "11:30"), ("IndiGo", "6E357", "19:20", "21:50")))
    text = note(plan(start_date="2027-02-10", travel_month=None, trip_days=None))
    assert number not in text and "6E357" in text


def test_the_return_route_gets_its_own_list(february, monkeypatch):
    monkeypatch.setattr(fare_tool.flight_tool, "route_schedule", schedule(("IndiGo", "6E357", "19:20", "21:50")))
    text = note(plan(start_date="2027-02-10", travel_month=None))
    assert "More flights on DEL → GOI" in text and "More flights on GOI → DEL" in text


def test_at_most_five_other_flights_are_listed(february, monkeypatch):
    monkeypatch.setattr(fare_tool.flight_tool, "route_schedule", schedule(*[("IndiGo", f"6E{n}", f"{n % 24:02d}:00", "23:00") for n in range(100, 110)]))
    assert note(plan(start_date="2027-02-10", travel_month=None, trip_days=None)).count("- IndiGo 6E") == 5


def test_no_known_schedule_adds_no_list(february):
    assert "More flights" not in note(plan(start_date="2027-02-10", travel_month=None))
