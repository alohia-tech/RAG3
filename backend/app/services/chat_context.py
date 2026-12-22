"""Per-turn chat wiring shared by /api/chat and the eval runner (plan 12).

Keeping it in one place means the eval exercises exactly the pipeline users get.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

from supabase import Client

from app.config import Settings
from app.services import retrieval, sql_tool
from app.services import web_search as web_search_svc
from app.services.metadata_schema import DOCUMENT_TYPES


@dataclass
class TurnTools:
    vocabulary: dict | None
    search: Callable[..., list[dict]]
    sql_query: Callable[[str], str]
    web_search: Callable[[str], list[dict]] | None


def load_vocabulary(db: Client, user_id: str) -> dict | None:
    """Filter hints for the system prompt and tool schema; None if the lookup fails."""
    try:
        rows = db.table("documents").select("document_type,topics").eq("user_id", user_id).execute().data or []
        topics: list[str] = []
        for r in rows:
            topics.extend(r.get("topics") or [])
        return {
            "document_types": sorted(DOCUMENT_TYPES),
            "topics": [t for t, _ in Counter(topics).most_common(20)],
        }
    except Exception:
        return None


def build_turn_tools(db: Client, settings: Settings, user_id: str, *, web: bool = True) -> TurnTools:
    return TurnTools(
        vocabulary=load_vocabulary(db, user_id),
        search=lambda q, f=None: retrieval.search(db, settings, q, f),
        sql_query=lambda s: sql_tool.run_query(db, s),
        # None when not configured: the chat then says web search is unavailable (Module 7)
        web_search=(lambda q: web_search_svc.search_web(q, settings))
        if web and getattr(settings, "tavily_api_key", "") else None,
    )
