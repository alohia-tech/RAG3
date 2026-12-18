"""Parallel sub-agent fan-out for multi-document research.

When the LLM calls search_documents, this module decomposes the query into
N focused sub-queries, batch-embeds them in a single API call, then fans out
N concurrent Supabase RPC calls and merges the results.

The key insight: embed all N sub-queries in one batch call (avoiding rate limits),
then run N DB lookups in parallel (since they are I/O bound on Supabase, not on
the embedding API).
"""
from __future__ import annotations

import asyncio
import json
import logging
from typing import Callable, Optional

from openai import AsyncOpenAI
from supabase import Client

from app.config import Settings
from app.services import retrieval
from app.services.embeddings import embed_texts
from app.services.retrieval import SearchFilters

log = logging.getLogger(__name__)

_DECOMPOSE_SYSTEM = (
    "You are a search query planner. Given a user question, generate {n} focused and "
    "diverse search sub-queries that together cover the question from different angles. "
    'Return ONLY a JSON object with a single key "queries" containing an array of strings. '
    "No explanations. Example: {{\"queries\": [\"sub-query 1\", \"sub-query 2\"]}}"
)


async def decompose_query(
    client: AsyncOpenAI,
    model: str,
    query: str,
    n: int = 3,
) -> list[str]:
    """Ask the LLM to split query into n focused sub-queries. Falls back to [query] on error."""
    if n <= 1:
        return [query]
    try:
        resp = await client.chat.completions.create(
            model=model,
            messages=[
                {"role": "system", "content": _DECOMPOSE_SYSTEM.format(n=n)},
                {"role": "user", "content": query},
            ],
            response_format={"type": "json_object"},
            stream=False,
        )
        content = resp.choices[0].message.content or ""
        data = json.loads(content)
        queries = data.get("queries") or data.get("sub_queries") or []
        queries = [str(q).strip() for q in queries if str(q).strip()]
        return queries[:n] if queries else [query]
    except Exception as exc:
        log.warning("Query decomposition failed (%s), falling back to original query", exc)
        return [query]


async def parallel_search(
    db: Client,
    settings: Settings,
    sub_queries: list[str],
    filters: Optional[SearchFilters] = None,
) -> list[dict]:
    """Batch-embed all sub-queries in one API call, then run N Supabase lookups in parallel.

    This avoids hitting the embedding API rate limit while still fanning out the
    (I/O-bound) database queries for true parallelism.
    """
    if not sub_queries:
        return []

    # Batch all embeddings in a single API call — no rate-limit risk
    vectors = await asyncio.to_thread(embed_texts, settings, sub_queries)

    async def _rpc_one(query: str, vector: list[float]) -> list[dict]:
        params: dict = {
            "query_embedding": vector,
            "query_text": query,
            "match_count": settings.retrieval_top_k * 2,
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
        try:
            res = await asyncio.to_thread(
                lambda: db.rpc("hybrid_search_chunks", params).execute()
            )
            chunks = res.data or []
            if settings.reranker_enabled and chunks:
                chunks = await asyncio.to_thread(retrieval._rerank, chunks, query, settings)
            else:
                chunks = chunks[: settings.retrieval_top_k]
            return chunks
        except Exception as exc:
            log.warning("Sub-agent RPC failed for %r: %s", query, exc)
            return []

    all_results_nested = await asyncio.gather(
        *[_rpc_one(sq, vec) for sq, vec in zip(sub_queries, vectors)]
    )

    # Merge and deduplicate: keep the highest-scoring occurrence of each chunk id.
    # Chunks without an id are included without deduplication (e.g. in tests).
    seen: dict[str, dict] = {}
    no_id_chunks: list[dict] = []
    for results in all_results_nested:
        for chunk in results:
            cid = chunk.get("id")
            if cid is None:
                no_id_chunks.append(chunk)
                continue
            if cid not in seen:
                seen[cid] = chunk
            else:
                existing_score = seen[cid].get("rerank_score") or seen[cid].get("similarity") or 0
                new_score = chunk.get("rerank_score") or chunk.get("similarity") or 0
                if new_score > existing_score:
                    seen[cid] = chunk

    merged = list(seen.values()) + no_id_chunks
    merged.sort(
        key=lambda c: c.get("rerank_score") or c.get("similarity") or 0,
        reverse=True,
    )
    return merged[: settings.retrieval_top_k]
