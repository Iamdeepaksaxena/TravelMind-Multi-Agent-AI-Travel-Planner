"""One-command health check for every external service TravelMind uses.
Run from the repo root:  python scripts/check_apis.py
"""
import os
import sys
import time
from datetime import date, timedelta

from dotenv import load_dotenv

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # repo root, so `agent` and `tools` import
load_dotenv()
sys.stdout.reconfigure(encoding="utf-8", errors="replace")
os.environ.setdefault("LANGSMITH_TRACING", "false")


def check(name, fn):
    start = time.time()
    try:
        detail = str(fn()).replace("\n", " ")[:90]
        print(f"[ OK ] {name:<12} {time.time() - start:4.1f}s  {detail}")
        return True
    except Exception as exc:  # noqa: BLE001
        print(f"[FAIL] {name:<12} {time.time() - start:4.1f}s  {str(exc)[:140]}")
        return False


def groq():
    from langchain_groq import ChatGroq
    model = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
    return ChatGroq(model=model).invoke("Reply with: ok").content


def postgres():
    import psycopg
    url = os.getenv("DATABASE_URL", "")
    if "sslmode=" not in url:
        url += ("&" if "?" in url else "?") + "sslmode=require"
    with psycopg.connect(url, connect_timeout=15) as conn:
        return conn.execute("select 1").fetchone()


def weather():
    from tools.weather_tool import get_weather
    return get_weather("Delhi").splitlines()[2:4]


def currency():
    from tools.currency_tool import convert_currency
    return convert_currency(1, "INR", "USD")["converted_amount"]


def hotels():
    from tools.maps_tool import search_places
    return f"{len(search_places('accommodation.hotel', 'Paris'))} hotels"


def flights():
    from tools.flight_tool import search_flights
    return f"{len(search_flights('flights from Delhi to Dubai'))} flights"


def fares():
    from tools.fare_tool import month_tickets
    month = (date.today().replace(day=1) + timedelta(days=62)).strftime("%Y-%m")
    return f"{len(month_tickets('DEL', 'GOI', month))} days with fares in {month}"


if __name__ == "__main__":
    results = [
        check("Groq LLM", groq),
        check("PostgreSQL", postgres),
        check("WeatherAPI", weather),
        check("Currency", currency),
        check("Geoapify", hotels),
        check("AviationStack", flights),
        check("Travelpayouts", fares),
    ]
    sys.exit(0 if all(results) else 1)
