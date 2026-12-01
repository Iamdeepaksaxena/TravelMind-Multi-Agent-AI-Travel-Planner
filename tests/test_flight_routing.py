"""Place-name -> airport resolution and route parsing (offline: bundled airport data only)."""
import pytest

from tools.flight_tool import (
    clean_text,
    country_name_to_code,
    format_flight,
    parse_route,
    resolve_location_to_iata,
)

LOCATIONS = [
    ("goa", "GOI"),            # Goa, India - not GOA (Genoa)
    ("Goa", "GOI"),
    ("del", "DEL"),
    ("DEL", "DEL"),
    ("tokyo", "NRT"),
    ("japan", "NRT"),
    ("usa", "JFK"),            # country alias beats the USA airport code
    ("uae", "DXB"),
    ("dubai", "DXB"),
    ("new york", "JFK"),
    ("new york city", "JFK"),
    ("nyc", "JFK"),
    ("bali", "DPS"),
    ("kerala", "COK"),
    ("ladakh", "IXL"),
    ("manali", "KUU"),
    ("shimla", "SLV"),
    ("paris", "CDG"),
    ("london", "LHR"),
    ("sydney", "SYD"),
    ("cape town", "CPT"),
    ("maldives", "MLE"),
    ("vietnam", "SGN"),
    ("india", "DEL"),
    ("bangladesh", "DAC"),
    ("Mumbai", "BOM"),
    ("Bengaluru", "BLR"),
    ("Kolkata", "CCU"),
    ("Kathmandu", "KTM"),
]

UNKNOWN_LOCATIONS = ["xyzzy", "atlantis", "narnia", "qwertyuiop", "zzzzzz", "", "   "]

ROUTES = [
    ("flights from Delhi to Goa", ("DEL", "GOI")),
    ("from DEL to BOM", ("DEL", "BOM")),
    ("Japan trip from Bangladesh", ("DAC", "NRT")),
    ("flights from Mumbai to Dubai", ("BOM", "DXB")),
    ("from Kolkata to Kathmandu", ("CCU", "KTM")),
    ("flights to Tokyo", (None, "NRT")),
    ("flights from Chennai", ("MAA", None)),
    ("Paris", ("DEL", "CDG")),  # single place -> default origin
    ("all flights worldwide", (None, None)),
    ("from bangalore to singapore", ("BLR", "SIN")),
    ("from Hyderabad to Bangkok", ("HYD", "BKK")),
    ("from Delhi to London", ("DEL", "LHR")),
    ("from Pune to Goa", ("PNQ", "GOI")),
    ("from Lucknow to Varanasi", ("LKO", "VNS")),
    ("from Delhi to New York", ("DEL", "JFK")),
    ("from Ahmedabad to Udaipur", ("AMD", "UDR")),
    ("from Chandigarh to Leh", ("IXC", "IXL")),
    ("from Mumbai to Istanbul", ("BOM", "IST")),
    ("DEL to BKK", ("DEL", "BKK")),
    ("random text", (None, None)),
    ("flights from Delhi to Goa under 30000", ("DEL", "GOI")),
]


@pytest.mark.parametrize("name, iata", LOCATIONS)
def test_resolves_known_places(name, iata):
    assert resolve_location_to_iata(name) == iata


@pytest.mark.parametrize("name", UNKNOWN_LOCATIONS)
def test_unknown_places_resolve_to_nothing(name):
    """Garbage must never be mapped to a random airport."""
    assert resolve_location_to_iata(name) is None


@pytest.mark.parametrize("query, route", ROUTES)
def test_parse_route(query, route):
    assert parse_route(query) == route


@pytest.mark.parametrize(
    "raw, cleaned",
    [
        ("Flights from Delhi!!", "from delhi"),
        ("plan 5 days trip hotel", "5"),
        ("  UK  ", "uk"),
        ("Goa, India.", "goa india"),
    ],
)
def test_clean_text(raw, cleaned):
    assert clean_text(raw) == cleaned


@pytest.mark.parametrize(
    "text, code",
    [("usa", "US"), ("India", "IN"), ("uk", "GB"), ("germany", "DE"), ("atlantis", None)],
)
def test_country_name_to_code(text, code):
    assert country_name_to_code(text) == code


def test_format_flight_renders_all_fields():
    text = format_flight({
        "airline": {"name": "Emirates"},
        "flight": {"iata": "EK515"},
        "flight_status": "scheduled",
        "departure": {"airport": "Indira Gandhi", "iata": "DEL", "terminal": "3", "gate": "9",
                      "scheduled": "2026-12-01T21:30:00+00:00", "delay": 0},
        "arrival": {"airport": "Dubai", "iata": "DXB", "scheduled": "2026-12-01T23:59:00+00:00"},
    })
    for expected in ("Airline: Emirates", "Flight: EK515", "Status: scheduled", "- IATA: DEL",
                     "- Terminal: 3", "- Delay: 0 minutes", "- IATA: DXB", "- Gate: N/A"):
        assert expected in text


def test_format_flight_handles_missing_data():
    text = format_flight({})
    assert "Unknown airline" in text and "Unknown flight number" in text
    assert "- Delay: N/A" in text
