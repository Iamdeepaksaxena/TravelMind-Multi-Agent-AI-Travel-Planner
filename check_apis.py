"""One-command health check for every external service TravelMind uses.
Run:  python check_apis.py
"""
import os
import sys
import time

from dotenv import load_dotenv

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
    model = os.getenv("GROQ_MODEL", "qwen/qwen3.8-27b")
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


def tavily():
    from tools.tavily_tool import tavily_search
    return tavily_search("best time to visit Goa")[:60]


if __name__ == "__main__":
    results = [
        check("Groq LLM", groq),
        check("PostgreSQL", postgres),
        check("WeatherAPI", weather),
        check("Currency", currency),
        check("Geoapify", hotels),
        check("AviationStack", flights),
        check("Tavily", tavily),
    ]
    sys.exit(0 if all(results) else 1)
