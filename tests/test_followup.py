"""Chat follow-ups: change the trip, ask about it, or be refused (fake LLM, offline)."""
import json
from datetime import date

import pytest

from agent import validation
from agent.validation import (
    PlannerUnavailable,
    RequestRejected,
    merge_followup,
    understand_followup,
)

TODAY = date(2026, 12, 1)

# The trip saved in the chat before the follow-up: January 2027, Mumbai -> New York City.
PREVIOUS = {
    "origin": "Mumbai", "destination": "new york city",
    "start_date": None, "end_date": None, "travel_month": "2027-01", "trip_days": None,
}
PREVIOUS_WITH_DATES = {
    "origin": "Mumbai", "destination": "new york city",
    "start_date": "2027-01-15", "end_date": "2027-01-19", "travel_month": None, "trip_days": 5,
}


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.prompts = reply, []

    def invoke(self, prompt):
        self.prompts.append(prompt)
        text = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
        return type("Reply", (), {"content": text})()


def parsed(**overrides):
    base = {
        "intent": "change_trip", "origin": None, "destination": None, "destination_is_real": True,
        "start_date": None, "end_date": None, "start_month": None, "trip_days": None, "reason": "",
    }
    base.update(overrides)
    return base


@pytest.fixture(autouse=True)
def geocoder(monkeypatch):
    asked = []

    def fake_geocode(name):
        asked.append(name)
        if name.lower() == "xyzzyland":
            return None
        return {"place_id": "x", "rank": {"confidence": 1.0}, "lat": 10.0, "lon": 20.0}

    monkeypatch.setattr(validation, "geocode", fake_geocode)
    return asked


def follow(reply, message="change it", previous=PREVIOUS):
    return understand_followup(FakeLLM(reply), message, previous, TODAY)


# ---------- merge_followup (pure) ----------
def test_a_new_exact_date_replaces_the_month():
    fields = merge_followup(PREVIOUS, parsed(start_date="2027-01-25"))
    assert fields["start_date"] == "2027-01-25" and fields["start_month"] is None
    assert fields["origin"] == "Mumbai" and fields["destination"] == "new york city"  # untouched


def test_a_new_month_replaces_exact_dates():
    fields = merge_followup(PREVIOUS_WITH_DATES, parsed(start_month="2027-02"))
    assert fields["start_month"] == "2027-02"
    assert fields["start_date"] is None and fields["end_date"] is None


def test_a_new_trip_length_recomputes_the_return_date():
    fields = merge_followup(PREVIOUS_WITH_DATES, parsed(trip_days=7))
    assert fields["trip_days"] == 7 and fields["end_date"] is None and fields["start_date"] == "2027-01-15"


def test_a_new_start_date_clears_the_old_return_date():
    assert merge_followup(PREVIOUS_WITH_DATES, parsed(start_date="2027-02-01"))["end_date"] is None


def test_an_explicit_new_return_date_is_kept():
    fields = merge_followup(PREVIOUS_WITH_DATES, parsed(start_date="2027-02-01", end_date="2027-02-06"))
    assert fields["start_date"] == "2027-02-01" and fields["end_date"] == "2027-02-06"


@pytest.mark.parametrize("empty", [None, "", "null"])
def test_empty_values_never_overwrite_the_saved_trip(empty):
    fields = merge_followup(PREVIOUS_WITH_DATES, parsed(origin=empty, destination=empty, trip_days=empty))
    assert fields["origin"] == "Mumbai" and fields["destination"] == "new york city" and fields["trip_days"] == 5


def test_origin_and_destination_can_change_independently():
    assert merge_followup(PREVIOUS, parsed(origin="Delhi"))["destination"] == "new york city"
    assert merge_followup(PREVIOUS, parsed(destination="Paris"))["origin"] == "Mumbai"


# ---------- understand_followup ----------
def test_a_question_is_answered_from_the_saved_plan_without_replanning():
    assert follow(parsed(intent="question"), "Is the hotel near the subway?") == {"intent": "answer"}


def test_changing_the_date_replans_the_same_trip():
    outcome = follow(parsed(start_date="2027-01-25", trip_days=5), "make it 25 January for 5 days")
    trip = outcome["trip"]
    assert outcome["intent"] == "replan" and outcome["is_new_trip"] is False
    assert trip["start_date"] == "2027-01-25" and trip["end_date"] == "2027-01-29" and trip["travel_month"] is None
    assert trip["origin"] == "Mumbai" and trip["destination"] == "new york city"  # the rest is carried over


def test_a_preference_change_replans_with_no_field_changes():
    """"Make it cheaper" changes no date or place; the trip is planned again with the new wish."""
    outcome = follow(parsed(), "make it cheaper")
    assert outcome["intent"] == "replan" and outcome["trip"]["travel_month"] == "2027-01"


def test_changing_the_month_keeps_the_route():
    trip = follow(parsed(start_month="2027-03"), "what about March?")["trip"]
    assert trip["travel_month"] == "2027-03" and trip["destination"] == "new york city"


def test_a_completely_new_trip_replaces_the_old_one():
    outcome = follow(parsed(intent="new_trip", origin="Delhi", destination="Goa", start_month="2027-02"), "now plan Goa")
    assert outcome["is_new_trip"] is True
    assert outcome["trip"]["destination"] == "goa" and outcome["trip"]["origin"] == "Delhi"


def test_a_new_trip_does_not_inherit_the_old_origin():
    trip = follow(parsed(intent="new_trip", destination="Goa"), "plan Goa instead")["trip"]
    assert trip["origin"] is None


def test_unrelated_messages_are_refused_with_the_reason():
    with pytest.raises(RequestRejected, match="only help with travel"):
        follow(parsed(intent="unrelated", reason="I can only help with travel."), "write me a poem")


def test_unrelated_without_a_reason_still_gets_a_clear_refusal():
    with pytest.raises(RequestRejected, match="this trip"):
        follow(parsed(intent="unrelated"), "hello")


@pytest.mark.parametrize("message", ["change it to 10 March 2026", "make it yesterday", "go on 31 Feb 2027"])
def test_past_or_impossible_dates_are_refused_before_the_llm_runs(message):
    llm = FakeLLM(parsed(start_date="2027-01-25"))
    with pytest.raises(RequestRejected):
        understand_followup(llm, message, PREVIOUS, TODAY)
    assert llm.prompts == []


def test_a_fictional_destination_is_refused():
    with pytest.raises(RequestRejected, match="real travel destination"):
        follow(parsed(destination="Atlantis", destination_is_real=False), "go to Atlantis instead")


def test_an_unknown_new_destination_is_refused():
    with pytest.raises(RequestRejected, match="couldn't find a place"):
        follow(parsed(destination="Xyzzyland"), "go to Xyzzyland")


def test_new_origin_equal_to_the_destination_is_refused():
    with pytest.raises(RequestRejected, match="same place"):
        follow(parsed(origin="New York City"), "start from New York City")


def test_return_before_departure_is_refused():
    with pytest.raises(RequestRejected, match="before your departure"):
        follow(parsed(start_date="2027-02-10", end_date="2027-02-01"), "leave 10 Feb return 1 Feb")


@pytest.mark.parametrize("junk", ["not json", "[]", "", "{broken"])
def test_unusable_llm_output_is_unavailable_not_a_guess(junk):
    with pytest.raises(PlannerUnavailable):
        follow(junk)


def test_the_prompt_includes_the_saved_trip_and_todays_date():
    llm = FakeLLM(parsed(intent="question"))
    understand_followup(llm, "how cold is it?", PREVIOUS, TODAY)
    assert "2026-12-01" in llm.prompts[0] and "new york city" in llm.prompts[0] and "how cold is it?" in llm.prompts[0]


def test_empty_message_is_refused():
    with pytest.raises(RequestRejected):
        follow(parsed(), message="   ")
