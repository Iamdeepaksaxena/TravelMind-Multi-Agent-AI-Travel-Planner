"""Weather for a trip: current only for imminent trips, typical (historical) otherwise."""
from datetime import date

import pytest

from common.custom_exceptions import CustomException
from tools import weather_tool

TODAY = date(2026, 12, 1)


@pytest.mark.parametrize(
    "year, month, expected",
    [
        (2027, 1, [2026, 2025]),    # January 2026 is complete and in the past
        (2027, 12, [2025, 2024]),   # December 2026 is still in progress -> skipped
        (2027, 11, [2025, 2024]),   # Nov 2026 ended <7 days ago: the archive lags, so skip it
        (2028, 6, [2026, 2025]),    # June 2027 hasn't happened yet either
    ],
)
def test_last_full_years(year, month, expected):
    assert weather_tool._last_full_years(year, month, TODAY) == expected


@pytest.fixture
def archive(monkeypatch):
    """Fake Open-Meteo archive returning fixed daily values; records the requests."""
    calls = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"daily": {
                "temperature_2m_max": [10.0] * 31,
                "temperature_2m_min": [2.0] * 31,
                "precipitation_sum": [0.0, 5.0] + [0.0] * 29,
            }}

    def fake_get(url, params=None, timeout=None):
        calls.append(params)
        return Response()

    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: "40.71,-74.0")
    monkeypatch.setattr(weather_tool.requests, "get", fake_get)
    return calls


def test_typical_weather_is_labelled_and_averaged(archive):
    report = weather_tool.get_typical_weather("new york", 2027, 1, TODAY)
    assert report.startswith("Typical Weather (historical average, NOT a forecast)")
    assert "January (average of January 2025 and January 2026)" in report
    assert "Average daytime high: 10.0" in report and "Average night low: 2.0" in report
    assert "about 1 of 31" in report


def test_typical_weather_queries_past_years_for_the_same_month(archive):
    weather_tool.get_typical_weather("new york", 2027, 1, TODAY)
    assert sorted(call["start_date"] for call in archive) == ["2025-01-01", "2026-01-01"]
    assert {call["end_date"] for call in archive} == {"2025-01-31", "2026-01-31"}


def test_typical_weather_needs_a_locatable_place(monkeypatch):
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: city)  # lookup failed
    with pytest.raises(CustomException, match="Could not locate"):
        weather_tool.get_typical_weather("nowhere", 2027, 1, TODAY)


def test_typical_weather_reports_archive_failures(monkeypatch):
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: "1.0,2.0")

    def boom(*args, **kwargs):
        raise weather_tool.requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(weather_tool.requests, "get", boom)
    with pytest.raises(CustomException, match="Historical weather request failed"):
        weather_tool.get_typical_weather("x", 2027, 1, TODAY)


@pytest.fixture
def which(monkeypatch):
    """Records whether current or typical weather was chosen."""
    chosen = []
    monkeypatch.setattr(weather_tool, "get_weather", lambda city: chosen.append("current") or "CURRENT")
    monkeypatch.setattr(
        weather_tool, "get_typical_weather",
        lambda city, year, month, today=None: chosen.append(f"typical {year}-{month:02d}") or "TYPICAL",
    )
    return chosen


@pytest.mark.parametrize(
    "start, month, expected",
    [
        (None, None, "current"),                  # no date at all -> nothing better to show
        ("2026-12-02", None, "current"),          # tomorrow
        ("2026-12-03", None, "current"),          # still inside the 2-day window
        ("2026-12-04", None, "typical 2026-12"),  # beyond the window
        ("2027-01-15", None, "typical 2027-01"),
        (None, "2027-01", "typical 2027-01"),     # month only: typical for that month
        (None, "2026-12", "current"),             # this month has already started
        (None, "2028-07", "typical 2028-07"),
        ("2027-01-15", "2027-03", "typical 2027-01"),  # an exact date wins over a month
    ],
)
def test_weather_choice(start, month, expected, which):
    weather_tool.get_weather_for_trip("new york", start, month, TODAY)
    assert which == [expected]
