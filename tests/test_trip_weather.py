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
        weather_tool, "get_trip_forecast", lambda city, start, days=None: chosen.append(f"forecast {start}") or "FORECAST"
    )
    monkeypatch.setattr(
        weather_tool, "get_typical_weather",
        lambda city, year, month, today=None: chosen.append(f"typical {year}-{month:02d}") or "TYPICAL",
    )
    return chosen


@pytest.mark.parametrize(
    "start, month, expected",
    [
        (None, None, "current"),                  # no date at all -> nothing better to show
        ("2026-12-02", None, "forecast 2026-12-02"),  # tomorrow: a real forecast for that day
        ("2026-12-03", None, "forecast 2026-12-03"),  # still inside the 2-day window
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


FORECAST = {"forecast": {"forecastday": [
    {"date": f"2026-12-0{d}", "day": {"mintemp_c": 18.2, "maxtemp_c": 29.6, "condition": {"text": "Sunny"}, "daily_chance_of_rain": 10 * d}}
    for d in (1, 2, 3)
]}}


class _Reply:
    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


@pytest.fixture
def forecast_api(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: "15.3,74.0")
    monkeypatch.setattr(weather_tool.requests, "get", lambda *a, **k: _Reply(FORECAST))


def test_forecast_covers_only_the_trip_days(forecast_api):
    text = weather_tool.get_trip_forecast("goa", "2026-12-02", 2)
    assert text.startswith("Weather Forecast for your trip dates")
    assert "Place: Goa" in text
    assert "Wed 2 Dec 2026: 18 to 30 °C, Sunny, rain chance 20%" in text
    assert "Thu 3 Dec 2026" in text and "Tue 1 Dec 2026" not in text and "Later days" not in text


def test_a_trip_longer_than_the_forecast_says_the_rest_is_unknown(forecast_api):
    text = weather_tool.get_trip_forecast("goa", "2026-12-02", 6)
    assert "Thu 3 Dec 2026" in text
    assert "Later days: no forecast exists this far ahead (after 3 Dec)" in text


def test_dates_outside_the_forecast_are_an_error(forecast_api):
    with pytest.raises(CustomException, match="No forecast"):
        weather_tool.get_trip_forecast("goa", "2026-12-20", 3)


def test_forecast_api_errors_are_reported(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: city)
    monkeypatch.setattr(weather_tool.requests, "get", lambda *a, **k: _Reply({"error": {"message": "quota"}}))
    with pytest.raises(CustomException, match="quota"):
        weather_tool.get_trip_forecast("goa", "2026-12-02")


def test_a_failing_forecast_falls_back_to_the_current_weather(monkeypatch):
    def broken(*args, **kwargs):
        raise CustomException("down")

    monkeypatch.setattr(weather_tool, "get_trip_forecast", broken)
    monkeypatch.setattr(weather_tool, "get_weather", lambda city: "CURRENT")
    assert weather_tool.get_weather_for_trip("goa", "2026-12-02", None, TODAY) == "CURRENT"
