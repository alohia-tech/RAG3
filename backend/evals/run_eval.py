"""CLI: python -m evals.run_eval [--cases FILE] [--category X] [--ids a,b] [--no-judge] [--web] [--sleep 4] [--limit N]

--cases takes the built-in cases.jsonl (default) or your own CSV; see cases_template.csv.

Auth (never hardcoded): EVAL_ACCESS_TOKEN (a Supabase JWT from a logged-in session), otherwise
EVAL_EMAIL + EVAL_PASSWORD from backend/.env, which you fill in yourself.
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials

from app.auth import get_current_user
from app.config import get_settings
from app.db import user_client
from app.services import llm as svc
from app.services.chat_context import build_turn_tools
from evals.runner import EvalContext, run_case, summarize
from evals.schema import CASES_PATH, CATEGORIES, CaseResult, EvalCase, RunSummary, load_cases

REPORTS_DIR = Path(__file__).with_name("reports")


def resolve_cases_path(arg: str | None) -> Path:
    if not arg:
        return CASES_PATH
    p = Path(arg)
    if p.is_absolute() or p.exists():
        return p
    alt = Path(__file__).parent / arg
    return alt if alt.exists() else p


def select_cases(cases: list[EvalCase], category: str | None, ids: str | None, limit: int | None) -> list[EvalCase]:
    if category:
        cases = [c for c in cases if c.category == category]
    if ids:
        wanted = [i.strip() for i in ids.split(",") if i.strip()]
        unknown = set(wanted) - {c.id for c in cases}
        if unknown:
            raise SystemExit(f"Unknown case ids: {', '.join(sorted(unknown))}")
        cases = [c for c in cases if c.id in wanted]
    return cases[:limit] if limit else cases


def get_token(settings) -> str:
    token = os.getenv("EVAL_ACCESS_TOKEN", "").strip()
    if token:
        return token
    if settings.eval_email and settings.eval_password:
        from supabase import create_client
        sb = create_client(settings.supabase_url, settings.supabase_anon_key)
        session = sb.auth.sign_in_with_password({"email": settings.eval_email, "password": settings.eval_password})
        return session.session.access_token
    raise SystemExit("No credentials: set EVAL_ACCESS_TOKEN, or EVAL_EMAIL and EVAL_PASSWORD in backend/.env")


def token_expires_soon(token: str, margin_s: int = 120, now: float | None = None) -> bool:
    """True when the JWT's `exp` is within `margin_s` seconds (plan 14: long runs hit "JWT expired").
    Reads the payload without verifying it; a token we can't read counts as not expiring."""
    import base64
    import time
    try:
        payload = token.split(".")[1]
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
        return float(claims["exp"]) - (time.time() if now is None else now) < margin_s
    except (IndexError, KeyError, TypeError, ValueError):
        return False


def verify_user(token: str, settings) -> str:
    try:
        user = get_current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=token), settings)
    except HTTPException:
        raise SystemExit("Token rejected (expired or invalid). Get a fresh one and retry.")
    return user.id


def _pct(x: float | None) -> str:
    return "n/a" if x is None else f"{x * 100:.0f}%"


def render_markdown(summary: RunSummary, results: list[CaseResult], args: dict) -> str:
    lines = [
        f"# Eval run {summary.run_id}", "",
        f"Options: {args}", "",
        "| Metric | Value |", "|---|---|",
        f"| Cases | {summary.cases} (errors: {summary.errors}) |",
        f"| Accuracy (fact questions) | {_pct(summary.accuracy)} |",
        f"| Hallucination rate | {_pct(summary.hallucination_rate)} |",
        f"| Abstention recall | {_pct(summary.abstention_recall)} |",
        f"| False refusals | {summary.false_refusals} |",
        f"| Citation rate | {_pct(summary.citation_rate)} |",
        f"| Median latency | {summary.median_latency_s} s |",
        f"| Judge | {'on' if summary.judged else 'off (rules only)'} |",
        "", "## By category", "", "| Category | Correct |", "|---|---|",
    ]
    for cat in CATEGORIES:
        s = summary.by_category.get(cat)
        if s:
            lines.append(f"| {cat} | {s.correct}/{s.total} |")
    lines += ["", "## Cases", "", "| Case | Result | Notes |", "|---|---|---|"]
    for r in results:
        notes = []
        if r.error:
            notes.append(f"error: {r.error[:120]}")
        if r.rules:
            notes += r.rules.notes
        if r.routed_to_sql_shortcut:
            notes.append("routed to SQL shortcut")
        if r.judge and r.judge.unsupported_claims:
            notes.append("unsupported: " + "; ".join(r.judge.unsupported_claims)[:200])
        if r.judge_error:
            notes.append(f"judge error: {r.judge_error[:100]}")
        lines.append(f"| {r.case_id} | {'PASS' if r.correct else 'FAIL'} | {', '.join(notes).replace('|', '/')} |")
    return "\n".join(lines) + "\n"


def print_summary(summary: RunSummary) -> None:
    print(f"\nRun {summary.run_id}: {summary.cases} cases, {summary.errors} errors")
    print(f"  Accuracy (fact questions) {_pct(summary.accuracy)}")
    print(f"  Hallucination rate        {_pct(summary.hallucination_rate)}")
    print(f"  Abstention recall         {_pct(summary.abstention_recall)}")
    print(f"  False refusals            {summary.false_refusals}")
    print(f"  Citation rate             {_pct(summary.citation_rate)}")
    print(f"  Median latency            {summary.median_latency_s} s")
    for cat in CATEGORIES:
        s = summary.by_category.get(cat)
        if s:
            print(f"    {cat:<14} {s.correct}/{s.total}")
    if summary.failing:
        print(f"  Failing: {', '.join(summary.failing)}")


async def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="python -m evals.run_eval", description=__doc__.splitlines()[0])
    p.add_argument("--cases", help="your own questions: a .csv (see evals/cases_template.csv) or .jsonl; "
                                   "relative paths are looked up in the current folder, then in evals/")
    p.add_argument("--category", choices=CATEGORIES)
    p.add_argument("--ids", help="comma-separated case ids")
    p.add_argument("--limit", type=int)
    p.add_argument("--no-judge", action="store_true", help="rule checks only (no extra LLM calls)")
    # Web search is off by default (plan 14): with it on, Module 7 treats the turn as "the user agreed
    # to the web" and offers only web_search, so document questions get answered from the internet.
    p.add_argument("--web", action="store_true", help="answer with the web_search tool only (Module 7 web step)")
    p.add_argument("--no-web", action="store_true", help=argparse.SUPPRESS)  # old flag; web is off by default
    p.add_argument("--sleep", type=float, default=4.0, help="seconds between cases (rate limits)")
    args = p.parse_args(argv)

    cases_path = resolve_cases_path(args.cases)
    try:
        all_cases = load_cases(cases_path)
    except (ValueError, OSError) as exc:
        raise SystemExit(f"Could not load cases: {exc}")
    cases = select_cases(all_cases, args.category, args.ids, args.limit)
    if not cases:
        raise SystemExit("No cases selected")
    print(f"Cases: {cases_path} ({len(cases)} selected)")
    if args.no_judge and any(not c.expect.must_contain and not c.expect.should_abstain for c in cases):
        print("Note: some questions have no keywords; with --no-judge they are only checked for "
              "'not a refusal' and the cited source. Run without --no-judge to grade the answer itself.")

    settings = get_settings()
    svc.configure_tracing(settings)
    token = get_token(settings)
    user_id = verify_user(token, settings)
    db = user_client(settings, token)

    run_id = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    judge_model = None if args.no_judge else (settings.eval_judge_model or settings.llm_model)
    ctx = EvalContext(client=svc.make_client(settings), settings=settings, user_id=user_id, db=db,
                      tools=build_turn_tools(db, settings, user_id, web=args.web),
                      run_id=run_id, judge_model=judge_model)

    results: list[CaseResult] = []
    can_sign_in = bool(settings.eval_email and settings.eval_password) and not os.getenv("EVAL_ACCESS_TOKEN", "").strip()
    for i, case in enumerate(cases, 1):
        if can_sign_in and token_expires_soon(token):
            token = get_token(settings)          # sign in again; rebuild everything that holds the token
            ctx.db = user_client(settings, token)
            ctx.tools = build_turn_tools(ctx.db, settings, user_id, web=args.web)
            print("(refreshed the login token)", flush=True)
        r = await run_case(case, ctx, langsmith_extra={
            "metadata": {"eval_run": run_id, "case_id": case.id, "category": case.category},
            "tags": ["eval"]})
        results.append(r)
        verdict = "PASS" if r.correct else "FAIL"
        extra = f" [{r.error}]" if r.error else (f" {r.rules.notes}" if r.rules and r.rules.notes else "")
        print(f"[{i}/{len(cases)}] {verdict} {case.id} ({r.latency_s}s){extra}", flush=True)
        if i < len(cases) and args.sleep > 0:
            await asyncio.sleep(args.sleep)

    summary = summarize(run_id, cases, results, judged=judge_model is not None)
    REPORTS_DIR.mkdir(exist_ok=True)
    opts = {k: v for k, v in vars(args).items() if v not in (None, False)}
    opts["cases"] = str(cases_path)
    report = {"summary": summary.model_dump(), "options": opts,
              "results": [r.model_dump() for r in results]}
    (REPORTS_DIR / f"{run_id}.json").write_text(json.dumps(report, indent=2, ensure_ascii=False),
                                               encoding="utf-8")
    (REPORTS_DIR / f"{run_id}.md").write_text(render_markdown(summary, results, opts), encoding="utf-8")
    print_summary(summary)
    print(f"\nReport: {REPORTS_DIR / (run_id + '.md')}")
    return 0


if __name__ == "__main__":
    if sys.platform == "win32":
        sys.stdout.reconfigure(encoding="utf-8")
    sys.exit(asyncio.run(main()))
