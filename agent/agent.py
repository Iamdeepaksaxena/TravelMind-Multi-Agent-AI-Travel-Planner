"""LangGraph multi-agent travel planner.

Pipeline: flights, hotels, weather and currency agents run in parallel, then
a planner agent writes the final trip plan.
Conversation state is checkpointed in PostgreSQL, and a small `thread_meta`
table powers the chat-history sidebar.
"""
import operator
import os
import uuid
from typing import Annotated, TypedDict

import certifi
from dotenv import load_dotenv
from langchain_core.callbacks import UsageMetadataCallbackHandler
from langchain_core.messages import AIMessage, AnyMessage, HumanMessage, SystemMessage
from groq import RateLimitError
from langchain_groq import ChatGroq
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import END, START, StateGraph
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool

from tools.currency_tool import convert_currency, currency_for_destination
from agent.validation import RequestRejected, day_labels, month_label, understand_request  # noqa: F401 (RequestRejected re-exported)
from tools.flight_tool import DEFAULT_ORIGIN_IATA, NO_FLIGHTS_PREFIX, future_flight_note, search_flights
from tools.maps_tool import search_places
from tools.weather_tool import get_weather_for_trip

load_dotenv()

os.environ["SSL_CERT_FILE"] = certifi.where()
os.environ["REQUESTS_CA_BUNDLE"] = certifi.where()

# =========================
# Configuration
# =========================
GROQ_API_KEY = os.getenv("GROQ_API_KEY")
if not GROQ_API_KEY:
    raise ValueError("GROQ_API_KEY is missing. Please add it to your .env file.")

# Groq's free tier has per-minute AND per-day token limits for each model. Each
# model has its own quota, so when the main model is exhausted we fall back to
# the second one instead of failing the request.
GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b")
GROQ_FALLBACK_MODEL = os.getenv("GROQ_FALLBACK_MODEL", "openai/gpt-oss-20b")
# "low" stops gpt-oss from burning ~3000 hidden thinking tokens per call, which
# otherwise trips Groq's 8000 tokens/minute limit. Ignored by non-reasoning models.
GROQ_REASONING_EFFORT = os.getenv("GROQ_REASONING_EFFORT", "low")
MAX_HISTORY = 10  # chats kept per browser
ANONYMOUS = "anon"  # owner of chats made without a client id

# Joins separate flights/hotels inside one string. It can never occur in real
# flight/hotel text, so the frontend can split on it reliably.
LIST_ENTRY_SEPARATOR = "\n\n@@@ENTRY@@@\n\n"

NO_FLIGHTS_TEXT = f"{NO_FLIGHTS_PREFIX} for this route."
NO_HOTELS_PREFIX = "No hotels found"


# Counts tokens per model for every LLM call (used by evaluate.py to respect Groq's daily limit).
usage_tracker = UsageMetadataCallbackHandler()


def _chat_model(model: str, **options) -> ChatGroq:
    """A Groq chat model with a short retry budget (waiting out a daily limit is pointless)."""
    if GROQ_REASONING_EFFORT:
        options["reasoning_effort"] = GROQ_REASONING_EFFORT
    return ChatGroq(model=model, api_key=GROQ_API_KEY, max_retries=2, callbacks=[usage_tracker], **options)


def _with_fallback(**options):
    """Main model, falling back to the second model when Groq rate-limits it."""
    primary = _chat_model(GROQ_MODEL, **options)
    if GROQ_FALLBACK_MODEL == GROQ_MODEL:
        return primary
    return primary.with_fallbacks(
        [_chat_model(GROQ_FALLBACK_MODEL, **options)],
        exceptions_to_handle=(RateLimitError,),
    )


llm = _with_fallback(streaming=True)                  # writes the final plan
parser_llm = _with_fallback(temperature=0)            # understands the request (tiny output)


def get_database_url() -> str:
    """Return DATABASE_URL from the environment, forcing SSL if not specified."""
    database_url = os.getenv("DATABASE_URL")
    if not database_url:
        raise ValueError("DATABASE_URL is missing. Please add your PostgreSQL URL to .env")

    if "sslmode=" not in database_url:
        separator = "&" if "?" in database_url else "?"
        database_url = f"{database_url}{separator}sslmode=require"
    return database_url


# =========================
# State and helpers
# =========================
class TravelState(TypedDict):
    """Data passed between the graph nodes."""

    messages: Annotated[list[AnyMessage], operator.add]
    user_query: str
    origin: str | None
    destination: str
    start_date: str | None
    end_date: str | None
    travel_month: str | None  # "YYYY-MM" when the user gave only a month
    trip_days: int | None
    route: dict | None  # {"origin": {name, lat, lon} | None, "destination": {...}} for the 3D globe
    flight_results: str
    hotel_results: str
    weather_results: str
    currency_results: str
    llm_calls: Annotated[int, operator.add]  # parallel nodes each add 1


def prepare_trip_request(user_input: str) -> dict:
    """Validate a request and extract its trip details.

    Raises RequestRejected (with a user-facing reason) for past dates,
    non-travel messages, unknown places and similar unplannable requests.
    """
    return understand_request(parser_llm, user_input)


def _is_missing(text: str, placeholder: str) -> bool:
    """True when a tool result is just its 'nothing found' placeholder."""
    return (text or "").lower().startswith(placeholder.lower())


def _compact_flight(entry: str) -> str:
    """One-line summary of a flight block, so the LLM prompt stays small."""
    if entry.startswith(NO_FLIGHTS_PREFIX):
        return entry  # a note, not a flight
    fields: dict[tuple[str, str], str] = {}
    section = "top"
    for line in entry.splitlines():
        line = line.strip()
        if line in ("Departure:", "Arrival:"):
            section = line[:-1].lower()
            continue
        key, sep, value = line.lstrip("- ").partition(": ")
        if sep:
            fields[(section, key)] = value
    return (
        f"{fields.get(('top', 'Flight'), '?')} {fields.get(('top', 'Airline'), '')}: "
        f"{fields.get(('departure', 'IATA'), '?')} {fields.get(('departure', 'Scheduled'), '?')} -> "
        f"{fields.get(('arrival', 'IATA'), '?')} {fields.get(('arrival', 'Scheduled'), '?')} "
        f"({fields.get(('top', 'Status'), '?')})"
    )


def _compact_hotel(entry: str) -> str:
    """Hotel name and address only (drops the category tags)."""
    lines = [ln.strip() for ln in entry.splitlines() if ln.strip() and not ln.startswith("Categories:")]
    return " | ".join(lines)


def _for_llm(text: str, compact) -> str:
    """Shrink a flights/hotels result into short lines for the LLM prompt."""
    return "\n".join(compact(e) for e in (text or "").split(LIST_ENTRY_SEPARATOR) if e.strip())


def _initial_state(user_input: str, trip: dict) -> dict:
    """Build the starting graph state from the user request and validated trip details."""
    return {
        "messages": [HumanMessage(content=user_input)],
        "user_query": user_input,
        "origin": trip["origin"],
        "destination": trip["destination"],
        "start_date": trip["start_date"],
        "end_date": trip["end_date"],
        "travel_month": trip["travel_month"],
        "trip_days": trip["trip_days"],
        "route": trip["route"],
        "flight_results": "",
        "hotel_results": "",
        "weather_results": "",
        "currency_results": "",
        "llm_calls": 1,  # the request-understanding call
    }


def _new_thread_id() -> str:
    return f"user_{uuid.uuid4().hex}"


# =========================
# Graph nodes
# =========================
def flight_agent(state: TravelState):
    """Search live flights from the trip's origin (default: home airport) to its destination."""
    origin = state["origin"] or DEFAULT_ORIGIN_IATA
    destination = state["destination"]

    # Live flights are shown only when they match the requested date (today/tomorrow);
    # otherwise today's flights would be misleading, so show a note + real search links.
    note = future_flight_note(origin, destination, state["start_date"], travel_month=state["travel_month"])
    flights = [] if note else search_flights(f"flights from {origin} to {destination}")
    return {
        "flight_results": note or (LIST_ENTRY_SEPARATOR.join(flights) if flights else NO_FLIGHTS_TEXT),
        "messages": [AIMessage(content="Flight results fetched.")],
        "llm_calls": 1,
    }


def hotel_agent(state: TravelState):
    """Find hotels at the destination."""
    destination = state["destination"]
    hotels = search_places("accommodation.hotel", destination)
    return {
        "hotel_results": (
            LIST_ENTRY_SEPARATOR.join(hotels)
            if hotels
            else f"{NO_HOTELS_PREFIX} for {destination}."
        ),
        "messages": [AIMessage(content="Hotel information fetched.")],
        "llm_calls": 1,
    }


def weather_agent(state: TravelState):
    """Current weather for imminent trips, typical (historical) weather for the trip's month otherwise."""
    return {
        "weather_results": get_weather_for_trip(
            state["destination"], state["start_date"], state["travel_month"]
        ),
        "messages": [AIMessage(content="Weather fetched.")],
        "llm_calls": 1,
    }


def currency_agent(state: TravelState):
    """Convert 1 INR into the destination's currency (never fails the run)."""
    try:
        result = convert_currency(1, "INR", currency_for_destination(state["destination"]))
        currency_results = (
            f"{result['amount']} {result['from_currency']} = "
            f"{result['converted_amount']} {result['to_currency']} "
            f"(rate: {result['exchange_rate']})"
        )
    except Exception:
        currency_results = (
            "Live currency conversion is temporarily unavailable. "
            "Please check current exchange rates separately before booking."
        )
    return {
        "currency_results": currency_results,
        "messages": [AIMessage(content="Currency fetched.")],
        "llm_calls": 1,
    }


def _data_rules(state: TravelState) -> str:
    """Prompt rules telling the LLM whether flight/hotel data really exists."""
    flight_rule = (
        "- Flight data for this trip is NOT available (see the flight note above). Say so plainly in the "
        "flight section, include any booking links from that note, and never invent flights, times or fares."
        if _is_missing(state["flight_results"], NO_FLIGHTS_PREFIX)
        else "- Real flight data is provided above; use it."
    )
    hotel_rule = (
        "- Hotel data was NOT found. Say so plainly in the hotel section and suggest "
        "a booking site (Booking.com, Google Hotels) instead of inventing hotels."
        if _is_missing(state["hotel_results"], NO_HOTELS_PREFIX)
        else "- Real hotel data is provided above; use it."
    )
    return (
        "- Only mention flight numbers, airlines, prices or hotel names that appear "
        "literally in the data above.\n"
        f"{flight_rule}\n{hotel_rule}"
    )


def _trip_details(state: TravelState) -> str:
    """Route and date facts for the planner prompt, including how to label itinerary days."""
    origin = state["origin"] or f"not specified (assume {DEFAULT_ORIGIN_IATA})"
    lines = [f"- Route: {origin} to {state['destination']}."]
    if state["trip_days"]:
        lines.append(f"- Trip length: {state['trip_days']} days.")

    if state["start_date"]:
        lines.append(f"- Departure: {state['start_date']}; return: {state['end_date'] or 'not specified'}.")
        labels = day_labels(state["start_date"], state["trip_days"])
        if labels:
            lines.append("- Label the itinerary days exactly like this: " + "; ".join(labels) + ".")
        lines.append("- Plan around these real dates (weekday, season, local conditions).")
    elif state["travel_month"]:
        lines.append(
            f"- Travel month: {month_label(state['travel_month'])}. The traveller has NOT chosen an exact day, "
            "so do NOT assume or invent a departure date. Label itinerary days 'Day 1', 'Day 2'... and plan "
            "for the season. Tell them to pick exact dates (cheapest days) using the flight search links."
        )
    else:
        lines.append(
            "- No travel date or month was given. Do NOT invent one. Label itinerary days 'Day 1', 'Day 2'... "
            "and ask the traveller to choose dates."
        )
    return "\n".join(lines)


def final_agent(state: TravelState):
    """Write the complete trip plan from all collected data (streamed token by token)."""
    prompt = f"""
Create a complete travel plan for this request.

User Request:
{state['user_query']}

Trip details:
{_trip_details(state)}

Flights:
{_for_llm(state['flight_results'], _compact_flight)}

Hotels:
{_for_llm(state['hotel_results'], _compact_hotel)}

Weather:
{state['weather_results']}

Currency (show amounts in Indian rupees, INR):
{state['currency_results']}

Use exactly these sections:
1. Trip Summary
2. Flight Information
3. Hotel Suggestions
4. Day-by-Day Itinerary
5. Estimated Budget
6. Final Recommendations

Rules:
- Keep the whole answer under about 650 words: compact tables and short bullets, no filler.
- Be clear, practical and budget-aware. If the stated budget is clearly too low for this trip, say so plainly and suggest what to cut.
- Flight prices are never provided. Tell the user to verify dates, fares and availability on the airline or a booking site. Never say anything is booked or guaranteed.
- Weather: copy every temperature and rain figure EXACTLY from the Weather section above and never use numbers from memory. Say whether it is current weather or typical historical weather for the month, and never present it as a forecast. Use it to advise what to pack and which activities suit the season.
- Add a short "check before you go" note: visa/entry rules, travel advisories and health requirements must be verified on official sources. Do not state specific visa rules or fees.
- Any cost estimate must be labelled as a rough estimate, not a quote.
- Hotels: use ONLY the name and address given. Do NOT add prices, price ranges, star ratings, amenities (Wi-Fi, breakfast...) or reviews, because none were provided. Tell the user to check current rates and details on the booking site.
{_data_rules(state)}
"""
    response = llm.invoke([
        SystemMessage(content=(
            "You are an expert travel planner and booking assistant who never "
            "fabricates prices, flight numbers or hotel names that aren't in the provided data."
        )),
        HumanMessage(content=prompt),
    ])
    return {"messages": [response], "llm_calls": 1}


# =========================
# Graph + PostgreSQL persistence
# =========================
# The four data agents are independent, so they run in parallel; the
# planner starts once all of them have finished.
_DATA_AGENTS = [
    ("flight_agent", flight_agent),
    ("hotel_agent", hotel_agent),
    ("weather_agent", weather_agent),
    ("currency_agent", currency_agent),
]

graph = StateGraph(TravelState)
for _name, _node in _DATA_AGENTS:
    graph.add_node(_name, _node)
    graph.add_edge(START, _name)
graph.add_node("final_agent", final_agent)
graph.add_edge([name for name, _ in _DATA_AGENTS], "final_agent")
graph.add_edge("final_agent", END)

pool = ConnectionPool(
    conninfo=get_database_url(),
    min_size=1,
    max_size=10,
    max_idle=60,                              # recycle idle connections quickly
    max_lifetime=600,
    check=ConnectionPool.check_connection,    # drop dead connections before use
    kwargs={
        "autocommit": True,
        "row_factory": dict_row,
        "prepare_threshold": None,
        "keepalives": 1,
        "keepalives_idle": 30,
        "keepalives_interval": 10,
        "keepalives_count": 3,
    },
)

checkpointer = PostgresSaver(pool)
checkpointer.setup()
travel_graph = graph.compile(checkpointer=checkpointer)


def close_pool():
    """Release database connections; call on application shutdown."""
    pool.close()


def _init_thread_meta():
    """Create the table behind the chat-history sidebar (owner, title, recency)."""
    with pool.connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS thread_meta (
                thread_id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
            )
        """)
        # Each browser has its own client_id, so people never see each other's chats.
        conn.execute("ALTER TABLE thread_meta ADD COLUMN IF NOT EXISTS client_id TEXT NOT NULL DEFAULT 'anon'")
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_thread_meta_client_updated
            ON thread_meta (client_id, updated_at DESC)
        """)


_init_thread_meta()


def _make_title(text: str | None, max_len: int = 45) -> str:
    """Shorten a user query into a one-line sidebar title."""
    if not text:
        return "Untitled chat"

    cleaned = " ".join(text.split())
    if len(cleaned) <= max_len:
        return cleaned

    truncated = cleaned[:max_len].rsplit(" ", 1)[0]
    return (truncated or cleaned[:max_len]) + "…"


def _record_thread_meta(thread_id: str, user_input: str, client_id: str = ANONYMOUS):
    """Save this chat for its owner, then delete that owner's chats beyond MAX_HISTORY."""
    with pool.connection() as conn:
        conn.execute(
            """
            INSERT INTO thread_meta (thread_id, title, updated_at, client_id)
            VALUES (%s, %s, now(), %s)
            """,
            (thread_id, _make_title(user_input), client_id),
        )
        stale = conn.execute(
            """
            DELETE FROM thread_meta
            WHERE client_id = %s AND thread_id NOT IN (
                SELECT thread_id FROM thread_meta
                WHERE client_id = %s ORDER BY updated_at DESC LIMIT %s
            )
            RETURNING thread_id
            """,
            (client_id, client_id, MAX_HISTORY),
        ).fetchall()

    for row in stale:  # also free the saved graph state, so the database doesn't grow forever
        try:
            checkpointer.delete_thread(row["thread_id"])
        except Exception:
            pass


# =========================
# Entry points used by the FastAPI backend
# =========================
def _result_fields(values: dict) -> dict:
    """The graph-state fields exposed to API clients."""
    return {
        "flight_results": values.get("flight_results"),
        "hotel_results": values.get("hotel_results"),
        "weather_results": values.get("weather_results"),
        "currency_results": values.get("currency_results"),
        "route": values.get("route"),
        "llm_calls": values.get("llm_calls"),
    }


def run_travel_agent(user_input: str, client_id: str = ANONYMOUS, trip: dict | None = None) -> dict:
    """Run the whole pipeline and return the final answer plus tool results.

    Every request gets its own thread (one sidebar entry = one query), owned by `client_id`.
    Pass `trip` (from prepare_trip_request) to skip re-validating; otherwise the
    request is validated here and RequestRejected is raised if it can't be planned.
    """
    trip = trip or prepare_trip_request(user_input)
    thread_id = _new_thread_id()
    _record_thread_meta(thread_id, user_input, client_id)

    result = travel_graph.invoke(
        _initial_state(user_input, trip),
        config={"configurable": {"thread_id": thread_id}},
    )
    return {
        "thread_id": thread_id,
        "answer": result["messages"][-1].content,
        **_result_fields(result),
    }


def stream_travel_agent(user_input: str, client_id: str = ANONYMOUS, trip: dict | None = None):
    """Like run_travel_agent, but yields progress events as dicts.

    Event types:
      {"type": "route", "route": {...}}               - where the trip goes (first event; for the globe)
      {"type": "node", "node": name}                  - a node finished
      {"type": "token", "node": name, "content": str} - a streamed LLM token
      {"type": "final", "thread_id", "answer", ...}   - the finished result
    Validate first with prepare_trip_request() so a rejection can be returned
    as a proper HTTP error before streaming starts.
    """
    trip = trip or prepare_trip_request(user_input)
    thread_id = _new_thread_id()
    config = {"configurable": {"thread_id": thread_id}}
    _record_thread_meta(thread_id, user_input, client_id)
    yield {"type": "route", "route": trip["route"]}

    for mode, payload in travel_graph.stream(
        _initial_state(user_input, trip), config=config, stream_mode=["updates", "messages"]
    ):
        if mode == "updates":
            for node_name in payload:
                yield {"type": "node", "node": node_name}
        else:
            chunk, metadata = payload
            content = getattr(chunk, "content", "") or ""
            if content:
                yield {"type": "token", "node": metadata.get("langgraph_node"), "content": content}

    values = travel_graph.get_state(config).values
    yield {
        "type": "final",
        "thread_id": thread_id,
        "answer": values["messages"][-1].content,
        **_result_fields(values),
    }


# =========================
# Chat history
# =========================
def list_threads(client_id: str = ANONYMOUS, limit: int = MAX_HISTORY) -> list[dict]:
    """Return this client's newest chats as [{"thread_id", "title"}, ...]."""
    with pool.connection() as conn:
        rows = conn.execute(
            "SELECT thread_id, title FROM thread_meta WHERE client_id = %s ORDER BY updated_at DESC LIMIT %s",
            (client_id, limit),
        ).fetchall()
    return [{"thread_id": r["thread_id"], "title": r["title"]} for r in rows]


def get_thread_detail(thread_id: str, client_id: str = ANONYMOUS) -> dict | None:
    """Replay a saved chat, or None if it doesn't exist or belongs to someone else."""
    with pool.connection() as conn:
        owned = conn.execute(
            "SELECT 1 FROM thread_meta WHERE thread_id = %s AND client_id = %s", (thread_id, client_id)
        ).fetchone()
    if not owned:
        return None

    try:
        snapshot = travel_graph.get_state({"configurable": {"thread_id": thread_id}})
    except Exception:
        return None

    if not snapshot or not snapshot.values:
        return None

    values = snapshot.values
    turns: list[dict] = []
    for message in values.get("messages", []):
        if isinstance(message, HumanMessage):
            turns.append({"user": message.content, "assistant": ""})
        elif turns and getattr(message, "content", ""):
            turns[-1]["assistant"] = message.content  # last reply wins

    return {
        "turns": turns,
        "flight_results": values.get("flight_results"),
        "hotel_results": values.get("hotel_results"),
        "weather_results": values.get("weather_results"),
        "currency_results": values.get("currency_results"),
        "route": values.get("route"),
        "llm_calls": values.get("llm_calls", 0),
    }
