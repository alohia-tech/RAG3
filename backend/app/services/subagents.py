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
    rerank_query: Optional[str] = None,
) -> list[dict]:
    """Batch-embed all sub-queries in one API call, then run N Supabase lookups in parallel.

    This avoids hitting the embedding API rate limit while still fanning out the
    (I/O-bound) database queries for true parallelism.

    With the reranker on, each sub-query fetches `retrieval_candidates` rows, the lists are
    merged, and the merged pool is reranked ONCE against `rerank_query` (the model's original
    search query; first sub-query when omitted): one Cohere call per search, not one per sub-query.
    """
    if not sub_queries:
        return []

    # Batch all embeddings in a single API call — no rate-limit risk
    vectors = await asyncio.to_thread(embed_texts, settings, sub_queries)

    async def _search_one(query: str, vector: list[float]) -> list[dict]:
        # One retry: Supabase sometimes drops a pooled connection ("Server disconnected",
        # ConnectionTerminated). Without it a dropped connection looks like "nothing found".
        for attempt in (1, 2):
            try:
                return await asyncio.to_thread(
                    retrieval.search_with_vector, db, settings, query, vector, filters,
                    rerank=False, limit=pool,
                )
            except Exception as exc:
                if attempt == 2:
                    log.warning("Sub-agent search failed for %r: %s", query, exc)
                    return []
                await asyncio.sleep(0.5)
        return []

    rerank = settings.reranker_enabled
    pool = settings.retrieval_candidates if rerank else settings.retrieval_top_k
    all_results_nested = await asyncio.gather(
        *[_search_one(sq, vec) for sq, vec in zip(sub_queries, vectors)]
    )
    merged = merge_results(all_results_nested, pool)
    if rerank and merged:
        return await asyncio.to_thread(
            retrieval._rerank, merged, rerank_query or sub_queries[0], settings
        )
    return merged[: settings.retrieval_top_k]


def merge_results(result_lists: list[list[dict]], top_k: int, k: int = 60) -> list[dict]:
    """Reciprocal-rank merge of the sub-query result lists (Module 6).

    Each list is already in best-first order (RRF or reranker), so a chunk scores
    sum(1 / (k + rank)) over the lists it appears in. Scores from different lists
    (similarity, rrf_score, rerank_score) are not comparable, so only positions are used.
    Ties break on the best rerank_score, then the best rrf_score. Chunks without an id
    cannot be deduplicated and are appended after the ranked ones.
    """
    score: dict[str, float] = {}
    best: dict[str, dict] = {}
    no_id_chunks: list[dict] = []
    for results in result_lists:
        for rank, chunk in enumerate(results, start=1):
            cid = chunk.get("id")
            if cid is None:
                no_id_chunks.append(chunk)
                continue
            score[cid] = score.get(cid, 0.0) + 1.0 / (k + rank)
            prev = best.get(cid)
            if prev is None or _quality(chunk) > _quality(prev):
                best[cid] = chunk

    ranked = sorted(best, key=lambda cid: (score[cid], _quality(best[cid])), reverse=True)
    merged = [best[cid] for cid in ranked] + no_id_chunks
    return merged[:top_k]


def _quality(chunk: dict) -> tuple[float, float]:
    return (chunk.get("rerank_score") or 0.0, chunk.get("rrf_score") or 0.0)
