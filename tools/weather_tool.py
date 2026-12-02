"""Weather for a trip: a real forecast for the next few days, typical (historical) weather for later dates."""
import calendar
import os
from datetime import date, timedelta

import requests
from dotenv import load_dotenv

from common.custom_exceptions import CustomException
from common.logger import get_logger
from tools.flight_tool import is_indian_city
from tools.maps_tool import geocode

logger = get_logger(__name__)

load_dotenv()

API_KEY = os.getenv("WEATHER_API_KEY")
BASE_URL = "https://api.weatherapi.com/v1/current.json"
FORECAST_URL = "https://api.weatherapi.com/v1/forecast.json"
SEARCH_URL = "https://api.weatherapi.com/v1/search.json"
REQUEST_TIMEOUT = 20


def _search_locations(query: str) -> list[dict]:
    """WeatherAPI location search; [] if the call fails."""
    try:
        response = requests.get(SEARCH_URL, params={"key": API_KEY, "q": query}, timeout=REQUEST_TIMEOUT)
        response.raise_for_status()
        found = response.json()
    except (requests.exceptions.RequestException, ValueError):
        logger.warning(f"Location search failed for '{query}'.")
        return []
    return found if isinstance(found, list) else []


def _geoapify_coordinates(city: str) -> str | None:
    """"lat,lon" from the same geocoder the hotel search uses, so weather and hotels
    always describe the same place. None if it can't be resolved."""
    try:
        place = geocode(city)
    except Exception:
        return None
    if place and place.get("lat") is not None and place.get("lon") is not None:
        return f"{place['lat']},{place['lon']}"
    return None


def _resolve_location(city: str) -> str:
    """Turn a place name into an unambiguous "lat,lon" query.

    Uses Geoapify first (consistent with the hotel search, and correct for regions
    like Goa, Bali or Kerala). If that fails, falls back to WeatherAPI's search below.

    WeatherAPI's own fuzzy matching can pick a same-named place elsewhere
    ("Delhi" -> Delhi, Ontario). We search the bare name and choose the best
    candidate ourselves: an exact name match, else the first result.
    Only for cities we know are Indian do we also search "<city>, India" and
    prefer Indian matches. Doing that for every name would send "New York City"
    to a village in Bihar.
    Falls back to the raw city string if every search fails.
    """
    coordinates = _geoapify_coordinates(city)
    if coordinates:
        logger.info(f"Resolved '{city}' -> {coordinates} (Geoapify)")
        return coordinates

    candidates = _search_locations(city)
    if is_indian_city(city):
        candidates += _search_locations(f"{city}, India")
        indian = [c for c in candidates if c.get("country") == "India"]
        candidates = indian or candidates

    if not candidates:
        return city

    wanted = city.strip().lower()
    exact = [c for c in candidates if str(c.get("name", "")).strip().lower() == wanted]
    best = (exact or candidates)[0]

    lat, lon = best.get("lat"), best.get("lon")
    if lat is None or lon is None:
        return city

    logger.info(f"Resolved '{city}' -> {best.get('name')}, {best.get('country')} ({lat},{lon})")
    return f"{lat},{lon}"


def get_weather(city: str) -> str:
    """Return a formatted current-weather report for a city.

    Raises CustomException on a missing key, API error or network failure.
    """
    if not API_KEY:
        raise CustomException("Weather API key not found. Please add WEATHER_API_KEY to your .env file.")

    logger.info(f"Fetching weather for: {city}")
    try:
        response = requests.get(
            BASE_URL,
            params={"key": API_KEY, "q": _resolve_location(city), "aqi": "yes"},
            timeout=REQUEST_TIMEOUT,
        )
        data = response.json()
    except requests.exceptions.RequestException as e:
        logger.exception("Weather API request failed.")
        raise CustomException("Weather API request failed.", e)
    except ValueError as e:
        raise CustomException("Weather API returned invalid JSON.", e)

    # WeatherAPI sends its error message in the JSON body of 4xx responses.
    if "error" in data:
        raise CustomException(data["error"]["message"])
    response.raise_for_status()

    location, current = data["location"], data["current"]
    return f"""
Current Weather (right now, not for your trip dates)

City: {city.strip().title()}
Country: {location['country']}

Temperature: {current['temp_c']} °C
Feels Like: {current['feelslike_c']} °C
Condition: {current['condition']['text']}

Humidity: {current['humidity']}%
Wind Speed: {current['wind_kph']} km/h
Pressure: {current['pressure_mb']} mb
Visibility: {current['vis_km']} km
UV Index: {current['uv']}

Local Time: {location['localtime']}
""".strip()


def get_trip_forecast(city: str, start_date: str, trip_days: int | None = None) -> str:
    """Day-by-day forecast for the trip days that fall inside the forecast window (today + 2 days).

    Raises CustomException on a missing key, API error or network failure.
    """
    if not API_KEY:
        raise CustomException("Weather API key not found. Please add WEATHER_API_KEY to your .env file.")
    try:
        response = requests.get(
            FORECAST_URL,
            params={"key": API_KEY, "q": _resolve_location(city), "days": FORECAST_DAYS, "aqi": "no", "alerts": "no"},
            timeout=REQUEST_TIMEOUT,
        )
        data = response.json()
    except requests.exceptions.RequestException as e:
        logger.exception("Weather forecast request failed.")
        raise CustomException("Weather forecast request failed.", e)
    except ValueError as e:
        raise CustomException("Weather forecast returned invalid JSON.", e)
    if "error" in data:
        raise CustomException(data["error"]["message"])

    first = date.fromisoformat(start_date)
    last = first + timedelta(days=(trip_days or FORECAST_DAYS) - 1)
    rows = []
    for item in data["forecast"]["forecastday"]:
        day = date.fromisoformat(item["date"])
        if first <= day <= last:
            info = item["day"]
            rows.append(
                f"{day.strftime('%a')} {day.day} {day.strftime('%b %Y')}: "
                f"{info['mintemp_c']:.0f} to {info['maxtemp_c']:.0f} °C, {info['condition']['text']}, "
                f"rain chance {info['daily_chance_of_rain']}%"
            )
    if not rows:
        raise CustomException("No forecast is available for these dates yet.")
    covered = date.fromisoformat(data["forecast"]["forecastday"][-1]["date"])
    note = ""
    if last > covered:
        note = f"\nLater days: no forecast exists this far ahead (after {covered.day} {covered.strftime('%b')}); do not guess them."
    return (
        "Weather Forecast for your trip dates\n\n"
        f"Place: {city.strip().title()}\n" + "\n".join(rows) + note
    )


# =========================
# Weather for a trip date / month (typical climate, never a fake forecast)
# =========================
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"  # free, no API key
CLIMATE_YEARS = 2          # how many past years to average
WET_DAY_MM = 1.0           # a day with at least this much rain/snow counts as wet
LIVE_WEATHER_DAYS = 2      # trips starting within this many days get a real forecast
FORECAST_DAYS = LIVE_WEATHER_DAYS + 1  # WeatherAPI's free plan forecasts today + 2 days


def _last_full_years(year: int, month: int, today: date, count: int = CLIMATE_YEARS) -> list[int]:
    """The most recent years before `year` whose `month` is completely in the past."""
    years, candidate = [], year - 1
    while len(years) < count and candidate > year - 10:
        month_end = date(candidate, month, calendar.monthrange(candidate, month)[1])
        if month_end < today - timedelta(days=7):  # the archive lags a few days behind
            years.append(candidate)
        candidate -= 1
    return years


def get_typical_weather(city: str, year: int, month: int, today: date | None = None) -> str:
    """Historical average weather for `city` in the given month (a climate summary, NOT a forecast).

    Averages the same month over the last full years from Open-Meteo's archive.
    Raises CustomException if the place can't be located or the data can't be fetched.
    """
    today = today or date.today()
    try:
        lat, lon = (float(part) for part in _resolve_location(city).split(","))
    except ValueError:
        raise CustomException(f"Could not locate '{city}' to look up its typical weather.")

    years = _last_full_years(year, month, today)
    highs, lows, wet_days = [], [], 0
    for past_year in years:
        last_day = calendar.monthrange(past_year, month)[1]
        try:
            response = requests.get(
                ARCHIVE_URL,
                params={
                    "latitude": lat, "longitude": lon, "timezone": "auto",
                    "start_date": f"{past_year}-{month:02d}-01",
                    "end_date": f"{past_year}-{month:02d}-{last_day:02d}",
                    "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum",
                },
                timeout=REQUEST_TIMEOUT,
            )
            response.raise_for_status()
            daily = response.json()["daily"]
        except (requests.exceptions.RequestException, ValueError, KeyError) as e:
            logger.exception("Historical weather request failed.")
            raise CustomException("Historical weather request failed.", e)

        highs += [t for t in daily["temperature_2m_max"] if t is not None]
        lows += [t for t in daily["temperature_2m_min"] if t is not None]
        rain = [p for p in daily["precipitation_sum"] if p is not None]
        wet_days += sum(1 for p in rain if p >= WET_DAY_MM)

    if not highs or not lows or not years:
        raise CustomException(f"No historical weather data found for '{city}'.")

    month_name = date(year, month, 1).strftime("%B")
    sampled = " and ".join(f"{month_name} {y}" for y in sorted(years))
    avg_wet = round(wet_days / len(years))
    return f"""
Typical Weather (historical average, NOT a forecast)

Place: {city.title()}
Month: {month_name} (average of {sampled})

Average daytime high: {sum(highs) / len(highs):.1f} °C
Average night low: {sum(lows) / len(lows):.1f} °C
Coldest night seen: {min(lows):.1f} °C
Warmest day seen: {max(highs):.1f} °C
Rainy or snowy days (>= {WET_DAY_MM:g} mm): about {avg_wet} of {calendar.monthrange(year, month)[1]}
""".strip()


def get_weather_for_trip(
    city: str,
    start_date: str | None = None,
    travel_month: str | None = None,
    today: date | None = None,
    trip_days: int | None = None,
) -> str:
    """A real forecast for trips starting within LIVE_WEATHER_DAYS, otherwise the typical weather for the trip's month.

    A forecast only exists a few days ahead and today's weather says nothing about a trip months
    away, so later trips get the historical average of that month. With no date or month at all,
    the current weather is shown (and labelled as such).
    """
    today = today or date.today()
    if start_date:
        target = date.fromisoformat(start_date)
        year, month = target.year, target.month
    elif travel_month:
        year, month = (int(part) for part in travel_month.split("-"))
        target = date(year, month, 1)
    else:
        return get_weather(city)

    if target <= today + timedelta(days=LIVE_WEATHER_DAYS):
        if start_date:
            try:
                return get_trip_forecast(city, start_date, trip_days)
            except CustomException:
                logger.warning("Trip forecast unavailable; showing the current weather instead.")
        return get_weather(city)
    return get_typical_weather(city, year, month, today)
