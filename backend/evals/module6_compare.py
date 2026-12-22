"""Module 6 before/after comparison on hand-picked questions (no LLM, no Cohere calls).

    python -m evals.module6_compare

BEFORE keyword arm (0006): websearch_to_tsquery -> every query word must be in the chunk (AND).
AFTER  keyword arm (0009): plainto_tsquery with | -> any query word may match (OR), ranked by ts_rank_cd.
The BEFORE arm is reproduced with PostgREST's websearch text search on chunks.content_ts, which
runs the same websearch_to_tsquery('english', ...) as 0006.

For every question it prints:
  kw before / kw after   chunks the keyword arm matched (capped at 50) and whether one holds the answer
  vector rank            rank of the answer chunk in vector-only search (top 10)
  hybrid rank            rank of the answer chunk in the new hybrid search (top 10)
"""
from __future__ import annotations

import sys

from app.config import get_settings
from app.db import user_client
from app.services import retrieval
from app.services.embeddings import embed_texts
from evals.run_eval import get_token, verify_user

# (label, question, phrase that marks the answer-bearing chunk; None = should find nothing relevant)
CASES: list[tuple[str, str, str | None]] = [
    # A. Natural-language questions: the old AND-ed keyword arm usually matched nothing
    ("natural", "How many days of paid time off do full-time Brightwater employees accrue per year?", "24"),
    ("natural", "How much vacation time does a full-timer build up over a year?", "24"),
    ("natural", "Can I carry unused leave into next year, and until when?", "31 March"),
    ("natural", "How many days a week are staff allowed to work from home?", "remote"),
    ("natural", "Who does Alice meet at the Mad Tea-Party?", "Hatter"),
    # B. Rare exact terms: vector search misses them, the keyword arm finds them
    ("exact", "hearthrug", "HEARTHRUG"),
    ("exact", "fender", "FENDER"),
    ("exact", "marmalade", "MARMALADE"),
    ("exact", "Who is addressed as living on the hearthrug near the fender?", "HEARTHRUG"),
    # C. Off-topic: nothing relevant should rank (compare top similarity)
    ("off-topic", "What does Brightwater's dental insurance plan cover?", None),
    ("off-topic", "How much does the company contribute to my 401k?", None),
    ("off-topic", "Can I bring my dog to the office?", None),
]


def _norm(text: str) -> str:
    return " ".join((text or "").lower().split())  # PDF text breaks lines mid-phrase ("31\nMarch")


def rank_of(chunks: list[dict], phrase: str) -> int | None:
    p = _norm(phrase)
    return next((i for i, c in enumerate(chunks, 1) if p in _norm(c.get("content") or "")), None)


def main() -> int:
    s = get_settings().model_copy(update={"retrieval_min_similarity": 0.0, "retrieval_top_k": 10})
    token = get_token(s)
    verify_user(token, s)
    db = user_client(s, token)
    vectors = embed_texts(s, [q for _, q, _ in CASES])

    print(f"{'type':<10}{'question':<62}{'kw before':>11}{'kw after':>11}{'vector':>8}{'hybrid':>8}")
    for (label, q, phrase), v in zip(CASES, vectors):
        before = (db.table("chunks").select("content")
                  .text_search("content_ts", q, options={"type": "web_search", "config": "english"})
                  .limit(50).execute().data or [])
        after = retrieval.search_with_vector(db, s, q, v, rerank=False, limit=50, use_vector=False)
        vec = retrieval.search_with_vector(db, s, q, v, rerank=False, use_keyword=False)
        hyb = retrieval.search_with_vector(db, s, q, v, rerank=False)

        def kw(rows):
            if not phrase:
                return f"{len(rows)}"
            return f"{len(rows)}{' ✓' if rank_of(rows, phrase) else ' ✗'}"

        if phrase:
            vr, hr = rank_of(vec, phrase) or "-", rank_of(hyb, phrase) or "-"
        else:  # off-topic: show the best similarity instead of a rank
            vr = f"{max((c['similarity'] for c in vec), default=0):.2f}"
            hr = f"{max((c['similarity'] for c in hyb), default=0):.2f}"
        short = q if len(q) <= 60 else q[:57] + "..."
        print(f"{label:<10}{short:<62}{kw(before):>11}{kw(after):>11}{vr:>8}{hr:>8}")

    print("\nkw columns: matching chunks (max 50), ✓ = one of them holds the answer.")
    print("vector/hybrid: rank of the answer chunk in the top 10 ('-' = missing);"
          " off-topic rows show the best cosine similarity instead.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
