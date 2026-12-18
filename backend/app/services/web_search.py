"""Web search fallback using the Tavily Search API."""
import logging

import httpx

from app.config import Settings

log = logging.getLogger(__name__)

TAVILY_URL = "https://api.tavily.com/search"


def search_web(query: str, settings: Settings) -> list[dict]:
    """Call Tavily Search API; returns up to 5 results with title, url, content.
    Returns [] on missing key or any error (non-fatal)."""
    if not settings.tavily_api_key:
        log.warning("web_search called but TAVILY_API_KEY is not set")
        return []
    try:
        resp = httpx.post(
            TAVILY_URL,
            json={
                "api_key": settings.tavily_api_key,
                "query": query,
                "search_depth": "basic",
                "max_results": 5,
                "include_answer": False,
            },
            timeout=10.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return [
            {"title": r.get("title", ""), "url": r.get("url", ""), "content": r.get("content", "")}
            for r in data.get("results", [])
        ]
    except Exception as exc:
        log.warning("web_search failed (%s)", exc)
        return []


def format_results(results: list[dict]) -> str:
    if not results:
        return "No web results found."
    import json
    return json.dumps(results)
