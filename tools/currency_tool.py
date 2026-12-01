"""Currency conversion via the free open.er-api.com exchange-rate service."""
import time

import requests

from common.custom_exceptions import CustomException
from common.logger import get_logger

logger = get_logger(__name__)

BASE_URL = "https://open.er-api.com/v6/latest"
MAX_RETRIES = 3
RETRY_BACKOFF_SECONDS = 2  # waits 2s, then 4s between attempts
REQUEST_TIMEOUT = 30


def convert_currency(amount: float, from_currency: str, to_currency: str) -> dict:
    """Convert `amount` between two currency codes using live rates.

    Network failures are retried with backoff; an API-level error (such as an
    unknown currency code) is raised immediately, since retrying can't fix it.
    Raises CustomException on failure.
    """
    from_currency = from_currency.upper()
    to_currency = to_currency.upper()
    last_error: Exception | None = None

    for attempt in range(1, MAX_RETRIES + 1):
        try:
            logger.info(f"Fetching rate {from_currency}->{to_currency} (attempt {attempt}/{MAX_RETRIES})")
            response = requests.get(f"{BASE_URL}/{from_currency}", timeout=REQUEST_TIMEOUT)

            try:
                data = response.json()
            except ValueError as e:
                raise CustomException("Currency API returned invalid JSON.", e)

            if data.get("result") != "success":
                raise CustomException(f"Currency API error: {data.get('error-type', 'unknown error')}")

            rates = data.get("rates", {})
            if to_currency not in rates:
                raise CustomException(f"Currency '{to_currency}' not found in exchange rate response.")

            rate = rates[to_currency]
            return {
                "amount": amount,
                "from_currency": from_currency,
                "to_currency": to_currency,
                "exchange_rate": rate,
                "converted_amount": round(amount * rate, 4),
            }

        except requests.exceptions.RequestException as e:
            last_error = e
            logger.warning(f"Currency request failed (attempt {attempt}/{MAX_RETRIES}): {e}")
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS * attempt)

    raise CustomException("Currency API request failed after retries.", last_error)


# Destination (city/country, lowercase) -> local currency code.
DESTINATION_CURRENCY = {
    "dubai": "AED", "abu dhabi": "AED", "uae": "AED",
    "qatar": "QAR", "doha": "QAR", "saudi arabia": "SAR",
    "japan": "JPY", "tokyo": "JPY", "osaka": "JPY", "kyoto": "JPY",
    "singapore": "SGD", "thailand": "THB", "bangkok": "THB", "phuket": "THB",
    "malaysia": "MYR", "kuala lumpur": "MYR", "indonesia": "IDR", "bali": "IDR",
    "vietnam": "VND", "hanoi": "VND", "china": "CNY", "beijing": "CNY",
    "hong kong": "HKD", "south korea": "KRW", "korea": "KRW", "seoul": "KRW",
    "sri lanka": "LKR", "nepal": "NPR", "kathmandu": "NPR", "maldives": "MVR",
    "bangladesh": "BDT", "dhaka": "BDT", "turkey": "TRY", "istanbul": "TRY",
    "uk": "GBP", "london": "GBP", "england": "GBP", "united kingdom": "GBP",
    "usa": "USD", "us": "USD", "new york": "USD", "america": "USD",
    "united states": "USD", "canada": "CAD", "toronto": "CAD",
    "australia": "AUD", "sydney": "AUD", "melbourne": "AUD",
    "new zealand": "NZD", "switzerland": "CHF", "zurich": "CHF",
    "paris": "EUR", "france": "EUR", "germany": "EUR", "berlin": "EUR",
    "italy": "EUR", "rome": "EUR", "spain": "EUR", "madrid": "EUR",
    "barcelona": "EUR", "netherlands": "EUR", "amsterdam": "EUR",
    "greece": "EUR", "athens": "EUR", "portugal": "EUR", "lisbon": "EUR",
    "europe": "EUR", "egypt": "EGP", "cairo": "EGP", "south africa": "ZAR",
    "cape town": "ZAR", "johannesburg": "ZAR", "russia": "RUB", "brazil": "BRL",
}


def currency_for_destination(destination: str, default: str = "USD") -> str:
    """Return the local currency code for a city or country (default: USD)."""
    d = (destination or "").lower()
    if d in DESTINATION_CURRENCY:
        return DESTINATION_CURRENCY[d]
    for name, code in DESTINATION_CURRENCY.items():
        if name in d:
            return code
    return default
