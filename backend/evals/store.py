"""Pure helpers for the eval page (plan 13): validation, progress, summaries and CSV export. No DB."""
from __future__ import annotations

import csv
import io

from pydantic import ValidationError

from evals.runner import summarize
from evals.schema import CaseResult, EvalCase, RunSummary

MAX_CASES = 100
MAX_QUESTION_CHARS = 1_000
MAX_REFERENCE_CHARS = 2_000
MAX_NAME_CHARS = 100
MAX_STORED_CONTEXT_CHARS = 20_000


def validate_cases(raw: list) -> list[EvalCase]:
    """Validate cases sent by the page; enforce limits and make ids unique. Raises ValueError."""
    if not isinstance(raw, list) or not raw:
        raise ValueError("Add at least one question")
    if len(raw) > MAX_CASES:
        raise ValueError(f"At most {MAX_CASES} questions per set ({len(raw)} given)")
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for i, item in enumerate(raw, 1):
        try:
            if isinstance(item, dict) and not item.get("id"):
                item = {**item, "id": f"q{i}"}
            case = EvalCase.model_validate(item)
        except ValidationError as exc:
            first = exc.errors()[0]
            field = ".".join(str(p) for p in first.get("loc", ()))
            raise ValueError(f"Question {i}: {field} {first.get('msg', 'is invalid')}") from exc
        q, ref = case.question.strip(), case.expect.reference.strip()
        if not q or not ref:
            raise ValueError(f"Question {i}: question and expected answer are required")
        if len(q) > MAX_QUESTION_CHARS:
            raise ValueError(f"Question {i}: question is longer than {MAX_QUESTION_CHARS} characters")
        if len(ref) > MAX_REFERENCE_CHARS:
            raise ValueError(f"Question {i}: expected answer is longer than {MAX_REFERENCE_CHARS} characters")
        case.question, case.expect.reference = q, ref
        if case.expect.should_abstain:
            case.expect.must_contain = []
        base, n = case.id.strip()[:60] or f"q{i}", 2
        case.id = base
        while case.id in seen:
            case.id, n = f"{base}-{n}", n + 1
        seen.add(case.id)
        cases.append(case)
    return cases


def validate_name(name: str | None, default: str) -> str:
    name = (name or "").strip() or default
    return name[:MAX_NAME_CHARS]


def next_index(total: int, done: set[int] | list[int]) -> int | None:
    done = set(done)
    return next((i for i in range(total) if i not in done), None)


def trim_result(result: CaseResult) -> dict:
    """CaseResult as JSON for storage, with tool context capped."""
    data = result.model_dump()
    budget = MAX_STORED_CONTEXT_CHARS
    trimmed = []
    for c in data.get("context") or []:
        text = c.get("text") or ""
        if budget <= 0:
            break
        trimmed.append({**c, "text": text[:budget]})
        budget -= len(text)
    data["context"] = trimmed
    return data


def results_from_rows(rows: list[dict]) -> list[CaseResult]:
    return [CaseResult.model_validate(r["result"]) for r in sorted(rows, key=lambda r: r["case_index"])]


def summary_from_rows(run_id: str, cases: list[EvalCase], rows: list[dict], judged: bool) -> RunSummary:
    return summarize(run_id, cases, results_from_rows(rows), judged)


def _notes(r: CaseResult) -> str:
    notes = []
    if r.error:
        notes.append(f"error: {r.error}")
    if r.rules:
        notes += r.rules.notes
    if r.routed_to_sql_shortcut:
        notes.append("routed to SQL shortcut")
    if r.judge and r.judge.unsupported_claims:
        notes.append("unsupported: " + "; ".join(r.judge.unsupported_claims))
    if r.judge_error:
        notes.append(f"judge error: {r.judge_error}")
    return "; ".join(notes)


def results_to_csv(cases: list[EvalCase], rows: list[dict]) -> str:
    by_index = {r["case_index"]: CaseResult.model_validate(r["result"]) for r in rows}
    out = io.StringIO()
    w = csv.writer(out)
    w.writerow(["#", "question", "expected_answer", "result", "answer", "sources", "notes", "judge_reason",
                "latency_s"])
    for i, case in enumerate(cases):
        r = by_index.get(i)
        if r is None:
            w.writerow([i + 1, case.question, case.expect.reference, "not run", "", "", "", "", ""])
            continue
        verdict = "error" if r.error else ("pass" if r.correct else "fail")
        w.writerow([i + 1, case.question, case.expect.reference, verdict, r.answer, "; ".join(r.sources),
                    _notes(r), r.judge.reason if r.judge else "", r.latency_s])
    return out.getvalue()
