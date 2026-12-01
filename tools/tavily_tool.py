"""Web search via Tavily (travel tips, news and general lookups)."""
import os

from dotenv import load_dotenv
from tavily import TavilyClient

from common.custom_exceptions import CustomException
from common.logger import get_logger

logger = get_logger(__name__)

load_dotenv()

MAX_RESULTS = 5
SNIPPET_LENGTH = 300

try:
    client = TavilyClient(api_key=os.getenv("TAVILY_API_KEY"))
except Exception as e:
    logger.exception("Failed to initialize Tavily client.")
    raise CustomException("Failed to initialize Tavily client.", e)


def tavily_search(query: str) -> str:
    """Search the web and return a numbered list of title, URL and short snippet."""
    try:
        response = client.search(query=query, max_results=MAX_RESULTS)
    except Exception as e:
        logger.exception("Tavily search failed.")
        raise CustomException("Failed to perform Tavily search.", e)

    results = []
    for i, item in enumerate(response.get("results", []), 1):
        snippet = item.get("content", "").strip()
        if len(snippet) > SNIPPET_LENGTH:
            snippet = snippet[:SNIPPET_LENGTH].rsplit(" ", 1)[0] + "..."
        results.append(f"{i}. **{item.get('title', 'Unknown')}**\n   {item.get('url', '')}\n   {snippet}")

    return "\n\n".join(results)
