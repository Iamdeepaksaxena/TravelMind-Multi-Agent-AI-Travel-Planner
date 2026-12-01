"""Month-only requests, trip length and calendar day labels (fake LLM, offline)."""
import json
from datetime import date

import pytest

from agent import validation
from agent.validation import day_labels, month_label, understand_request

TODAY = date(2026, 12, 1)


class FakeLLM:
    def __init__(self, reply):
        self.reply = reply

    def invoke(self, prompt):
        return type("Reply", (), {"content": json.dumps(self.reply)})()


def parsed(**overrides):
    base = {
        "is_travel_request": True, "origin": "Mumbai", "destination": "New York",
        "destination_is_real": True, "start_date": None, "end_date": None,
        "start_month": None, "trip_days": None, "reason": "",
    }
    base.update(overrides)
    return base


@pytest.fixture(autouse=True)
def geocoder(monkeypatch):
    monkeypatch.setattr(validation, "geocode", lambda name: {"place_id": "x", "rank": {"confidence": 1.0}})


def run(reply, query="trip to New York"):
    return understand_request(FakeLLM(reply), query, TODAY)


def test_month_only_keeps_the_month_and_never_invents_a_day():
    """'January 2027' must stay a month: no start_date (the old bug picked 1 Jan)."""
    trip = run(parsed(start_month="2027-01"), "Plan a trip for January 2027 from Mumbai to New York")
    assert trip["travel_month"] == "2027-01"
    assert trip["start_date"] is None and trip["end_date"] is None


def test_exact_date_wins_over_month():
    trip = run(parsed(start_date="2027-01-15", start_month="2027-01"))
    assert trip["start_date"] == "2027-01-15" and trip["travel_month"] is None


def test_past_month_from_the_llm_is_dropped():
    assert run(parsed(start_month="2026-03"))["travel_month"] is None


def test_current_month_is_kept():
    assert run(parsed(start_month="2026-12"))["travel_month"] == "2026-12"


@pytest.mark.parametrize("junk", ["2027-13", "January", "2027", "", None, "27-01", "2027-00"])
def test_malformed_month_is_ignored(junk):
    assert run(parsed(start_month=junk))["travel_month"] is None


@pytest.mark.parametrize(
    "days, expected",
    [(5, 5), ("7", 7), (1, 1), (60, 60), (0, None), (61, None), (-3, None), ("many", None), (None, None)],
)
def test_trip_days_are_sanity_checked(days, expected):
    assert run(parsed(trip_days=days))["trip_days"] == expected


def test_end_date_is_derived_from_trip_length():
    assert run(parsed(start_date="2027-01-15", trip_days=5))["end_date"] == "2027-01-19"


def test_trip_length_is_derived_from_start_and_end():
    assert run(parsed(start_date="2027-01-15", end_date="2027-01-20"))["trip_days"] == 6


def test_day_labels_are_real_calendar_days():
    assert day_labels("2027-01-15", 3) == [
        "Day 1 - Fri 15 Jan 2027", "Day 2 - Sat 16 Jan 2027", "Day 3 - Sun 17 Jan 2027",
    ]


def test_day_labels_cross_month_and_year():
    assert day_labels("2026-12-30", 4)[-1] == "Day 4 - Sat 02 Jan 2027"


@pytest.mark.parametrize("start, days", [(None, 3), ("2027-01-15", None), ("2027-01-15", 0), ("junk", 3)])
def test_no_day_labels_without_a_start_and_length(start, days):
    assert day_labels(start, days) == []


@pytest.mark.parametrize(
    "value, label",
    [("2027-01", "January 2027"), ("2028-12", "December 2028"), (None, None), ("bad", None)],
)
def test_month_label(value, label):
    assert month_label(value) == label
