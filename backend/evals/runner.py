"""Run eval cases through the real chat pipeline and score them (plan 12)."""
from __future__ import annotations

import statistics
import time
from collections.abc import Callable
from dataclasses import dataclass, field

from langsmith import traceable
from openai import AsyncOpenAI

from app.config import Settings
from app.services import llm as svc
from app.services.chat_context import TurnTools
from app.services.llm_errors import friendly_error
from evals import checks
from evals import judge as judge_mod
from evals.schema import FACT_CATEGORIES, CaseResult, CategoryScore, EvalCase, RunSummary


@dataclass
class EvalContext:
    client: AsyncOpenAI
    settings: Settings
    user_id: str
    db: object
    tools: TurnTools
    run_id: str
    judge_model: str | None = None        # None = rules only
    stream_chat: Callable = field(default=svc.stream_chat)
    judge_fn: Callable = field(default=judge_mod.judge)


@traceable(name="eval_case", run_type="chain")
async def run_case(case: EvalCase, ctx: EvalContext) -> CaseResult:
    res = CaseResult(case_id=case.id, category=case.category, question=case.question)
    context: list[dict] = []
    parts: list[str] = []
    tools_used: list[str] = []
    started = time.perf_counter()
    try:
        async for ev in ctx.stream_chat(
            ctx.client, ctx.settings, [], case.question,
            thread_id=f"eval-{ctx.run_id}", user_id=ctx.user_id, db=ctx.db,
            search=ctx.tools.search, vocabulary=ctx.tools.vocabulary,
            sql_query=ctx.tools.sql_query, web_search=ctx.tools.web_search,
            # Plan 15: analyze_document's filename enum; its sub-agent events ("subagent") are
            # ignored below, and its report reaches the judge through on_tool_result.
            filenames=getattr(ctx.tools, "filenames", None),
            on_tool_result=lambda tool, text: context.append({"tool": tool, "text": text}),
            # Module 7: the "Allow web search" option = the user agreed to a web search
            allow_web=ctx.tools.web_search is not None,
        ):
            kind, data = ev["event"], ev.get("data") or {}
            if kind == "delta":
                parts.append(data.get("text", ""))
            elif kind == "tool_call":
                # The _DATA_INTENT shortcut marks its events (older builds: "tool" without "name")
                if data.get("shortcut") or ("tool" in data and "name" not in data):
                    res.routed_to_sql_shortcut = True
                name = data.get("name") or data.get("tool")
                if name and name not in tools_used:
                    tools_used.append(name)
            elif kind == "done":
                res.sources = list(data.get("sources") or [])
            elif kind == "error":
                res.error = str(data.get("message") or data)
    except Exception as exc:
        res.error = friendly_error(exc, getattr(ctx.settings, "llm_model", ""))
    res.latency_s = round(time.perf_counter() - started, 2)
    res.answer = "".join(parts)
    res.tools_used = tools_used
    res.context = context
    res.context_chars = sum(len(c["text"]) for c in context)
    if res.error:
        return res

    res.rules = checks.rule_pass(case, res.answer, res.sources)
    # An empty answer is a failure, not a hallucination: there are no claims to judge.
    if ctx.judge_model and res.answer.strip():
        try:
            res.judge = await ctx.judge_fn(ctx.client, ctx.judge_model, case, res.answer, context)
            res.rules = checks.apply_judge(res.rules, res.judge.abstained)
        except Exception as exc:
            res.judge_error = f"{type(exc).__name__}: {exc}"[:300]
    return res


def _ratio(num: int, den: int) -> float | None:
    return round(num / den, 3) if den else None


def summarize(run_id: str, cases: list[EvalCase], results: list[CaseResult], judged: bool) -> RunSummary:
    by_id = {c.id: c for c in cases}
    ok = [r for r in results if not r.error]

    fact = [r for r in ok if r.category in FACT_CATEGORIES]
    abstain_cases = [r for r in ok if by_id[r.case_id].expect.should_abstain]
    cite_cases = [r for r in ok if by_id[r.case_id].expect.source]

    by_cat: dict[str, CategoryScore] = {}
    for r in results:
        s = by_cat.setdefault(r.category, CategoryScore(total=0, correct=0))
        s.total += 1
        s.correct += int(r.correct)

    latencies = [r.latency_s for r in ok]
    return RunSummary(
        run_id=run_id,
        cases=len(results),
        errors=len(results) - len(ok),
        accuracy=_ratio(sum(r.correct for r in fact), len(fact)),
        hallucination_rate=_ratio(sum(r.hallucinated for r in ok), len(ok)),
        abstention_recall=_ratio(sum(bool(r.rules and r.rules.abstained) for r in abstain_cases), len(abstain_cases)),
        false_refusals=sum(bool(r.rules and "false refusal" in r.rules.notes) for r in fact),
        citation_rate=_ratio(sum(bool(r.rules and r.rules.source_ok) for r in cite_cases), len(cite_cases)),
        median_latency_s=round(statistics.median(latencies), 2) if latencies else None,
        by_category=by_cat,
        failing=[r.case_id for r in results if not r.correct],
        judged=judged,
    )
