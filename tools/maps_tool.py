"""Place search (hotels, restaurants, museums...) using the Geoapify API."""
import os

import requests
from dotenv import load_dotenv

from common.custom_exceptions import CustomException
from common.logger import get_logger
from tools.flight_tool import is_indian_city

logger = get_logger(__name__)

load_dotenv()

API_KEY = os.getenv("GEOAPIFY_API_KEY")
GEOCODE_URL = "https://api.geoapify.com/v1/geocode/search"
PLACES_URL = "https://api.geoapify.com/v2/places"
DEFAULT_CITY = "Delhi"
REQUEST_TIMEOUT = 20
NEARBY_RADIUS_M = 20_000


def geocode(city: str) -> dict | None:
    """Return Geoapify's best match (place_id, lon, lat) for a city/region name."""
    try:
        response = requests.get(
            GEOCODE_URL,
            # "delhi" alone matches a building in Aligarh; "delhi india" finds the city.
            params={"text": f"{city} india" if is_indian_city(city) else city, "limit": 1, "apiKey": API_KEY},
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        features = response.json().get("features", [])
    except requests.exceptions.RequestException as e:
        logger.exception("Geoapify geocoding failed.")
        raise CustomException("Failed to geocode location.", e)

    if not features:
        logger.warning(f"No location found for: {city}")
        return None
    return features[0]["properties"]


def _fetch_places(category: str, area_filter: str, limit: int) -> list[dict]:
    """Query Geoapify Places with an area filter (place:<id> or circle:...)."""
    try:
        response = requests.get(
            PLACES_URL,
            params={
                "categories": category,
                "filter": area_filter,
                "limit": limit,
                "lang": "en",
                "apiKey": API_KEY,
            },
            timeout=REQUEST_TIMEOUT,
        )
        response.raise_for_status()
        return response.json().get("features", [])
    except requests.exceptions.RequestException as e:
        logger.exception("Geoapify request failed.")
        raise CustomException("Geoapify request failed.", e)


FETCH_FACTOR = 4  # ask for this many times `limit`, then keep the best-documented places


def _website(prop: dict) -> str | None:
    """The place's website as a full http(s) URL, or None."""
    url = str(prop.get("website") or (prop.get("contact") or {}).get("website") or "").strip()
    if not url:
        return None
    return url if url.lower().startswith(("http://", "https://")) else "https://" + url.lstrip("/")


def _completeness(place: dict) -> tuple[int, int]:
    """Sort key: places with a name first, then places with a website (the sort is stable)."""
    prop = place.get("properties", {})
    return (0 if prop.get("name") else 1, 0 if _website(prop) else 1)


def _format_place(index: int, place: dict) -> str:
    """Render one Geoapify feature as the text block the UI parses.

    Lines: name, Address, Location (lat,lon, for a map link), Website (only if the place has one), Categories.
    """
    prop = place.get("properties", {})
    name = prop.get("name") or prop.get("address_line1") or "Unknown"
    lines = [f"{index}. {name}", f"Address: {prop.get('formatted', 'Unknown')}"]
    if prop.get("lat") is not None and prop.get("lon") is not None:
        lines.append(f"Location: {float(prop['lat']):.6f},{float(prop['lon']):.6f}")
    if website := _website(prop):
        lines.append(f"Website: {website}")
    lines.append(f"Categories: {', '.join(prop.get('categories', []))}")
    return "\n\n".join(lines)


def search_places(category: str, city: str = DEFAULT_CITY, limit: int = 5) -> list[str]:
    """Return up to `limit` formatted places of a Geoapify category in a city.

    Example categories: "accommodation.hotel", "catering.restaurant".
    Searches inside the matched area first, then within 20 km of its centre
    (states/regions like "Goa" have no usable boundary). Returns [] when
    nothing is found; raises CustomException on a missing key or request failure.
    """
    if not API_KEY:
        raise CustomException("Geoapify API key not found. Please add GEOAPIFY_API_KEY to your .env file.")

    logger.info(f"Searching places | category={category} | city={city} | limit={limit}")
    location = geocode(city)
    if location is None:
        return []

    wanted = limit * FETCH_FACTOR
    places = _fetch_places(category, f"place:{location['place_id']}", wanted)
    if not places:
        places = _fetch_places(category, f"circle:{location['lon']},{location['lat']},{NEARBY_RADIUS_M}", wanted)

    if not places:
        logger.warning(f"No places found in {city}")
    places = sorted(places, key=_completeness)[:limit]
    return [_format_place(i, place) for i, place in enumerate(places, 1)]
