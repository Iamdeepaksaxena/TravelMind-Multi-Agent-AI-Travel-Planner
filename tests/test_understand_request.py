"""Request understanding + refusal logic, with a fake LLM and fake geocoder (offline)."""
import json
from datetime import date

import pytest

from agent import validation
from agent.validation import PlannerUnavailable, RequestRejected, understand_request

TODAY = date(2026, 12, 1)


class FakeLLM:
    """Stands in for the Groq model; records whether it was called."""

    def __init__(self, reply=None, error=None):
        self.reply, self.error, self.calls = reply, error, 0

    def invoke(self, prompt):
        self.calls += 1
        if self.error:
            raise self.error
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return type("Reply", (), {"content": text})()


def parsed(**overrides):
    base = {
        "is_travel_request": True, "origin": "Delhi", "destination": "Goa",
        "destination_is_real": True, "start_date": None, "end_date": None,
        "start_month": None, "trip_days": None, "reason": "",
    }
    base.update(overrides)
    return base


@pytest.fixture
def geocoder(monkeypatch):
    """Fake geocoder: every place exists with full confidence unless listed in `missing`."""
    state = {"missing": set(), "confidence": 1.0, "asked": []}

    def fake_geocode(name):
        state["asked"].append(name)
        if name.lower() in state["missing"]:
            return None
        return {"place_id": "x", "rank": {"confidence": state["confidence"]}}

    monkeypatch.setattr(validation, "geocode", fake_geocode)
    return state


def run(llm, query="Plan a trip to Goa"):
    return understand_request(llm, query, TODAY)


def test_valid_request_returns_trip_details(geocoder):
    trip = run(FakeLLM(parsed(start_date="2026-12-20", end_date="2026-12-24")))
    assert trip == {
        "origin": "Delhi", "destination": "goa", "start_date": "2026-12-20", "end_date": "2026-12-24",
        "travel_month": None, "trip_days": 5,
        "route": {"origin": None, "destination": None},  # the fake geocoder has no coordinates
    }


def test_origin_is_optional(geocoder):
    assert run(FakeLLM(parsed(origin=None)))["origin"] is None


def test_json_wrapped_in_code_fences_is_accepted(geocoder):
    fenced = "```json\n" + json.dumps(parsed()) + "\n```"
    assert run(FakeLLM(fenced))["destination"] == "goa"


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_empty_requests_are_rejected_without_calling_the_llm(query, geocoder):
    llm = FakeLLM(parsed())
    with pytest.raises(RequestRejected):
        run(llm, query)
    assert llm.calls == 0


def test_overlong_requests_are_rejected(geocoder):
    llm = FakeLLM(parsed())
    with pytest.raises(RequestRejected, match="too long"):
        run(llm, "Goa " * 400)
    assert llm.calls == 0


@pytest.mark.parametrize("query", ["trip to Goa on 10 March 2026", "Paris yesterday", "fly 31 Feb 2027"])
def test_bad_dates_are_rejected_before_the_llm_runs(query, geocoder):
    llm = FakeLLM(parsed())
    with pytest.raises(RequestRejected):
        run(llm, query)
    assert llm.calls == 0


def test_non_travel_message_is_rejected_with_the_llm_reason(geocoder):
    llm = FakeLLM(parsed(is_travel_request=False, destination=None, reason="That is a coding question."))
    with pytest.raises(RequestRejected, match="coding question"):
        run(llm, "write a poem")


def test_missing_destination_is_rejected(geocoder):
    with pytest.raises(RequestRejected, match="destination"):
        run(FakeLLM(parsed(destination=None)))


@pytest.mark.parametrize("place", ["Atlantis", "Narnia", "Mars"])
def test_fictional_places_are_rejected(place, geocoder):
    with pytest.raises(RequestRejected, match="real travel destination"):
        run(FakeLLM(parsed(destination=place, destination_is_real=False)))


def test_unknown_place_is_rejected(geocoder):
    geocoder["missing"].add("xyzzyland")
    with pytest.raises(RequestRejected, match="Xyzzyland|xyzzyland"):
        run(FakeLLM(parsed(destination="Xyzzyland")))


@pytest.mark.parametrize("confidence", [0.0, 0.5, 0.65, 1.0])
def test_alias_and_confident_matches_are_accepted(confidence, geocoder):
    """Confidence 0 is an exact alias hit (Ooty = Udhagamandalam), so it is accepted."""
    geocoder["confidence"] = confidence
    assert run(FakeLLM(parsed(destination="Ooty")))["destination"] == "ooty"


@pytest.mark.parametrize("confidence", [0.1, 0.3, 0.49])
def test_weak_fuzzy_geocoder_matches_are_rejected(confidence, geocoder):
    """'Mars colony' -> 'Lumding Railway Colony' (0.3) is a guess, not a destination."""
    geocoder["confidence"] = confidence
    with pytest.raises(RequestRejected, match="couldn't find"):
        run(FakeLLM(parsed(destination="Mars colony")))


@pytest.mark.parametrize("origin, destination", [("Delhi", "Delhi"), ("delhi", "DELHI"), (" Goa ", "goa")])
def test_same_origin_and_destination_is_rejected(origin, destination, geocoder):
    with pytest.raises(RequestRejected, match="same place"):
        run(FakeLLM(parsed(origin=origin, destination=destination)))


def test_return_before_departure_is_rejected(geocoder):
    with pytest.raises(RequestRejected, match="before your departure"):
        run(FakeLLM(parsed(start_date="2027-01-10", end_date="2027-01-02")))


def test_llm_resolved_past_start_date_is_ignored_not_trusted(geocoder):
    """The regex check owns past-date detection; a wrongly resolved LLM date is dropped."""
    trip = run(FakeLLM(parsed(start_date="2026-03-01", end_date="2026-03-05")), "Bali next March")
    assert trip["start_date"] is None and trip["end_date"] is None


@pytest.mark.parametrize(
    "destination, first, stops",
    [
        ("Varanasi and Ayodhya", "varanasi", ["Varanasi", "Ayodhya"]),
        ("Bali, Indonesia", "bali", ["Bali", "Indonesia"]),
        ("Delhi & Agra", "delhi", ["Delhi", "Agra"]),
        ("Dubai then Abu Dhabi", "dubai", ["Dubai", "Abu Dhabi"]),
        ("Leh Ladakh", "leh ladakh", ["Leh Ladakh"]),
    ],
)
def test_multiple_stops_are_all_validated(destination, first, stops, geocoder):
    trip = run(FakeLLM(parsed(origin="Mumbai", destination=destination)))
    assert trip["destination"] == first
    assert geocoder["asked"] == stops + ["Mumbai"]  # every stop is checked first, then the origin (for the globe)


def test_one_unknown_stop_rejects_the_trip(geocoder):
    geocoder["missing"].add("ayodhyaa")
    with pytest.raises(RequestRejected, match="Ayodhyaa"):
        run(FakeLLM(parsed(destination="Varanasi and Ayodhyaa")))


@pytest.mark.parametrize("reply", ["not json at all", "[]", "", "{broken", '"just a string"'])
def test_unusable_llm_output_means_unavailable_not_a_wrong_refusal(reply, geocoder):
    with pytest.raises(PlannerUnavailable):
        run(FakeLLM(reply))


def test_llm_outage_means_unavailable_not_a_wrong_refusal(geocoder):
    with pytest.raises(PlannerUnavailable):
        run(FakeLLM(error=RuntimeError("rate limited")))


def test_rejection_and_unavailable_are_distinct_error_types():
    assert not issubclass(PlannerUnavailable, RequestRejected)
    assert not issubclass(RequestRejected, PlannerUnavailable)


# ---------- route coordinates for the 3D globe ----------
def test_route_has_coordinates_for_both_ends(monkeypatch):
    coords = {"mumbai": (19.05, 72.87), "new york city": (40.7127, -74.0060)}
    monkeypatch.setattr(
        validation, "geocode",
        lambda name: {"place_id": "x", "rank": {"confidence": 1.0}, "lat": coords[name.lower()][0], "lon": coords[name.lower()][1]},
    )
    trip = run(FakeLLM(parsed(origin="Mumbai", destination="New York City")))
    assert trip["route"] == {
        "origin": {"name": "Mumbai", "lat": 19.05, "lon": 72.87},
        "destination": {"name": "New York City", "lat": 40.7127, "lon": -74.006},
    }


def test_route_without_an_origin_still_has_a_destination(monkeypatch):
    monkeypatch.setattr(validation, "geocode", lambda name: {"place_id": "x", "rank": {"confidence": 1}, "lat": 15.3, "lon": 74.08})
    route = run(FakeLLM(parsed(origin=None, destination="goa")))["route"]
    assert route["origin"] is None
    assert route["destination"] == {"name": "Goa", "lat": 15.3, "lon": 74.08}  # lower-case names get title-cased


def test_unlocatable_origin_does_not_reject_the_trip(monkeypatch):
    def geocode(name):
        if name.lower() == "somewhere":
            raise RuntimeError("geocoder down")
        return {"place_id": "x", "rank": {"confidence": 1}, "lat": 1.0, "lon": 2.0}

    monkeypatch.setattr(validation, "geocode", geocode)
    route = run(FakeLLM(parsed(origin="Somewhere", destination="Goa")))["route"]
    assert route["origin"] is None and route["destination"]["lat"] == 1.0


def test_point_needs_real_coordinates():
    assert validation._point("Goa", None) is None
    assert validation._point("Goa", {"lat": None, "lon": 1}) is None
    assert validation._point(None, {"lat": 1, "lon": 1}) is None
    assert validation._point("Goa", {"lat": "15.3", "lon": "74.08"}) == {"name": "Goa", "lat": 15.3, "lon": 74.08}
