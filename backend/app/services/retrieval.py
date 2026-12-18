"""Hybrid search (vector + BM25 / RRF) with optional Cohere reranking."""
from __future__ import annotations

import logging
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
        import re
        s = str(v).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", s):
            return s
        if re.fullmatch(r"\d{4}-\d{2}", s):
            return s + "-01"
        if re.fullmatch(r"\d{4}", s):
            return s + "-01-01"
        return None


def _rerank(chunks: list[dict], query: str, settings: Settings) -> list[dict]:
    """Rerank chunks using Cohere Rerank API; returns top-n by relevance score."""
    if not chunks:
        return chunks
    try:
        if cohere is None:
            raise ImportError("cohere not installed")
        co = cohere.ClientV2(api_key=settings.reranker_api_key)
        docs = [c["content"] for c in chunks]
        resp = co.rerank(
            model=settings.reranker_model,
            query=query,
            documents=docs,
            top_n=min(settings.reranker_top_n, len(chunks)),
        )
        reranked = []
        for hit in resp.results:
            chunk = dict(chunks[hit.index])
            chunk["rerank_score"] = hit.relevance_score
            reranked.append(chunk)
        return reranked
    except Exception as exc:
        log.warning("Reranker failed (%s), returning original order", exc)
        return chunks[: settings.reranker_top_n]


def search(
    db: Client,
    settings: Settings,
    query: str,
    filters: Optional[SearchFilters] = None,
) -> list[dict]:
    """Hybrid search: BM25 + vector combined via RRF, then optionally reranked."""
    query = query.strip()
    if not query:
        return []
    [vector] = embed_texts(settings, [query])
    params: dict = {
        "query_embedding": vector,
        "query_text": query,
        "match_count": settings.retrieval_top_k * 2,  # fetch more for reranker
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
            params["filter_filename"] = filters.filename
    res = db.rpc("hybrid_search_chunks", params).execute()
    chunks = res.data or []
    if settings.reranker_enabled and chunks:
        chunks = _rerank(chunks, query, settings)
    else:
        chunks = chunks[: settings.retrieval_top_k]
    return chunks
