"""Module 6: measure retrieval quality per search mode, without the chat model.

    python -m evals.retrieval_check            # all cases in evals/cases.jsonl
    python -m evals.retrieval_check --limit 5 --json

For each fact case (expects a source and an answer), each mode is scored on:
  source hit@k  - the expected filename is among the k returned chunks
  answer hit@k  - some returned chunk contains every `must_contain` group
  MRR           - 1 / rank of the first answer-bearing chunk (0 when none)
Modes: vector (keyword arm off), keyword (vector arm off), hybrid, hybrid+rerank (when enabled).

For calibrating RETRIEVAL_MIN_SIMILARITY it also prints the cosine similarity of each fact
case's answer-bearing chunk and the top similarity for each should-abstain case.

Auth as in run_eval: EVAL_ACCESS_TOKEN, else EVAL_EMAIL / EVAL_PASSWORD from backend/.env.
Needs migration 0009 (arm switches). Embeddings only: no LLM calls.
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

from app.config import get_settings
from app.db import user_client
from app.services import retrieval
from app.services.embeddings import embed_texts
from evals.checks import contains_groups
from evals.run_eval import get_token, resolve_cases_path, verify_user
from evals.schema import load_cases

REPORTS_DIR = Path(__file__).with_name("reports")
MODES = {
    "vector": dict(use_vector=True, use_keyword=False, rerank=False),
    "keyword": dict(use_vector=False, use_keyword=True, rerank=False),
    "hybrid": dict(use_vector=True, use_keyword=True, rerank=False),
    "hybrid+rerank": dict(use_vector=True, use_keyword=True, rerank=True),
}


def answer_rank(chunks: list[dict], groups: list[list[str]]) -> int | None:
    """1-based rank of the first chunk containing every group, or None."""
    for i, c in enumerate(chunks, start=1):
        if contains_groups(c.get("content") or "", groups)[0]:
            return i
    return None


def score_mode(rows: list[dict]) -> dict:
    n = len(rows) or 1
    return {
        "source_hit": sum(r["source_hit"] for r in rows) / n,
        "answer_hit": sum(r["answer_rank"] is not None for r in rows) / n,
        "mrr": sum(1 / r["answer_rank"] for r in rows if r["answer_rank"]) / n,
    }


def suggest_floor(answer_sims: list[float], abstain_tops: list[float]) -> dict:
    """Highest floor that keeps every answer chunk, and how many abstain cases it empties."""
    if not answer_sims:
        return {"floor": 0.0, "reason": "no answer chunks found"}
    floor = round(max(min(answer_sims) - 0.02, 0.0), 2)
    emptied = sum(t < floor for t in abstain_tops)
    return {"floor": floor, "lowest_answer_sim": round(min(answer_sims), 3),
            "abstain_cases_emptied": emptied, "abstain_cases": len(abstain_tops)}


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument("--cases", help="cases file (.jsonl or .csv); default evals/cases.jsonl")
    p.add_argument("--limit", type=int)
    p.add_argument("--json", action="store_true", help="also write a JSON report to evals/reports/")
    p.add_argument("--rerank-delay", type=float, default=6.5,
                   help="seconds between Cohere calls (trial keys allow 10/min); 0 for production keys")
    args = p.parse_args(argv)

    base = get_settings()
    # Measure the raw arms: no similarity floor
    settings = base.model_copy(update={"retrieval_min_similarity": 0.0})
    token = get_token(settings)
    verify_user(token, settings)
    db = user_client(settings, token)

    cases = load_cases(resolve_cases_path(args.cases))
    fact = [c for c in cases if c.expect.source and c.expect.must_contain and not c.expect.should_abstain]
    abstain = [c for c in cases if c.expect.should_abstain]
    if args.limit:
        fact, abstain = fact[: args.limit], abstain[: args.limit]
    modes = {m: o for m, o in MODES.items() if m != "hybrid+rerank" or settings.reranker_enabled}

    questions = [c.question for c in fact + abstain]
    vectors = embed_texts(settings, questions)
    vec_of = dict(zip(questions, vectors))
    k = settings.retrieval_top_k

    per_mode: dict[str, list[dict]] = {m: [] for m in modes}
    answer_sims: list[float] = []
    for case in fact:
        for mode, opts in modes.items():
            if opts["rerank"] and args.rerank_delay:
                time.sleep(args.rerank_delay)
            try:
                chunks = retrieval.search_with_vector(db, settings, case.question, vec_of[case.question], **opts)
            except Exception as exc:
                if "use_vector" in str(exc) or "PGRST202" in str(exc):
                    raise SystemExit("hybrid_search_chunks has no arm switches: run "
                                     "supabase/migrations/0009_hybrid_search_v2.sql first.")
                raise
            rank = answer_rank(chunks, case.expect.must_contain)
            per_mode[mode].append({
                "case": case.id, "source_hit": case.expect.source in {c["filename"] for c in chunks},
                "answer_rank": rank, "files": [c["filename"] for c in chunks],
            })
            if mode == "vector" and rank:
                answer_sims.append(chunks[rank - 1]["similarity"])

    abstain_tops: list[dict] = []
    for case in abstain:
        chunks = retrieval.search_with_vector(db, settings, case.question, vec_of[case.question], **MODES["vector"])
        abstain_tops.append({"case": case.id, "top_similarity": chunks[0]["similarity"] if chunks else None})

    summary = {m: score_mode(rows) for m, rows in per_mode.items()}
    floor = suggest_floor(answer_sims, [a["top_similarity"] or 0.0 for a in abstain_tops])

    print(f"\nRetrieval check: {len(fact)} fact cases, {len(abstain)} should-abstain cases, k={k}\n")
    print(f"{'mode':<15}{'source hit@k':>14}{'answer hit@k':>14}{'MRR':>8}")
    for m, s in summary.items():
        print(f"{m:<15}{s['source_hit'] * 100:>13.0f}%{s['answer_hit'] * 100:>13.0f}%{s['mrr']:>8.2f}")

    print("\nPer case (answer rank by mode; '-' = not in top k)")
    print(f"{'case':<26}" + "".join(f"{m:>15}" for m in modes))
    for i, case in enumerate(fact):
        print(f"{case.id:<26}" + "".join(f"{per_mode[m][i]['answer_rank'] or '-':>15}" for m in modes))

    print("\nSimilarity calibration (vector arm)")
    print(f"  answer-bearing chunk similarity: {sorted(round(s, 3) for s in answer_sims)}")
    print(f"  should-abstain top similarity:   "
          f"{sorted(round(a['top_similarity'], 3) for a in abstain_tops if a['top_similarity'] is not None)}")
    print(f"  suggested RETRIEVAL_MIN_SIMILARITY: {floor}")

    if args.json:
        REPORTS_DIR.mkdir(exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
        out = REPORTS_DIR / f"retrieval-{stamp}.json"
        out.write_text(json.dumps({"k": k, "summary": summary, "per_mode": per_mode,
                                   "abstain": abstain_tops, "floor": floor}, indent=2), encoding="utf-8")
        print(f"\nReport: {out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
