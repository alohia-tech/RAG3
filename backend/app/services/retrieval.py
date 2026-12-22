"""Hybrid search (vector + keyword, fused with RRF) with optional Cohere reranking (Module 6).

One search path is shared by the plain `search()` and the sub-agent fan-out (Module 8):

    rpc_params → hybrid_rpc (`hybrid_search_chunks`, migration 0009) → rerank (optional) → top_k
"""
from __future__ import annotations

import logging
import re
from functools import lru_cache
from typing import Optional

from pydantic import BaseModel, field_validator
from supabase import Client

from app.config import Settings
from app.services.embeddings import embed_texts
from app.services.metadata_schema import DOCUMENT_TYPES

try:
    import cohere
except ImportError:
    cohere = None  # type: ignore[assignment]

log = logging.getLogger(__name__)


class SearchFilters(BaseModel):
    document_type: Optional[str] = None
    topics: Optional[list[str]] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    filename: Optional[str] = None

    @field_validator("document_type", mode="before")
    @classmethod
    def validate_type(cls, v):
        if v is None:
            return None
        s = str(v).strip().lower()
        return s if s in DOCUMENT_TYPES else None

    @field_validator("topics", mode="before")
    @classmethod
    def clean_topics(cls, v):
        if not v:
            return None
        cleaned = [str(t).strip().lower() for t in v if str(t).strip()]
        return cleaned or None

    @field_validator("date_from", "date_to", mode="before")
    @classmethod
    def validate_date(cls, v):
        if not v:
            return None
        s = str(v).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return s
        if re.fullmatch(r"\d{4}-\d{2}", s):
            return s + "-01"
        if re.fullmatch(r"\d{4}", s):
            return s + "-01-01"
        return None


def rpc_params(
    settings: Settings,
    query: str,
    vector: list[float],
    filters: Optional[SearchFilters] = None,
    *,
    match_count: Optional[int] = None,
    use_vector: bool = True,
    use_keyword: bool = True,
) -> dict:
    """Arguments for the `hybrid_search_chunks` RPC.

    The pool is `retrieval_candidates` when the reranker will reorder it, else `retrieval_top_k`.
    The arm switches are only sent when an arm is turned off (measurement), so a normal search
    sends the same arguments the 0006 function accepted.
    """
    if match_count is None:
        match_count = settings.retrieval_candidates if settings.reranker_enabled else settings.retrieval_top_k
    params: dict = {
        "query_embedding": vector,
        "query_text": query,
        "match_count": max(int(match_count), 1),
        "min_similarity": settings.retrieval_min_similarity,
    }
    if filters:
        if filters.document_type:
            params["filter_document_type"] = filters.document_type
        if filters.topics:
            params["filter_topics"] = filters.topics
        if filters.date_from:
            params["filter_date_from"] = filters.date_from
        if filters.date_to:
            params["filter_date_to"] = filters.date_to
        if filters.filename:
            # 'Alice in Wonderland' must match alice_in_wonderland_carroll.pdf: the RPC does
            # ILIKE '%<filter>%', so turn runs of spaces/underscores/hyphens into '%'.
            params["filter_filename"] = re.sub(r"[\s_\-]+", "%", filters.filename.strip())
    if not use_vector or not use_keyword:
        params["use_vector"] = use_vector
        params["use_keyword"] = use_keyword
    return params


def hybrid_rpc(db: Client, params: dict) -> list[dict]:
    return db.rpc("hybrid_search_chunks", params).execute().data or []


RERANK_TIMEOUT_S = 15.0


@lru_cache(maxsize=4)
def _cohere_client(api_key: str):
    # SDK default timeout is 300 s; a throttled trial key would stall the chat. On timeout
    # _rerank falls back to the RRF order.
    return cohere.ClientV2(api_key=api_key, timeout=RERANK_TIMEOUT_S)


def _rerank(chunks: list[dict], query: str, settings: Settings) -> list[dict]:
    """Reorder chunks with Cohere Rerank. Keeps at most `reranker_top_n` (and `retrieval_top_k`)
    hits scoring ≥ `reranker_min_score`. On any failure, returns the RRF order unchanged."""
    if not chunks:
        return chunks
    keep = min(settings.reranker_top_n, settings.retrieval_top_k)
    try:
        if cohere is None:
            raise ImportError("cohere not installed")
        resp = _cohere_client(settings.reranker_api_key).rerank(
            model=settings.reranker_model,
            query=query,
            documents=[c["content"] for c in chunks],
            top_n=min(keep, len(chunks)),
        )
        reranked = []
        for hit in resp.results:
            if hit.relevance_score < settings.reranker_min_score:
                continue
            chunk = dict(chunks[hit.index])
            chunk["rerank_score"] = hit.relevance_score
            reranked.append(chunk)
        return reranked
    except Exception as exc:
        status = getattr(exc, "status_code", None)
        reason = "rate limited (trial keys allow 10 calls/min)" if status == 429 else (
            f"HTTP {status}" if status else f"{type(exc).__name__}: {str(exc)[:120]}")
        log.warning("Reranker failed (%s); returning RRF order", reason)
        return chunks[: settings.retrieval_top_k]


def search_with_vector(
    db: Client,
    settings: Settings,
    query: str,
    vector: list[float],
    filters: Optional[SearchFilters] = None,
    *,
    rerank: Optional[bool] = None,
    limit: Optional[int] = None,
    use_vector: bool = True,
    use_keyword: bool = True,
) -> list[dict]:
    """Hybrid search for an already-embedded query.

    `rerank=None` follows `reranker_enabled`. Without reranking, `limit` (default
    `retrieval_top_k`) rows are returned in RRF order; the sub-agents pass a larger `limit`
    so they can rerank the merged pool once.
    """
    do_rerank = settings.reranker_enabled if rerank is None else rerank
    if do_rerank:
        pool = settings.retrieval_candidates
    else:
        pool = limit or settings.retrieval_top_k
    chunks = hybrid_rpc(db, rpc_params(settings, query, vector, filters, match_count=pool,
                                       use_vector=use_vector, use_keyword=use_keyword))
    if do_rerank and chunks:
        return _rerank(chunks, query, settings)
    return chunks[:pool]


def search(
    db: Client,
    settings: Settings,
    query: str,
    filters: Optional[SearchFilters] = None,
) -> list[dict]:
    """Embed the query, then hybrid search (and rerank when enabled)."""
    query = query.strip()
    if not query:
        return []
    [vector] = embed_texts(settings, [query])
    return search_with_vector(db, settings, query, vector, filters)
