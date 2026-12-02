"""FastAPI backend: the travel-agent API, plus the static web UI when run locally.

Locally `uvicorn backend.fastapi:app` serves both the API and the UI from ./public.
On Vercel the UI is served by the CDN and this app runs as the /api serverless function.
"""
import json
import re
from contextlib import asynccontextmanager
from pathlib import Path

import uvicorn
from fastapi import FastAPI, Header, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from agent.agent import (
    ANONYMOUS,
    RequestRejected,
    close_pool,
    get_thread_detail,
    list_threads,
    prepare_turn,
    run_turn,
    stream_turn,
)
from common.logger import get_logger

logger = get_logger(__name__)

PUBLIC_DIR = Path(__file__).resolve().parent.parent / "public"
CLIENT_ID_PATTERN = re.compile(r"[A-Za-z0-9_-]{8,64}")


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Close the database pool when the server shuts down."""
    yield
    close_pool()


app = FastAPI(
    title="TravelMind AI",
    description="LangGraph Multi-Agent Travel Planner API",
    version="0.2.0",
    lifespan=lifespan,
)


class TravelRequest(BaseModel):
    message: str
    thread_id: str | None = None  # set to continue an existing chat (change the trip or ask about it)


class TravelResponse(BaseModel):
    success: bool
    thread_id: str
    answer: str
    flight_results: str | None = None
    hotel_results: str | None = None
    weather_results: str | None = None
    currency_results: str | None = None
    route: dict | None = None
    intent: str | None = None
    llm_calls: int = 0


class ErrorResponse(BaseModel):
    success: bool = False
    error: str


def _error(status_code: int, message: str) -> JSONResponse:
    """Uniform JSON error body: {"success": false, "error": message}."""
    return JSONResponse(status_code=status_code, content={"success": False, "error": message})


def _client_id(header_value: str | None) -> str:
    """The browser's anonymous id (X-Client-Id header); anything malformed becomes 'anon'."""
    if header_value and CLIENT_ID_PATTERN.fullmatch(header_value):
        return header_value
    return ANONYMOUS


async def _validate(message: str, client_id: str, thread_id: str | None) -> tuple[dict | None, JSONResponse | None]:
    """Understand and sanity-check a chat message before spending any API calls on it.

    Returns (turn, None) when it can be handled (new trip, change, or question), or
    (None, error response) when it must be refused (past date, not a trip, unknown chat, ...).
    """
    try:
        return await run_in_threadpool(prepare_turn, message, client_id, thread_id), None
    except RequestRejected as rejection:
        return None, _error(status.HTTP_400_BAD_REQUEST, str(rejection))
    except Exception:
        logger.exception("Request validation failed unexpectedly.")
        return None, _error(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "The planner is temporarily unavailable. Please try again in a moment.",
        )


@app.post(
    "/api/travel",
    response_model=TravelResponse,
    responses={
        400: {"model": ErrorResponse, "description": "Request can't be planned (empty, past date, unknown place...)"},
        500: {"model": ErrorResponse, "description": "Agent execution failed"},
    },
)
async def travel_planner(request_data: TravelRequest, x_client_id: str | None = Header(default=None)):
    """Run the full agent and return the finished plan as JSON."""
    client_id = _client_id(x_client_id)
    turn, rejection = await _validate(request_data.message, client_id, request_data.thread_id)
    if rejection:
        return rejection

    try:
        result = await run_in_threadpool(run_turn, turn, client_id)
    except Exception:
        logger.exception("Agent execution failed.")
        return _error(status.HTTP_500_INTERNAL_SERVER_ERROR, "Something went wrong while planning your trip. Please try again.")

    return {
        "success": True,
        "thread_id": result["thread_id"],
        "answer": result["answer"],
        "flight_results": result.get("flight_results"),
        "hotel_results": result.get("hotel_results"),
        "weather_results": result.get("weather_results"),
        "currency_results": result.get("currency_results"),
        "route": result.get("route"),
        "intent": result.get("intent"),
        "llm_calls": result.get("llm_calls", 0),
    }


@app.post("/api/travel/stream")
async def travel_planner_stream(request_data: TravelRequest, x_client_id: str | None = Header(default=None)):
    """Run the agent and stream progress/token events as newline-delimited JSON."""
    client_id = _client_id(x_client_id)
    turn, rejection = await _validate(request_data.message, client_id, request_data.thread_id)
    if rejection:
        return rejection

    def event_generator():
        try:
            for event in stream_turn(turn, client_id):
                yield json.dumps(event) + "\n"
        except Exception:
            logger.exception("Streaming agent execution failed.")
            yield json.dumps({
                "type": "error",
                "error": "Something went wrong while planning your trip. Please try again.",
            }) + "\n"

    return StreamingResponse(
        event_generator(),
        media_type="application/x-ndjson",
        headers={"Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no"},
    )


@app.get("/api/threads")
async def get_threads(x_client_id: str | None = Header(default=None)):
    """List this browser's recent chats for the sidebar."""
    try:
        sessions = await run_in_threadpool(list_threads, _client_id(x_client_id))
    except Exception:
        logger.exception("Listing threads failed.")
        return _error(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not load chat history.")
    return {"success": True, "sessions": sessions}


@app.get("/api/threads/{thread_id}")
async def get_thread(thread_id: str, x_client_id: str | None = Header(default=None)):
    """Return one of this browser's saved chats with its flight/hotel/weather results."""
    try:
        detail = await run_in_threadpool(get_thread_detail, thread_id, _client_id(x_client_id))
    except Exception:
        logger.exception("Loading thread failed.")
        return _error(status.HTTP_500_INTERNAL_SERVER_ERROR, "Could not load this chat.")

    if detail is None:
        return _error(status.HTTP_404_NOT_FOUND, "Chat not found")
    return {"success": True, "thread_id": thread_id, **detail}


@app.get("/health")
@app.get("/api/health")
async def health_check():
    """Liveness probe."""
    return {"status": "ok", "message": "TravelMind AI API is running"}


# Serve the web UI when running locally (on Vercel the CDN serves ./public instead).
if PUBLIC_DIR.is_dir():
    app.mount("/", StaticFiles(directory=PUBLIC_DIR, html=True), name="ui")


if __name__ == "__main__":
    uvicorn.run("backend.fastapi:app", host="127.0.0.1", port=8000, reload=True)
