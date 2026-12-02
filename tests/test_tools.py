"""Weather, places and exception helpers (network mocked)."""
import pytest

from common.custom_exceptions import CustomException
from tools import maps_tool, weather_tool
from tools.flight_tool import is_indian_city


class FakeResponse:
    def __init__(self, payload, status=200):
        self.payload, self.status = payload, status

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status >= 400:
            raise weather_tool.requests.exceptions.HTTPError(str(self.status))


INDIA_DELHI = {"name": "Delhi", "region": "Delhi", "country": "India", "lat": 28.67, "lon": 77.22}
CANADA_DELHI = {"name": "Delhi", "region": "Ontario", "country": "Canada", "lat": 42.85, "lon": -80.5}


def search_returns(monkeypatch, by_query):
    """Fake WeatherAPI search: by_query maps the q parameter to a candidate list.

    Geoapify is switched off here so these tests exercise the WeatherAPI fallback."""
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "geocode", lambda city: None)
    monkeypatch.setattr(
        weather_tool.requests, "get",
        lambda url, params=None, timeout=None: FakeResponse(by_query.get(params["q"], [])),
    )


def test_delhi_resolves_to_india_not_canada(monkeypatch):
    search_returns(monkeypatch, {"Delhi": [CANADA_DELHI], "Delhi, India": [INDIA_DELHI]})
    assert weather_tool._resolve_location("Delhi") == "28.67,77.22"


def test_non_indian_city_never_gets_an_india_bias(monkeypatch):
    """The bug: 'New York City' was sent to a village in Bihar by an 'X, India' search."""
    nyc = {"name": "New York City", "country": "USA", "lat": 40.71, "lon": -74.0}
    bihar = {"name": "New York", "country": "India", "lat": 25.6, "lon": 85.12}
    asked = []

    def fake_get(url, params=None, timeout=None):
        asked.append(params["q"])
        return FakeResponse({"New York City": [nyc], "New York City, India": [bihar]}.get(params["q"], []))

    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "geocode", lambda city: None)
    monkeypatch.setattr(weather_tool.requests, "get", fake_get)
    assert weather_tool._resolve_location("New York City") == "40.71,-74.0"
    assert asked == ["New York City"]  # the India search was never made


@pytest.mark.parametrize("city, indian", [("delhi", True), ("Mumbai", True), ("goa", True), ("paris", False), ("new york city", False), ("xyzzy", False)])
def test_indian_city_detection(city, indian):
    assert is_indian_city(city) is indian


def test_falls_back_to_bare_name_search(monkeypatch):
    search_returns(monkeypatch, {"Tokyo": [{"name": "Tokyo", "country": "Japan", "lat": 35.68, "lon": 139.69}]})
    assert weather_tool._resolve_location("Tokyo") == "35.68,139.69"


def test_exact_name_match_beats_first_result(monkeypatch):
    first = {"name": "Parisian Town", "country": "USA", "lat": 1.0, "lon": 2.0}
    exact = {"name": "Paris", "country": "France", "lat": 48.85, "lon": 2.35}
    search_returns(monkeypatch, {"Paris": [first, exact]})
    assert weather_tool._resolve_location("Paris") == "48.85,2.35"


def test_geoapify_coordinates_are_preferred_and_match_the_hotel_search(monkeypatch):
    """Weather and hotels use the same geocoder, so they always describe the same place."""
    monkeypatch.setattr(weather_tool, "geocode", lambda city: {"lat": 15.3, "lon": 74.08})
    monkeypatch.setattr(weather_tool.requests, "get", lambda *a, **k: pytest.fail("WeatherAPI search must not be used"))
    assert weather_tool._resolve_location("goa") == "15.3,74.08"


def test_geoapify_failure_falls_back_to_weatherapi(monkeypatch):
    search_returns(monkeypatch, {"Tokyo": [{"name": "Tokyo", "country": "Japan", "lat": 35.68, "lon": 139.69}]})

    def broken(city):
        raise RuntimeError("geoapify down")

    monkeypatch.setattr(weather_tool, "geocode", broken)
    assert weather_tool._resolve_location("Tokyo") == "35.68,139.69"


def test_no_candidates_returns_the_raw_city(monkeypatch):
    search_returns(monkeypatch, {})
    assert weather_tool._resolve_location("Nowhereville") == "Nowhereville"


def test_search_failure_returns_the_raw_city(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")

    def boom(*args, **kwargs):
        raise weather_tool.requests.exceptions.ConnectionError("down")

    monkeypatch.setattr(weather_tool.requests, "get", boom)
    assert weather_tool._resolve_location("Goa") == "Goa"


def test_get_weather_requires_an_api_key(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", None)
    with pytest.raises(CustomException, match="WEATHER_API_KEY"):
        weather_tool.get_weather("Delhi")


def test_get_weather_formats_the_report(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: "28.67,77.22")
    payload = {
        "location": {"name": "Delhi", "country": "India", "localtime": "2026-12-01 10:00"},
        "current": {"temp_c": 24.5, "feelslike_c": 25.0, "condition": {"text": "Sunny"}, "humidity": 40,
                    "wind_kph": 8.0, "pressure_mb": 1015.0, "vis_km": 6.0, "uv": 4.0},
    }
    monkeypatch.setattr(weather_tool.requests, "get", lambda *a, **k: FakeResponse(payload))
    report = weather_tool.get_weather("Delhi")
    assert report.startswith("Current Weather (right now")
    for expected in ("City: Delhi", "Country: India", "Temperature: 24.5 °C", "Condition: Sunny", "Humidity: 40%"):
        assert expected in report


def test_get_weather_surfaces_the_api_error_message(monkeypatch):
    monkeypatch.setattr(weather_tool, "API_KEY", "test-key")
    monkeypatch.setattr(weather_tool, "_resolve_location", lambda city: city)
    monkeypatch.setattr(
        weather_tool.requests, "get",
        lambda *a, **k: FakeResponse({"error": {"message": "No matching location found."}}, status=400),
    )
    with pytest.raises(CustomException, match="No matching location"):
        weather_tool.get_weather("Zzzz")


def test_format_place_prefers_name_then_address():
    named = maps_tool._format_place(1, {"properties": {"name": "Hotel Taj", "formatted": "Mumbai", "categories": ["a", "b"]}})
    assert named.startswith("1. Hotel Taj") and "Address: Mumbai" in named and "Categories: a, b" in named
    unnamed = maps_tool._format_place(2, {"properties": {"address_line1": "12 Main St"}})
    assert unnamed.startswith("2. 12 Main St")
    assert maps_tool._format_place(3, {}).startswith("3. Unknown")


def test_search_places_requires_an_api_key(monkeypatch):
    monkeypatch.setattr(maps_tool, "API_KEY", None)
    with pytest.raises(CustomException, match="GEOAPIFY_API_KEY"):
        maps_tool.search_places("accommodation.hotel", "Goa")


def test_search_places_returns_nothing_for_unknown_city(monkeypatch):
    monkeypatch.setattr(maps_tool, "API_KEY", "test-key")
    monkeypatch.setattr(maps_tool, "geocode", lambda city: None)
    assert maps_tool.search_places("accommodation.hotel", "Xyzzyland") == []


def test_search_places_falls_back_to_a_circle_for_regions(monkeypatch):
    """A state like Goa has no usable boundary, so we search 20 km around its centre."""
    monkeypatch.setattr(maps_tool, "API_KEY", "test-key")
    monkeypatch.setattr(maps_tool, "geocode", lambda city: {"place_id": "p1", "lon": 74.0, "lat": 15.3})
    filters = []

    def fake_fetch(category, area_filter, limit):
        filters.append(area_filter)
        return [] if area_filter.startswith("place:") else [{"properties": {"name": "Beach Hut"}}]

    monkeypatch.setattr(maps_tool, "_fetch_places", fake_fetch)
    results = maps_tool.search_places("accommodation.hotel", "goa")
    assert filters == ["place:p1", "circle:74.0,15.3,20000"]
    assert results[0].startswith("1. Beach Hut")


def test_custom_exception_includes_cause():
    error = CustomException("Something failed", ValueError("bad value"))
    assert "Something failed" in str(error) and "bad value" in str(error)


def test_custom_exception_without_cause_is_just_the_message():
    assert str(CustomException("Plain message")) == "Plain message"


def test_custom_exception_records_where_it_was_raised():
    try:
        try:
            raise KeyError("inner")
        except KeyError as inner:
            raise CustomException("Wrapped", inner)
    except CustomException as outer:
        assert "File:" in str(outer) and "Line:" in str(outer)


def test_geocoder_adds_india_for_known_indian_cities_only(monkeypatch):
    """'delhi' alone finds a building in Aligarh; known Indian cities are searched with 'india'."""
    monkeypatch.setattr(maps_tool, "API_KEY", "test-key")
    asked = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"features": [{"properties": {"place_id": "p"}}]}

    monkeypatch.setattr(maps_tool.requests, "get", lambda url, params=None, timeout=None: asked.append(params["text"]) or Response())
    maps_tool.geocode("delhi")
    maps_tool.geocode("Paris")
    maps_tool.geocode("new york city")
    assert asked == ["delhi india", "Paris", "new york city"]


# ---------- hotel location + website ----------
def hotel(name="Hotel Taj", website=None, lat=15.3, lon=74.08, contact=None):
    return {"properties": {"name": name, "formatted": "1 Beach Road, Goa", "lat": lat, "lon": lon, "website": website,
                           "contact": contact or {}, "categories": ["accommodation.hotel"]}}


def test_a_hotel_block_has_its_location_for_the_map_button():
    text = maps_tool._format_place(1, hotel())
    assert "Location: 15.300000,74.080000" in text and "Website:" not in text
    assert text.index("Address:") < text.index("Location:") < text.index("Categories:")


def test_a_hotel_with_a_website_gets_a_website_line():
    assert "Website: https://taj.example" in maps_tool._format_place(1, hotel(website="https://taj.example"))


@pytest.mark.parametrize("given, shown", [("taj.example", "https://taj.example"), ("www.taj.example", "https://www.taj.example"),
                                          ("http://taj.example", "http://taj.example"), ("  HTTPS://Taj.Example ", "HTTPS://Taj.Example")])
def test_websites_are_made_into_full_urls(given, shown):
    assert f"Website: {shown}" in maps_tool._format_place(1, hotel(website=given))


def test_the_website_can_come_from_the_contact_details():
    assert "Website: https://c.example" in maps_tool._format_place(1, hotel(contact={"website": "https://c.example"}))


@pytest.mark.parametrize("empty", [None, "", "   "])
def test_an_empty_website_adds_no_line(empty):
    assert "Website:" not in maps_tool._format_place(1, hotel(website=empty))


def test_a_hotel_without_coordinates_has_no_location_line():
    assert "Location:" not in maps_tool._format_place(1, hotel(lat=None, lon=None))


def test_hotels_with_a_name_and_a_website_come_first(monkeypatch):
    monkeypatch.setattr(maps_tool, "API_KEY", "test-key")
    monkeypatch.setattr(maps_tool, "geocode", lambda city: {"place_id": "p1", "lon": 74.0, "lat": 15.3})
    asked = []
    rows = [hotel("A"), hotel(None), hotel("B", website="b.example"), hotel("C"), hotel("D", website="d.example"), hotel("E")]
    monkeypatch.setattr(maps_tool, "_fetch_places", lambda category, area, limit: asked.append(limit) or rows)
    names = [block.split("\n")[0] for block in maps_tool.search_places("accommodation.hotel", "goa", limit=3)]
    assert names == ["1. B", "2. D", "3. A"] and asked == [12]    # asks for 4x, keeps the best 3 in their original order
