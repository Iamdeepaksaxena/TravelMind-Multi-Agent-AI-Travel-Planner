"""Live flight search (AviationStack) with natural-language route parsing."""
import os
import re
import time
from datetime import date, timedelta

import airportsdata
import pycountry
import requests
from dotenv import load_dotenv

from common.custom_exceptions import CustomException
from common.logger import get_logger

# Initialize logger
logger = get_logger(__name__)

load_dotenv()

API_KEY = os.getenv("AVIATIONSTACK_API_KEY")

# Default origin when user says only destination, e.g. "Japan trip"
# default location is Delhi
DEFAULT_ORIGIN_IATA = os.getenv("DEFAULT_ORIGIN_IATA", "DEL")

BASE_URL = "https://api.aviationstack.com/v1/flights"

try:
    logger.info("Loading airport IATA data...")
    AIRPORTS = airportsdata.load("IATA")
except Exception as e:
    logger.error("Failed to load airports data")
    raise CustomException("Failed to load airports data", e)

COUNTRY_ALIASES = {
    # North America
    "usa": "US", "u.s.a": "US", "u.s.": "US", "us": "US",
    "america": "US", "united states": "US", "united states of america": "US",
    "canada": "CA",
    "mexico": "MX",

    # UK / Europe
    "uk": "GB", "u.k.": "GB", "britain": "GB", "england": "GB",
    "great britain": "GB", "united kingdom": "GB",
    "germany": "DE", "deutschland": "DE",
    "france": "FR",
    "italy": "IT",
    "spain": "ES",
    "portugal": "PT",
    "netherlands": "NL", "holland": "NL",
    "belgium": "BE",
    "switzerland": "CH",
    "austria": "AT",
    "ireland": "IE",
    "sweden": "SE",
    "norway": "NO",
    "denmark": "DK",
    "finland": "FI",
    "iceland": "IS",
    "poland": "PL",
    "greece": "GR",
    "czech republic": "CZ", "czechia": "CZ",
    "hungary": "HU",
    "romania": "RO",
    "russia": "RU",
    "ukraine": "UA",

    # Middle East
    "uae": "AE", "dubai": "AE", "united arab emirates": "AE",
    "qatar": "QA",
    "saudi arabia": "SA", "ksa": "SA",
    "kuwait": "KW",
    "bahrain": "BH",
    "oman": "OM",
    "israel": "IL",
    "jordan": "JO",
    "lebanon": "LB",
    "iran": "IR",
    "iraq": "IQ",
    "turkey": "TR", "turkiye": "TR",
    "egypt": "EG",

    # South Asia
    "india": "IN", "bharat": "IN",
    "bangladesh": "BD",
    "nepal": "NP",
    "sri lanka": "LK", "ceylon": "LK",
    "pakistan": "PK",
    "bhutan": "BT",
    "maldives": "MV",
    "afghanistan": "AF",

    # East / Southeast Asia
    "japan": "JP",
    "china": "CN",
    "south korea": "KR", "korea": "KR",
    "north korea": "KP",
    "taiwan": "TW",
    "hong kong": "HK",
    "singapore": "SG",
    "malaysia": "MY",
    "thailand": "TH",
    "indonesia": "ID",
    "vietnam": "VN",
    "philippines": "PH",
    "cambodia": "KH",
    "laos": "LA",
    "myanmar": "MM", "burma": "MM",
    "mongolia": "MN",

    # Oceania
    "australia": "AU",
    "new zealand": "NZ",
    "fiji": "FJ",

    # Africa
    "south africa": "ZA",
    "nigeria": "NG",
    "kenya": "KE",
    "ethiopia": "ET",
    "morocco": "MA",
    "tanzania": "TZ",
    "ghana": "GH",
    "algeria": "DZ",
    "tunisia": "TN",
    "mauritius": "MU",
    "rwanda": "RW",
    "uganda": "UG",

    # South / Central America
    "brazil": "BR",
    "argentina": "AR",
    "chile": "CL",
    "colombia": "CO",
    "peru": "PE",
    "venezuela": "VE",
    "ecuador": "EC",
    "uruguay": "UY",
    "panama": "PA",
    "costa rica": "CR",
    "cuba": "CU",
    "jamaica": "JM",
    "dominican republic": "DO",
}

# Preferred main (usually largest international) airport for country-level search
COUNTRY_MAIN_AIRPORT = {
    # North America
    "US": "JFK",
    "CA": "YYZ",
    "MX": "MEX",

    # UK / Europe
    "GB": "LHR",
    "DE": "FRA",
    "FR": "CDG",
    "IT": "FCO",
    "ES": "MAD",
    "PT": "LIS",
    "NL": "AMS",
    "BE": "BRU",
    "CH": "ZRH",
    "AT": "VIE",
    "IE": "DUB",
    "SE": "ARN",
    "NO": "OSL",
    "DK": "CPH",
    "FI": "HEL",
    "IS": "KEF",
    "PL": "WAW",
    "GR": "ATH",
    "CZ": "PRG",
    "HU": "BUD",
    "RO": "OTP",
    "RU": "SVO",
    "UA": "KBP",

    # Middle East
    "AE": "DXB",
    "QA": "DOH",
    "SA": "JED",
    "KW": "KWI",
    "BH": "BAH",
    "OM": "MCT",
    "IL": "TLV",
    "JO": "AMM",
    "LB": "BEY",
    "IR": "IKA",
    "IQ": "BGW",
    "TR": "IST",
    "EG": "CAI",

    # South Asia
    "IN": "DEL",
    "BD": "DAC",
    "NP": "KTM",
    "LK": "CMB",
    "PK": "KHI",
    "BT": "PBH",
    "MV": "MLE",
    "AF": "KBL",

    # East / Southeast Asia
    "JP": "NRT",
    "CN": "PEK",
    "KR": "ICN",
    "KP": "FNJ",
    "TW": "TPE",
    "HK": "HKG",
    "SG": "SIN",
    "MY": "KUL",
    "TH": "BKK",
    "ID": "CGK",
    "VN": "SGN",
    "PH": "MNL",
    "KH": "PNH",
    "LA": "VTE",
    "MM": "RGN",
    "MN": "ULN",

    # Oceania
    "AU": "SYD",
    "NZ": "AKL",
    "FJ": "NAN",

    # Africa
    "ZA": "JNB",
    "NG": "LOS",
    "KE": "NBO",
    "ET": "ADD",
    "MA": "CMN",
    "TZ": "DAR",
    "GH": "ACC",
    "DZ": "ALG",
    "TN": "TUN",
    "MU": "MRU",
    "RW": "KGL",
    "UG": "EBB",

    # South / Central America
    "BR": "GRU",
    "AR": "EZE",
    "CL": "SCL",
    "CO": "BOG",
    "PE": "LIM",
    "VE": "CCS",
    "EC": "UIO",
    "UY": "MVD",
    "PA": "PTY",
    "CR": "SJO",
    "CU": "HAV",
    "JM": "KIN",
    "DO": "SDQ",
}

# Preferred main airport for city-level search.
# India is covered in depth (all major metros + state capitals + key
# tourist/business hubs), since it is the default region for this app.
CITY_MAIN_AIRPORT = {
    # --- India: metros ---
    "delhi": "DEL", "new delhi": "DEL",
    "mumbai": "BOM", "bombay": "BOM",
    "kolkata": "CCU", "calcutta": "CCU",
    "chennai": "MAA", "madras": "MAA",
    "bangalore": "BLR", "bengaluru": "BLR",
    "hyderabad": "HYD",

    # --- India: other major cities ---
    "pune": "PNQ",
    "ahmedabad": "AMD",
    "surat": "STV",
    "jaipur": "JAI",
    "lucknow": "LKO",
    "kanpur": "KNU",
    "nagpur": "NAG",
    "indore": "IDR",
    "bhopal": "BHO",
    "patna": "PAT",
    "vadodara": "BDQ", "baroda": "BDQ",
    "coimbatore": "CJB",
    "kochi": "COK", "cochin": "COK", "ernakulam": "COK",
    "thiruvananthapuram": "TRV", "trivandrum": "TRV",
    "kozhikode": "CCJ", "calicut": "CCJ",
    "guwahati": "GAU",
    "chandigarh": "IXC",
    "bhubaneswar": "BBI",
    "visakhapatnam": "VTZ", "vizag": "VTZ",
    "vijayawada": "VGA",
    "amritsar": "ATQ",
    "varanasi": "VNS", "banaras": "VNS",
    "ranchi": "IXR",
    "raipur": "RPR",
    "madurai": "IXM",
    "tiruchirappalli": "TRZ", "trichy": "TRZ",
    "mangalore": "IXE", "mangaluru": "IXE",
    "dehradun": "DED",
    "srinagar": "SXR",
    "jammu": "IXJ",
    "leh": "IXL",
    "udaipur": "UDR",
    "jodhpur": "JDH",
    "agra": "AGR",
    "gaya": "GAY",
    "imphal": "IMF",
    "agartala": "IXA",
    "port blair": "IXZ",
    "goa": "GOI", "panaji": "GOI", "dabolim": "GOI", "mopa": "GOX",
    "rajkot": "HSR",
    "aurangabad": "IXU",
    "gwalior": "GWL",
    "tirupati": "TIR",
    "pondicherry": "PNY", "puducherry": "PNY",
    "shimla": "SLV",

    # --- India: states / regions travellers name instead of a city ---
    "kerala": "COK",
    "ladakh": "IXL", "leh ladakh": "IXL",
    "kashmir": "SXR",
    "rajasthan": "JAI",
    "andaman": "IXZ", "andaman and nicobar": "IXZ",

    # --- East / Southeast Asia ---
    "tokyo": "NRT",
    "osaka": "KIX",
    "kyoto": "KIX",
    "seoul": "ICN",
    "beijing": "PEK",
    "shanghai": "PVG",
    "hong kong": "HKG",
    "taipei": "TPE",
    "kuala lumpur": "KUL",
    "bangkok": "BKK",
    "phuket": "HKT",
    "jakarta": "CGK",
    "bali": "DPS", "denpasar": "DPS",
    "ho chi minh city": "SGN", "saigon": "SGN",
    "hanoi": "HAN",
    "manila": "MNL",

    # --- Middle East ---
    "dubai": "DXB",
    "abu dhabi": "AUH",
    "doha": "DOH",
    "riyadh": "RUH",
    "jeddah": "JED",
    "istanbul": "IST",
    "cairo": "CAI",
    "tel aviv": "TLV",

    # --- Europe ---
    "london": "LHR",
    "paris": "CDG",
    "rome": "FCO",
    "madrid": "MAD",
    "barcelona": "BCN",
    "frankfurt": "FRA",
    "munich": "MUC",
    "berlin": "BER",
    "amsterdam": "AMS",
    "zurich": "ZRH",
    "vienna": "VIE",
    "dublin": "DUB",
    "lisbon": "LIS",
    "athens": "ATH",
    "moscow": "SVO",
    "warsaw": "WAW",
    "prague": "PRG",
    "copenhagen": "CPH",
    "stockholm": "ARN",
    "oslo": "OSL",
    "helsinki": "HEL",

    # --- North America ---
    "new york": "JFK", "new york city": "JFK", "nyc": "JFK",
    "los angeles": "LAX",
    "san francisco": "SFO",
    "chicago": "ORD",
    "toronto": "YYZ",
    "vancouver": "YVR",
    "mexico city": "MEX",

    # --- Oceania ---
    "sydney": "SYD",
    "melbourne": "MEL",
    "auckland": "AKL",

    # --- South Asia (non-India) ---
    "dhaka": "DAC",
    "kathmandu": "KTM",
    "colombo": "CMB",
    "karachi": "KHI",
    "lahore": "LHE",
    "male": "MLE",

    # --- Africa ---
    "johannesburg": "JNB",
    "cape town": "CPT",
    "nairobi": "NBO",
    "lagos": "LOS",

    # --- South America ---
    "sao paulo": "GRU",
    "rio de janeiro": "GIG",
    "buenos aires": "EZE",
    "bogota": "BOG",
    "lima": "LIM",
}


def is_indian_city(name: str) -> bool:
    """True if `name` is a city/region we know has an Indian airport."""
    iata = CITY_MAIN_AIRPORT.get(str(name).strip().lower())
    return bool(iata and AIRPORTS.get(iata, {}).get("country") == "IN")


def clean_text(text: str) -> str:
    """Lowercase, strip punctuation and drop filler words like "trip" or "hotel"."""
    text = text.lower().strip()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text)
    stop_words = [
        "flight", "flights", "ticket", "tickets", "trip", "travel",
        "plan", "complete", "days", "day", "including", "hotel",
        "hotels", "sightseeing", "under", "budget", "info", "information"
    ]
    words = [w for w in text.split() if w not in stop_words]
    return " ".join(words).strip()


def country_name_to_code(text: str) -> str | None:
    """Map a country name or alias (even inside longer text) to its ISO alpha-2 code."""
    text = clean_text(text)

    if text in COUNTRY_ALIASES:
        return COUNTRY_ALIASES[text]

    try:
        country = pycountry.countries.lookup(text)
        return country.alpha_2
    except LookupError:
        pass

    # Detect country name inside longer text
    for country in pycountry.countries:
        country_name = country.name.lower()
        if country_name in text:
            return country.alpha_2

    for alias, code in COUNTRY_ALIASES.items():
        if alias in text:
            return code

    return None


def airport_country_matches(airport: dict, country_code: str) -> bool:
    """True if an airportsdata record belongs to the given country code."""
    airport_country = str(airport.get("country", "")).upper().strip()

    if airport_country == country_code:
        return True

    try:
        country = pycountry.countries.get(alpha_2=country_code)
        if country and airport_country.lower() == country.name.lower():
            return True
    except LookupError:
        logger.debug(f"Could not resolve country code '{country_code}' via pycountry")

    return False


def get_best_airport_for_country(country_code: str) -> str | None:
    """Pick the main international airport of a country (preferred list, then scoring)."""
    preferred = COUNTRY_MAIN_AIRPORT.get(country_code)

    if preferred and preferred in AIRPORTS:
        return preferred

    candidates = []

    for iata, airport in AIRPORTS.items():
        if not iata:
            continue

        if airport_country_matches(airport, country_code):
            name = str(airport.get("name", "")).lower()
            city = str(airport.get("city", "")).lower()

            score = 0

            if "international" in name:
                score += 50
            if "intl" in name:
                score += 40
            if "capital" in name:
                score += 20
            if city:
                score += 5

            candidates.append((score, iata))

    if not candidates:
        return None

    candidates.sort(reverse=True)
    return candidates[0][1]


def resolve_location_to_iata(location: str):
    """
    Converts country/city/airport/IATA into IATA code.

    Examples:
    Bangladesh -> DAC
    Japan -> NRT
    Dhaka -> DAC
    Tokyo -> NRT
    DAC -> DAC
    """
    if not location:
        return None

    raw_location = location.strip()

    location_clean = clean_text(raw_location)

    if not location_clean:
        return None

    # Known city names win over 3-letter IATA lookalikes
    # (e.g. "goa" is Goa, India - not GOA = Genoa, Italy).
    if location_clean in CITY_MAIN_AIRPORT:
        return CITY_MAIN_AIRPORT[location_clean]

    # Known country names/aliases also beat IATA lookalikes ("usa" is the United
    # States, not Concord Regional Airport).
    if location_clean in COUNTRY_ALIASES:
        airport = get_best_airport_for_country(COUNTRY_ALIASES[location_clean])
        if airport:
            return airport

    # Direct IATA code
    if re.fullmatch(r"[A-Za-z]{3}", raw_location):
        code = raw_location.upper()
        if code in AIRPORTS:
            return code

    # Country preferred airport
    country_code = country_name_to_code(location_clean)
    if country_code:
        airport = get_best_airport_for_country(country_code)
        if airport:
            return airport

    # Exact / fuzzy city match from airport database
    city_matches = []

    for iata, airport in AIRPORTS.items():
        city = str(airport.get("city", "")).lower().strip()
        name = str(airport.get("name", "")).lower().strip()

        score = 0
        whole_word = re.compile(rf"\b{re.escape(location_clean)}\b")

        if city == location_clean:
            score += 100
        elif len(location_clean) >= 4 and whole_word.search(city):
            score += 70

        if len(location_clean) >= 4 and whole_word.search(name):
            score += 50

        # Tie-breaker only: must never turn a non-match into a match.
        if score > 0 and "international" in name:
            score += 10

        if score > 0:
            city_matches.append((score, iata))

    if city_matches:
        city_matches.sort(reverse=True)
        return city_matches[0][1]

    return None


def find_location_mentions(query: str) -> list[str]:
    """
    Finds country or city names inside a natural language query.
    """
    q = query.lower()
    mentions = []

    # Country aliases
    for alias in COUNTRY_ALIASES:
        if re.search(rf"\b{re.escape(alias)}\b", q):
            mentions.append(alias)

    # Country names from pycountry
    for country in pycountry.countries:
        name = country.name.lower()
        if len(name) >= 4 and re.search(rf"\b{re.escape(name)}\b", q):
            mentions.append(name)

    # City names from our preferred city map
    for city in CITY_MAIN_AIRPORT:
        if re.search(rf"\b{re.escape(city)}\b", q):
            mentions.append(city)

    # Remove duplicates while keeping order
    unique_mentions = []
    for item in mentions:
        if item not in unique_mentions:
            unique_mentions.append(item)

    return unique_mentions


def parse_route(query: str) -> tuple[str | None, str | None]:
    """
    Returns:
    dep_iata, arr_iata

    Can return:
    None, None  -> global live flights
    DAC, NRT    -> filtered route
    DAC, None   -> all flights from DAC
    None, NRT   -> all flights to NRT
    """
    q = query.strip()
    q_lower = q.lower()

    # Global / all-country query
    global_keywords = [
        "all country",
        "all countries",
        "global flight",
        "global flights",
        "all flight",
        "all flights",
        "worldwide flight",
        "worldwide flights",
    ]

    if any(keyword in q_lower for keyword in global_keywords):
        return None, None

    # Direct IATA code route: DAC to NRT
    # Only accept codes that are actually valid IATA codes, to avoid
    # false positives from random 3-letter uppercase words.
    codes = re.findall(r"\b[A-Z]{3}\b", q.upper())

    valid_codes = [code for code in codes if code in AIRPORTS]

    if len(valid_codes) >= 2:
        return valid_codes[0], valid_codes[1]

    # Pattern: from X to Y
    match = re.search(
        r"\bfrom\s+(.+?)\s+\bto\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower,
    )

    if match:
        origin_text = match.group(1)
        dest_text = match.group(2)

        dep_iata = resolve_location_to_iata(origin_text)
        arr_iata = resolve_location_to_iata(dest_text)

        return dep_iata, arr_iata

    # Pattern: to Y from X
    match = re.search(
        r"\bto\s+(.+?)\s+\bfrom\s+(.+?)(?:\s+(?:on|for|under|including|with|in|at)\b|[.!?]|$)",
        q_lower,
    )

    if match:
        dest_text = match.group(1)
        origin_text = match.group(2)

        dep_iata = resolve_location_to_iata(origin_text)
        arr_iata = resolve_location_to_iata(dest_text)

        return dep_iata, arr_iata

    # Pattern: destination trip from origin
    # Example: "Japan trip from Bangladesh"
    match = re.search(r"(.+?)\s+trip\s+from\s+(.+)", q_lower)

    if match:
        dest_text = match.group(1)
        origin_text = match.group(2)

        dep_iata = resolve_location_to_iata(origin_text)
        arr_iata = resolve_location_to_iata(dest_text)

        return dep_iata, arr_iata

    # Pattern: flights from X
    match = re.search(r"\bfrom\s+(.+?)(?:[.!?]|$)", q_lower)

    if match:
        origin_text = match.group(1)
        dep_iata = resolve_location_to_iata(origin_text)
        return dep_iata, None

    # Pattern: flights to X
    match = re.search(r"\bto\s+(.+?)(?:[.!?]|$)", q_lower)

    if match:
        dest_text = match.group(1)
        arr_iata = resolve_location_to_iata(dest_text)
        return None, arr_iata

    # Fallback: find country/city mentions
    mentions = find_location_mentions(q)

    if len(mentions) >= 2:
        dep_iata = resolve_location_to_iata(mentions[0])
        arr_iata = resolve_location_to_iata(mentions[1])
        return dep_iata, arr_iata

    if len(mentions) == 1:
        arr_iata = resolve_location_to_iata(mentions[0])
        return DEFAULT_ORIGIN_IATA, arr_iata

    return None, None


def format_flight(flight: dict) -> str:
    """Render one AviationStack flight record as the text block the UI parses."""
    airline = flight.get("airline", {}).get("name") or "Unknown airline"
    flight_number = flight.get("flight", {}).get("iata") or "Unknown flight number"
    status = flight.get("flight_status") or "Unknown"

    dep = flight.get("departure", {}) or {}
    arr = flight.get("arrival", {}) or {}

    dep_airport = dep.get("airport") or "Unknown departure airport"
    dep_iata = dep.get("iata") or "Unknown"
    dep_terminal = dep.get("terminal") or "N/A"
    dep_gate = dep.get("gate") or "N/A"
    dep_scheduled = dep.get("scheduled") or "Unknown"
    dep_delay = dep.get("delay")
    dep_delay_text = f"{dep_delay} minutes" if dep_delay is not None else "N/A"

    arr_airport = arr.get("airport") or "Unknown arrival airport"
    arr_iata = arr.get("iata") or "Unknown"
    arr_terminal = arr.get("terminal") or "N/A"
    arr_gate = arr.get("gate") or "N/A"
    arr_scheduled = arr.get("scheduled") or "Unknown"
    arr_delay = arr.get("delay")
    arr_delay_text = f"{arr_delay} minutes" if arr_delay is not None else "N/A"

    return f"""
Airline: {airline}
Flight: {flight_number}
Status: {status}

Departure:
- Airport: {dep_airport}
- IATA: {dep_iata}
- Terminal: {dep_terminal}
- Gate: {dep_gate}
- Scheduled: {dep_scheduled}
- Delay: {dep_delay_text}

Arrival:
- Airport: {arr_airport}
- IATA: {arr_iata}
- Terminal: {arr_terminal}
- Gate: {arr_gate}
- Scheduled: {arr_scheduled}
- Delay: {arr_delay_text}
""".strip()


def search_flights(query: str, limit: int = 10):
    """
    Search for live flights matching a natural-language query.

    Returns a list of formatted flight strings. Returns an empty list
    if the API key is missing, the API returns an error payload, or
    no flights are found. Raises CustomException on request/parse
    failures.
    """
    logger.info(f"Processing flight search query: '{query}'")

    if not API_KEY:
        logger.warning("Flight API key is missing. Cannot complete request.")
        return []

    dep_iata, arr_iata = parse_route(query)
    logger.info(f"Parsed route -> Departure: {dep_iata}, Arrival: {arr_iata}")

    params = {
        "access_key": API_KEY,
        "limit": min(limit, 100),
    }

    if dep_iata:
        params["dep_iata"] = dep_iata

    if arr_iata:
        params["arr_iata"] = arr_iata

    try:
        logger.info(f"Calling Aviationstack API with params: {params}")
        response = requests.get(BASE_URL, params=params, timeout=30)
        logger.info(f"Aviationstack status code: {response.status_code}")
        data = response.json()
        logger.info(f"Flight API response keys: {list(data.keys())}")
    except requests.exceptions.RequestException as e:
        logger.error(f"Aviationstack API request failed: {str(e)}")
        raise CustomException("Flight API request failed", e)
    except ValueError as e:
        logger.error("Aviationstack API returned invalid JSON.")
        raise CustomException("Flight API returned invalid JSON", e)

    if "error" in data:
        logger.error(f"Flight API returned an error payload: {data['error']}")
        return []

    flight_data = data.get("data", [])
    logger.info(f"Retrieved {len(flight_data)} flights from API.")

    if not flight_data:
        logger.warning(f"No live flight data found for route {dep_iata} -> {arr_iata}")
        return []

    return [format_flight(flight) for flight in flight_data[:limit]]


_SCHEDULE_CACHE: dict[tuple, tuple[float, list[dict]]] = {}
SCHEDULE_TTL_SECONDS = 3 * 3600


def _clock(timestamp: str | None) -> str:
    """"2026-12-02T21:30:00+00:00" -> "21:30" (airport-local time as the API gives it)."""
    text = str(timestamp or "")
    return text[11:16] if len(text) >= 16 else ""


def route_schedule(dep_iata: str, arr_iata: str) -> list[dict]:
    """Flights seen on a route in today's live data: one per flight number, earliest first.

    Each item: {airline, number, departs, arrives} (clock times). Codeshares are skipped, because
    "AF3789" is really an IndiGo flight sold under another airline's name. [] if none or unavailable.
    Schedules repeat, so this shows what usually flies; it is not confirmation for a particular date.
    """
    key = (dep_iata, arr_iata)
    cached = _SCHEDULE_CACHE.get(key)
    if cached and time.time() - cached[0] < SCHEDULE_TTL_SECONDS:
        return cached[1]
    if not API_KEY:
        return []
    try:
        data = requests.get(
            BASE_URL, params={"access_key": API_KEY, "dep_iata": dep_iata, "arr_iata": arr_iata, "limit": 100}, timeout=30
        ).json()
    except (requests.exceptions.RequestException, ValueError):
        logger.exception("Route schedule request failed.")
        return []
    if data.get("error"):
        return []

    flights: dict[str, dict] = {}
    for row in data.get("data") or []:
        flight = row.get("flight") or {}
        number = flight.get("iata")
        if not number or flight.get("codeshared"):
            continue
        flights.setdefault(number, {
            "airline": (row.get("airline") or {}).get("name") or "Unknown airline", "number": number,
            "departs": _clock((row.get("departure") or {}).get("scheduled")),
            "arrives": _clock((row.get("arrival") or {}).get("scheduled")),
        })
    result = sorted(flights.values(), key=lambda f: f["departs"])
    _SCHEDULE_CACHE[key] = (time.time(), result)
    return result


def flight_search_links(dep_iata: str, arr_iata: str, travel_date: str) -> list[str]:
    """Return live-search links (Google Flights, Skyscanner) for one route and date.

    `travel_date` is ISO (YYYY-MM-DD). These open the real fare/schedule search
    for that exact day, which our live-flight API cannot provide for future dates.
    """
    compact = travel_date[2:].replace("-", "")  # 2027-01-15 -> 270115
    return [
        "- Google Flights: "
        f"https://www.google.com/travel/flights?q=Flights%20from%20{dep_iata}%20to%20{arr_iata}%20on%20{travel_date}",
        f"- Skyscanner: https://www.skyscanner.co.in/transport/flights/{dep_iata.lower()}/{arr_iata.lower()}/{compact}/",
    ]


NO_FLIGHTS_PREFIX = "No live flight data available"  # every "no flights" message starts with this
NOTE_PREFIX = "NOTE:"  # an informational entry in the flights list (shown as a note, not as a flight card)
LIVE_WINDOW_DAYS = 1  # the live-flight API only covers flights from today to about tomorrow


def flight_month_links(dep_iata: str, arr_iata: str, month_text: str) -> list[str]:
    """Search links for a whole month (e.g. "January 2027"), where the traveller picks the day."""
    query = f"Flights%20from%20{dep_iata}%20to%20{arr_iata}%20in%20{month_text.replace(' ', '%20')}"
    return [
        f"- Google Flights (compare prices across the month): https://www.google.com/travel/flights?q={query}",
        f"- Skyscanner (choose 'Whole month' / cheapest dates): https://www.skyscanner.co.in/transport/flights/{dep_iata.lower()}/{arr_iata.lower()}/",
    ]


def links_block(origin: str, destination: str, start_date: str | None, travel_month: str | None) -> str:
    """Just the "search real fares" links paragraph for a date or a month ("" if the route is unknown)."""
    dep_iata, arr_iata = parse_route(f"flights from {origin} to {destination}")
    if not (dep_iata and arr_iata):
        return ""
    if start_date:
        return f"Search live flights for {dep_iata} -> {arr_iata} on {start_date}:\n" + "\n".join(
            flight_search_links(dep_iata, arr_iata, start_date)
        )
    if travel_month:
        year, month = (int(part) for part in travel_month.split("-"))
        label = date(year, month, 1).strftime("%B %Y")
        return f"Compare {dep_iata} -> {arr_iata} across {label}:\n" + "\n".join(flight_month_links(dep_iata, arr_iata, label))
    return ""


def future_flight_note(
    origin: str,
    destination: str,
    start_date: str | None,
    today: date | None = None,
    travel_month: str | None = None,
) -> str | None:
    """Explain why live flights can't be shown, or return None when they are valid.

    Live flights are only shown when they match what the traveller asked for: an
    exact date that is today or tomorrow. For a later exact date, a whole month,
    or no date at all, today's flights would be misleading, so this returns a note
    (starting with NO_FLIGHTS_PREFIX) with real search links instead.
    """
    today = today or date.today()
    dep_iata, arr_iata = parse_route(f"flights from {origin} to {destination}")
    has_route = bool(dep_iata and arr_iata)
    why = "our flight data source only covers flights from today until tomorrow"

    if start_date:
        travel_day = date.fromisoformat(start_date)
        if travel_day <= today + timedelta(days=LIVE_WINDOW_DAYS):
            return None
        note = f"{NO_FLIGHTS_PREFIX} for {travel_day:%d %b %Y}: {why}, so real schedules and fares for that date can't be shown."
        if has_route:
            note += f"\n\nSearch live flights for {dep_iata} -> {arr_iata} on {start_date}:\n" + "\n".join(
                flight_search_links(dep_iata, arr_iata, start_date)
            )
        return note

    if travel_month:
        year, month = (int(part) for part in travel_month.split("-"))
        label = date(year, month, 1).strftime("%B %Y")
        note = (
            f"{NO_FLIGHTS_PREFIX} for {label}: you gave a month, not an exact travel date, and {why}. "
            "Pick the day that suits your budget, then check real fares."
        )
        if has_route:
            note += f"\n\nCompare {dep_iata} -> {arr_iata} across {label}:\n" + "\n".join(
                flight_month_links(dep_iata, arr_iata, label)
            )
        return note

    note = f"{NO_FLIGHTS_PREFIX}: no travel date was given, and {why}. Choose a date to see real flights."
    if has_route:
        note += f"\n\nSearch {dep_iata} -> {arr_iata}:\n" + "\n".join(flight_month_links(dep_iata, arr_iata, "the next few months")[:1])
    return note
