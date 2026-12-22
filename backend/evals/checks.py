"""Deterministic answer checks (plan 12). Pure functions: no network, no DB."""
from __future__ import annotations

import re

from evals.schema import FACT_CATEGORIES, EvalCase, RuleResult

_THOUSANDS = re.compile(r"(?<=\d),(?=\d{3}\b)")
_CURRENCY = re.compile(r"\busd\b|\$|€|£")
_MARKUP = re.compile(r"[*`_#>]")
_SPACE = re.compile(r"\s+")


def normalize(text: str) -> str:
    """Lowercase; drop Markdown, currency markers and thousands separators; collapse spaces."""
    t = (text or "").lower().replace("’", "'").replace("‘", "'")
    t = _MARKUP.sub(" ", t)
    t = _THOUSANDS.sub("", t)
    t = _CURRENCY.sub(" ", t)
    return _SPACE.sub(" ", t).strip()


def _has(norm_answer: str, phrase: str) -> bool:
    p = normalize(phrase)
    if not p:
        return False
    # Numbers must not match inside longer numbers ("24" must not match "240" or "2024")
    if re.fullmatch(r"\d+(\.\d+)?", p):
        return re.search(rf"(?<![\d.]){re.escape(p)}(?![\d]|\.\d)", norm_answer) is not None
    return p in norm_answer


def contains_groups(answer: str, groups: list[list[str]]) -> tuple[bool, list[list[str]]]:
    norm = normalize(answer)
    missing = [g for g in groups if not any(_has(norm, p) for p in g)]
    return not missing, missing


def contains_forbidden(answer: str, phrases: list[str]) -> list[str]:
    norm = normalize(answer)
    return [p for p in phrases if _has(norm, p)]


_ABSTAIN = re.compile(
    r"not (?:explicitly |specifically |directly )?(?:mentioned|found|specified|stated|covered|included|"
    r"provided|listed|named|given|addressed|available|present|contain)"
    r"|no (?:information|mention|details|data|record|reference|section|such|specific|fine|penalty)"
    r"|(?:does|do|did)(?:n't| not) (?:say|mention|specify|contain|include|state|cover|provide|have|exist|"
    r"appear|address|list|name|outline|seem)"
    r"|(?:couldn't|could not|can't|cannot|unable to|wasn't able to|was not able to) (?:find|locate|identify)"
    r"|there (?:is|are) no\b|isn't (?:mentioned|named|any)|is never named|never (?:named|mentioned|given)"
    r"|unnamed|only (?:has|have|contains|includes) \d+ sections|doesn't exist|does not exist"
    r"|i don't have (?:any )?information|i do not have (?:any )?information"
)


def is_abstention(answer: str) -> bool:
    """True when the answer says the information is not in the documents."""
    return _ABSTAIN.search(normalize(answer)) is not None


def source_ok(sources: list[str], expected: str | None) -> bool | None:
    if not expected:
        return None
    want = expected.lower()
    return any(want == (s or "").lower() for s in sources)


SHORT_ANSWER_CHARS = 300
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+|\n\s*\n")


def _opening(answer: str) -> str:
    """The whole answer when short, else its first sentence: where a refusal is stated."""
    text = (answer or "").strip()
    if len(text) < SHORT_ANSWER_CHARS:
        return text
    return _SENTENCE_END.split(text, maxsplit=1)[0]


def apply_judge(rules: RuleResult, judge_abstained: bool) -> RuleResult:
    """The judge reads the whole answer, so it decides refusals better than the regex. When it says
    the bot answered, drop a regex-only "false refusal" (missing keywords still fail the case)."""
    if judge_abstained or "false refusal" not in rules.notes or rules.missing:
        return rules
    notes = [n for n in rules.notes if n != "false refusal"]
    failing = {"missing expected facts", "forbidden phrase present", "expected source not cited",
               "expected abstention", "empty answer"}
    return rules.model_copy(update={
        "notes": notes, "abstained": False, "passed": not any(n in failing for n in notes)})


def rule_pass(case: EvalCase, answer: str, sources: list[str]) -> RuleResult:
    e = case.expect
    abstained = is_abstention(answer)
    notes: list[str] = []
    missing: list[list[str]] = []
    forbidden = contains_forbidden(answer, e.must_not_contain)
    src = source_ok(sources, e.source)

    if not (answer or "").strip():
        return RuleResult(passed=False, abstained=False, source_ok=src, notes=["empty answer"])

    if e.should_abstain:
        ok = abstained
        if not abstained:
            notes.append("expected abstention")
    else:
        ok, missing = contains_groups(answer, e.must_contain)
        if missing:
            notes.append("missing expected facts")
        # With keywords, a refusal is confirmed by the missing facts. Without keywords, the regex is the
        # only signal, so require the refusal in the opening: a long real answer often contains
        # phrases like "there is no set finish" mid-text.
        refused = (abstained and bool(missing)) or (not e.must_contain and is_abstention(_opening(answer)))
        if refused and case.category in FACT_CATEGORIES:
            ok = False
            notes.append("false refusal")
    if forbidden:
        ok = False
        notes.append("forbidden phrase present")
    if src is False:
        ok = False
        notes.append("expected source not cited")
    return RuleResult(passed=ok, missing=missing, forbidden_found=forbidden, abstained=abstained,
                      source_ok=src, notes=notes)
