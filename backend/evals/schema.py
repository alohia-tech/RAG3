"""Pydantic models for eval cases, judge verdicts and results (plan 12)."""
from __future__ import annotations

from pathlib import Path
from typing import Literal

from pydantic import BaseModel, Field

Category = Literal["answerable", "not_in_docs", "false_premise", "fake_entity", "numeric_trap", "routing_trap"]
CATEGORIES: tuple[str, ...] = ("answerable", "not_in_docs", "false_premise", "fake_entity",
                               "numeric_trap", "routing_trap")
# Categories where a concrete fact is expected (they count towards accuracy)
FACT_CATEGORIES = {"answerable", "numeric_trap", "routing_trap"}

CASES_PATH = Path(__file__).with_name("cases.jsonl")


class Expect(BaseModel):
    must_contain: list[list[str]] = []   # every group must match; any string within a group matches
    must_not_contain: list[str] = []     # e.g. the false number from a false-premise question
    should_abstain: bool = False         # correct behaviour: "this is not in the documents"
    source: str | None = None            # filename that must appear in the done-event sources
    reference: str                       # short correct answer, shown to the judge


class EvalCase(BaseModel):
    id: str
    category: Category
    question: str
    expect: Expect


class JudgeVerdict(BaseModel):
    correct: bool                         # matches the reference (abstaining is correct when expected)
    faithful: bool                        # every factual claim is supported by the tool context
    unsupported_claims: list[str] = []    # claims missing from the context: the hallucinations
    abstained: bool = False
    reason: str = ""


class RuleResult(BaseModel):
    passed: bool
    missing: list[list[str]] = []
    forbidden_found: list[str] = []
    abstained: bool = False
    source_ok: bool | None = None         # None when the case names no source
    notes: list[str] = []


class CaseResult(BaseModel):
    case_id: str
    category: str
    question: str
    answer: str = ""
    sources: list[str] = []
    tools_used: list[str] = []
    routed_to_sql_shortcut: bool = False
    context_chars: int = 0
    context: list[dict] = []              # [{"tool", "text"}], what the model was given
    latency_s: float = 0.0
    error: str | None = None
    rules: RuleResult | None = None
    judge: JudgeVerdict | None = None
    judge_error: str | None = None

    @property
    def correct(self) -> bool:
        """Rules pass, and the judge (when it ran) agrees."""
        if self.error or not self.rules or not self.rules.passed:
            return False
        return self.judge.correct if self.judge else True

    @property
    def hallucinated(self) -> bool:
        if self.judge and not self.judge.faithful:
            return True
        return bool(self.rules and self.rules.notes and "expected abstention" in self.rules.notes)


class CategoryScore(BaseModel):
    total: int
    correct: int


class RunSummary(BaseModel):
    run_id: str
    cases: int
    errors: int
    accuracy: float | None = Field(None, description="fact categories: rules pass and judge says correct")
    hallucination_rate: float | None = None
    abstention_recall: float | None = None    # abstained when it should have
    false_refusals: int = 0                   # abstained on a fact question
    citation_rate: float | None = None
    median_latency_s: float | None = None
    by_category: dict[str, CategoryScore] = {}
    failing: list[str] = []
    judged: bool = False


def load_cases(path: Path = CASES_PATH) -> list[EvalCase]:
    """Load cases from .jsonl (the built-in set) or .csv (your own questions)."""
    path = Path(path)
    if path.suffix.lower() == ".csv":
        return load_csv_cases(path)
    cases = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        if line.strip():
            try:
                cases.append(EvalCase.model_validate_json(line))
            except Exception as exc:
                raise ValueError(f"{path.name} line {n}: {exc}") from exc
    return cases


# ---------- CSV: your own questions ----------
# Columns (header row required; only question + expected_answer are mandatory):
#   question         what to ask
#   expected_answer  the correct answer in your words (the AI judge compares against it);
#                    for not_in_docs questions, e.g. "Not in my documents"
#   keywords         optional exact checks: ';' separates required facts, '|' separates accepted
#                    alternatives, e.g. "60 days|sixty days; notice"
#   not_in_docs      yes/no: the correct behaviour is to say it is not in the documents
#   source           optional filename that must be cited, e.g. "Offer Letter.pdf"
#   id, category     optional (category: one of CATEGORIES)
CSV_COLUMNS = ("id", "category", "question", "expected_answer", "keywords", "not_in_docs", "source")
_YES = {"yes", "y", "true", "1", "x"}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252"):   # Excel saves either
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("latin-1")


def parse_keywords(cell: str) -> list[list[str]]:
    groups = []
    for group in (cell or "").split(";"):
        alts = [a.strip() for a in group.split("|") if a.strip()]
        if alts:
            groups.append(alts)
    return groups


def load_csv_cases(path: Path) -> list[EvalCase]:
    return parse_csv_cases(Path(path).read_bytes(), Path(path).name)


def parse_csv_cases(data: bytes, name: str = "upload.csv") -> list[EvalCase]:
    """Parse your own questions from CSV bytes (file or upload). Errors name the row."""
    import csv
    import io

    reader = csv.DictReader(io.StringIO(_decode(data)))
    headers = {(h or "").strip().lower() for h in (reader.fieldnames or [])}
    missing = {"question", "expected_answer"} - headers
    if missing:
        raise ValueError(f"{name}: missing column(s) {', '.join(sorted(missing))}. "
                         f"Expected header: {','.join(CSV_COLUMNS)}")
    cases: list[EvalCase] = []
    seen: set[str] = set()
    for n, raw in enumerate(reader, 2):   # row 1 is the header
        row = {(k or "").strip().lower(): (v or "").strip() for k, v in raw.items()}
        if not any(row.values()):
            continue
        where = f"{name} row {n}"
        if not row.get("question") or not row.get("expected_answer"):
            raise ValueError(f"{where}: question and expected_answer are required")
        abstain = row.get("not_in_docs", "").lower() in _YES
        category = row.get("category") or ("not_in_docs" if abstain else "answerable")
        if category not in CATEGORIES:
            raise ValueError(f"{where}: unknown category '{category}' (use one of {', '.join(CATEGORIES)})")
        case_id = row.get("id") or f"row{n}"
        if case_id in seen:
            raise ValueError(f"{where}: duplicate id '{case_id}'")
        seen.add(case_id)
        cases.append(EvalCase(
            id=case_id, category=category, question=row["question"],
            expect=Expect(must_contain=[] if abstain else parse_keywords(row.get("keywords", "")),
                          should_abstain=abstain, source=row.get("source") or None,
                          reference=row["expected_answer"]),
        ))
    if not cases:
        raise ValueError(f"{name}: no questions found")
    return cases
