"""Per-turn chat wiring shared by /api/chat and the eval runner (plan 12).

Keeping it in one place means the eval exercises exactly the pipeline users get.
"""
from __future__ import annotations

from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass, field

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
    # Plan 15: the user's completed documents (enum for analyze_document's filename)
    filenames: list[str] = field(default_factory=list)


def load_library(db: Client, user_id: str) -> tuple[dict | None, list[str]]:
    """Filter hints for the system prompt and tool schema, plus the completed filenames, in one
    query. (None, []) if the lookup fails."""
    try:
        rows = (db.table("documents").select("document_type,topics,filename,status")
                .eq("user_id", user_id).execute().data or [])
        topics: list[str] = []
        for r in rows:
            topics.extend(r.get("topics") or [])
        vocabulary = {
            "document_types": sorted(DOCUMENT_TYPES),
            "topics": [t for t, _ in Counter(topics).most_common(20)],
        }
        filenames = sorted({r["filename"] for r in rows if r.get("status") == "completed" and r.get("filename")})
        return vocabulary, filenames
    except Exception:
        return None, []


def load_vocabulary(db: Client, user_id: str) -> dict | None:
    """Filter hints for the system prompt and tool schema; None if the lookup fails."""
    return load_library(db, user_id)[0]


def build_turn_tools(db: Client, settings: Settings, user_id: str, *, web: bool = True) -> TurnTools:
    vocabulary, filenames = load_library(db, user_id)
    return TurnTools(
        vocabulary=vocabulary,
        filenames=filenames,
        search=lambda q, f=None: retrieval.search(db, settings, q, f),
        sql_query=lambda s: sql_tool.run_query(db, s),
        # None when not configured: the chat then says web search is unavailable (Module 7)
        web_search=(lambda q: web_search_svc.search_web(q, settings))
        if web and getattr(settings, "tavily_api_key", "") else None,
    )
