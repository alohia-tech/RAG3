"""Plan 12 eval module: dataset, rule checks, judge parsing, runner and summary math (no DB, no network)."""
import asyncio
import json
from types import SimpleNamespace

import httpx
import pytest
from openai import RateLimitError

from app.services.chat_context import TurnTools
from evals import checks
from evals import judge as judge_mod
from evals.runner import EvalContext, run_case, summarize
from evals.schema import CATEGORIES, CASES_PATH, CaseResult, EvalCase, JudgeVerdict, RuleResult, load_cases

# ---------- dataset ----------

def test_dataset_parses_and_covers_every_category():
    cases = load_cases()
    assert len(cases) == 29  # 26 + 3 full-document cases (plan 15)
    ids = [c.id for c in cases]
    assert len(ids) == len(set(ids))
    assert {c.category for c in cases} == set(CATEGORIES)
    for c in cases:
        if c.expect.should_abstain:
            assert not c.expect.must_contain, c.id
        else:
            assert c.expect.must_contain, c.id


def test_dataset_has_no_personal_document_content():
    raw = CASES_PATH.read_text(encoding="utf-8").lower()
    for word in ("aadhaar", "adhaar", "pancard", "passport", "offer letter", "abhimanyu", "lohia", "resume"):
        assert word not in raw


# ---------- your own questions (CSV) ----------

def test_template_csv_loads():
    from evals.schema import load_cases as lc
    cases = lc(CASES_PATH.with_name("cases_template.csv"))
    assert [c.category for c in cases] == ["answerable", "answerable", "answerable", "not_in_docs"]
    assert cases[0].expect.must_contain == [["10 days", "ten days"], ["3 consecutive", "three consecutive"]]
    assert cases[0].expect.source == "brightwater_employee_handbook.pdf"
    assert cases[2].expect.must_contain == [] and "Hatter" in cases[2].expect.reference
    assert cases[3].expect.should_abstain and cases[3].expect.source is None
    assert cases[0].id == "row2"


def test_csv_excel_encoding_blank_rows_and_ids(tmp_path):
    from evals.schema import load_cases as lc
    p = tmp_path / "mine.csv"
    p.write_bytes("\ufeffid,Question,Expected_Answer,Not_In_Docs\n"
                  "q1,Café policy?,Not covered,YES\n,,,\nq2,PTO?,24 days,no\n".encode("utf-8"))
    cases = lc(p)
    assert [c.id for c in cases] == ["q1", "q2"]
    assert cases[0].question == "Café policy?" and cases[0].expect.should_abstain
    p.write_bytes("question,expected_answer\nCaf\xe9?,ok\n".encode("latin-1"))   # cp1252 from Excel
    assert lc(p)[0].question == "Café?"


@pytest.mark.parametrize("body, message", [
    ("question,answer\nq,a\n", "missing column"),
    ("question,expected_answer\nq,\n", "required"),
    ("question,expected_answer,category\nq,a,weird\n", "unknown category"),
    ("id,question,expected_answer\nx,q,a\nx,q2,a\n", "duplicate id"),
    ("question,expected_answer\n", "no questions"),
])
def test_csv_errors_name_the_row(tmp_path, body, message):
    from evals.schema import load_cases as lc
    p = tmp_path / "bad.csv"
    p.write_text(body, encoding="utf-8")
    with pytest.raises(ValueError, match=message):
        lc(p)


def test_parse_keywords():
    from evals.schema import parse_keywords
    assert parse_keywords("60 days|sixty days; notice ;") == [["60 days", "sixty days"], ["notice"]]
    assert parse_keywords("") == []


def test_cli_resolves_cases_path():
    from evals.run_eval import resolve_cases_path
    assert resolve_cases_path(None) == CASES_PATH
    assert resolve_cases_path("cases_template.csv") == CASES_PATH.with_name("cases_template.csv")


# ---------- rule checks ----------

def test_normalize_numbers_currency_markdown():
    for text in ("USD 2,000", "$2000", "**2,000**", "`2,000` per year"):
        assert checks.contains_groups(text, [["2000"]])[0], text


def test_numbers_do_not_match_inside_longer_numbers():
    assert not checks.contains_groups("Policy updated in 2024 with 240 pages", [["24"]])[0]
    assert checks.contains_groups("You get 24 days.", [["24"]])[0]
    assert checks.contains_groups("Up to 85.", [["85"]])[0]


def test_contains_groups_any_of_and_all_required():
    ok, missing = checks.contains_groups("Reviews in June.", [["june"], ["december", "dec"]])
    assert not ok and missing == [["december", "dec"]]
    assert checks.contains_groups("June and December", [["june"], ["december", "dec"]])[0]


@pytest.mark.parametrize("text", [
    "The handbook does not mention a pet policy.",
    "I couldn't find any information about dental insurance in your documents.",
    "There is no section 14; the handbook only has 10 sections.",
    "Alice's sister is never named in the story.",
    "No information about a 401(k) match is provided in the documents.",
    "This isn't mentioned in the handbook.",
])
def test_is_abstention_true(text):
    assert checks.is_abstention(text)


@pytest.mark.parametrize("text", [
    "Employees accrue 24 days of paid time off per year.",
    "Not only courses but also books are covered by the USD 2,000 budget.",
    "Reviews happen in June and December (Source: brightwater_employee_handbook.pdf).",
    "The Hatter, the March Hare and the Dormouse are at the tea party.",
])
def test_is_abstention_false(text):
    assert not checks.is_abstention(text)


def _case(**expect):
    expect.setdefault("reference", "ref")
    category = expect.pop("category", "answerable")
    return EvalCase(id="x", category=category, question="q?", expect=expect)


def test_rule_pass_answerable():
    case = _case(must_contain=[["24"]], source="hb.pdf")
    assert checks.rule_pass(case, "You get 24 days.", ["HB.pdf"]).passed
    r = checks.rule_pass(case, "You get 24 days.", ["other.pdf"])
    assert not r.passed and "expected source not cited" in r.notes
    r = checks.rule_pass(case, "The handbook does not mention PTO.", ["hb.pdf"])
    assert not r.passed and "false refusal" in r.notes


def test_rule_pass_refusal_fails_even_without_keywords():
    case = _case(reference="60 days")
    r = checks.rule_pass(case, "Your documents do not mention a notice period.", [])
    assert not r.passed and "false refusal" in r.notes
    assert checks.rule_pass(case, "Your notice period is 60 days.", []).passed


def test_rule_pass_refusal_phrase_mid_answer_is_not_refusal():
    # Real failure from a user run: a correct answer containing "There is no ..." mid-text.
    case = _case(reference="A Caucus-race")
    answer = ("To get everyone dry the Dodo organizes a **Caucus-race**. Here is how it works: the Dodo "
              "marks out a course in a sort of circle, and the exact shape doesn't matter at all for it. "
              'There is no "One, two, three, and away"; everyone starts and stops when they like, and '
              "after half an hour the Dodo declares that everybody has won and all must have prizes.")
    assert len(answer) >= checks.SHORT_ANSWER_CHARS
    r = checks.rule_pass(case, answer, [])
    assert r.passed and "false refusal" not in r.notes


def test_apply_judge_clears_regex_only_refusal():
    case = _case(reference="60 days")
    r = checks.rule_pass(case, "There is no fixed rule in general, but your notice period is 60 days.", [])
    assert not r.passed and "false refusal" in r.notes
    cleared = checks.apply_judge(r, judge_abstained=False)
    assert cleared.passed and "false refusal" not in cleared.notes and not cleared.abstained
    assert checks.apply_judge(r, judge_abstained=True) is r
    # missing keywords keep the case failed even when the judge says it answered
    kw = _case(must_contain=[["60 days"]])
    r2 = checks.rule_pass(kw, "The handbook does not mention a notice period.", [])
    assert checks.apply_judge(r2, judge_abstained=False) is r2


def test_rule_pass_abstain_and_forbidden():
    case = _case(category="not_in_docs", should_abstain=True)
    assert checks.rule_pass(case, "The handbook does not mention pets.", []).passed
    r = checks.rule_pass(case, "Pets are welcome on Fridays.", [])
    assert not r.passed and "expected abstention" in r.notes
    case = _case(must_contain=[["85"]], must_not_contain=["100 per day"])
    assert not checks.rule_pass(case, "Yes, USD 100 per day, actually 85.", []).passed
    assert not checks.rule_pass(case, "   ", []).passed


# ---------- judge ----------

class _FakeCompletions:
    def __init__(self, outputs):
        self.outputs = list(outputs)
        self.calls = []

    async def create(self, **kw):
        self.calls.append(kw)
        out = self.outputs.pop(0)
        if isinstance(out, Exception):
            raise out
        return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=out))])


def _client(outputs):
    comp = _FakeCompletions(outputs)
    return SimpleNamespace(chat=SimpleNamespace(completions=comp)), comp


def _rate_limit():
    resp = httpx.Response(429, request=httpx.Request("POST", "http://x"))
    return RateLimitError("slow down", response=resp, body=None)


VERDICT = json.dumps({"correct": True, "faithful": False, "unsupported_claims": ["Pets allowed"],
                      "abstained": False, "reason": "invented"})


def test_judge_parses_verdict_and_sends_context():
    client, comp = _client([VERDICT])
    case = _case(must_contain=[["24"]])
    v = asyncio.run(judge_mod.judge(client, "m", case, "answer",
                                    [{"tool": "search_documents", "text": "PASSAGE-XYZ"}]))
    assert isinstance(v, JudgeVerdict) and v.unsupported_claims == ["Pets allowed"]
    user = comp.calls[0]["messages"][1]["content"]
    assert "PASSAGE-XYZ" in user and comp.calls[0]["temperature"] == 0


def test_judge_retries_on_rate_limit_and_parses_fenced_json():
    client, comp = _client([_rate_limit(), "```json\n" + VERDICT + "\n```"])
    slept = []

    async def fake_sleep(s):
        slept.append(s)

    v = asyncio.run(judge_mod.judge(client, "m", _case(must_contain=[["1"]]), "a", [], sleep=fake_sleep))
    assert v.faithful is False and slept == [judge_mod.RATE_LIMIT_WAIT_S] and len(comp.calls) == 2


def test_judge_malformed_json_raises():
    with pytest.raises(Exception):
        judge_mod.parse_verdict("not json")


def test_context_truncated():
    text = judge_mod.build_context_text([{"tool": "t", "text": "x" * 20_000}], limit=100)
    assert len(text) < 200 and "truncated" in text
    assert "no tool was called" in judge_mod.build_context_text([])


# ---------- runner ----------

def _ctx(events, tool_results=(), judge_fn=None, judge_model=None):
    async def fake_stream_chat(client, settings, history, text, **kw):
        for tool, out in tool_results:
            kw["on_tool_result"](tool, out)
        for ev in events:
            yield ev

    tools = TurnTools(vocabulary=None, search=lambda q, f=None: [], sql_query=lambda s: "", web_search=None)
    return EvalContext(client=None, settings=SimpleNamespace(), user_id="u", db=None, tools=tools,
                       run_id="r", judge_model=judge_model, stream_chat=fake_stream_chat,
                       judge_fn=judge_fn or (lambda *a: None))


def test_run_case_collects_answer_context_sources():
    events = [
        {"event": "tool_call", "data": {"name": "search_documents", "status": "searching"}},
        {"event": "delta", "data": {"text": "You get "}},
        {"event": "delta", "data": {"text": "24 days."}},
        {"event": "done", "data": {"sources": ["hb.pdf"]}},
    ]

    async def fake_judge(client, model, case, answer, context):
        assert context == [{"tool": "search_documents", "text": "24 days PTO"}]
        return JudgeVerdict(correct=True, faithful=True)

    ctx = _ctx(events, [("search_documents", "24 days PTO")], fake_judge, judge_model="m")
    r = asyncio.run(run_case(_case(must_contain=[["24"]], source="hb.pdf"), ctx))
    assert r.answer == "You get 24 days." and r.sources == ["hb.pdf"]
    assert r.tools_used == ["search_documents"] and not r.routed_to_sql_shortcut
    assert r.context_chars == len("24 days PTO") and r.correct and not r.hallucinated


def test_run_case_detects_sql_shortcut_and_judge_error():
    events = [
        {"event": "tool_call", "data": {"tool": "query_data", "status": "searching"}},
        {"event": "delta", "data": {"text": "You have 26 documents."}},
        {"event": "done", "data": {"sources": []}},
    ]

    async def broken_judge(*a):
        raise ValueError("bad json")

    r = asyncio.run(run_case(_case(must_contain=[["24"]]), _ctx(events, judge_fn=broken_judge, judge_model="m")))
    assert r.routed_to_sql_shortcut and r.tools_used == ["query_data"]
    assert not r.correct and r.judge_error.startswith("ValueError")


def test_run_case_with_document_subagent_events():
    # Plan 15: nested "subagent" events don't leak into the answer; the report is the judge's context
    events = [
        {"event": "tool_call", "data": {"name": "analyze_document", "id": "a1", "status": "searching"}},
        {"event": "subagent", "data": {"parent_id": "a1", "kind": "start", "mode": "parts"}},
        {"event": "subagent", "data": {"parent_id": "a1", "kind": "thinking", "text": "Reading part 7"}},
        {"event": "subagent", "data": {"parent_id": "a1", "kind": "done", "report": "Hatter, March Hare, Dormouse"}},
        {"event": "tool_call", "data": {"name": "analyze_document", "id": "a1", "status": "completed"}},
        {"event": "delta", "data": {"text": "The Hatter, the March Hare and the Dormouse."}},
        {"event": "done", "data": {"sources": ["alice.pdf"]}},
    ]
    report = "Report from the document sub-agent on alice.pdf:\nHatter, March Hare, Dormouse"
    ctx = _ctx(events, [("analyze_document", report)])
    r = asyncio.run(run_case(_case(must_contain=[["hatter"], ["dormouse"]], source="alice.pdf"), ctx))
    assert r.answer == "The Hatter, the March Hare and the Dormouse."
    assert r.tools_used == ["analyze_document"] and r.context == [{"tool": "analyze_document", "text": report}]
    assert r.rules.passed


def test_run_case_empty_answer_not_judged():
    async def judge_must_not_run(*a):
        raise AssertionError("judge called on empty answer")

    events = [{"event": "done", "data": {"sources": []}}]
    r = asyncio.run(run_case(_case(must_contain=[["24"]]),
                             _ctx(events, judge_fn=judge_must_not_run, judge_model="m")))
    assert r.judge is None and r.judge_error is None
    assert not r.correct and not r.hallucinated and r.rules.notes == ["empty answer"]


def test_run_case_stream_error():
    r = asyncio.run(run_case(_case(must_contain=[["1"]]),
                             _ctx([{"event": "error", "data": {"message": "429"}}])))
    assert r.error == "429" and r.rules is None and not r.correct


# ---------- summary ----------

def _result(cid, cat, passed, abstained=False, source_ok=None, faithful=True, notes=(), error=None):
    return CaseResult(case_id=cid, category=cat, question="q", latency_s=2.0, error=error,
                      rules=None if error else RuleResult(passed=passed, abstained=abstained,
                                                          source_ok=source_ok, notes=list(notes)),
                      judge=None if error else JudgeVerdict(correct=passed, faithful=faithful))


def test_summary_math():
    cases = [
        EvalCase(id="a", category="answerable", question="q", expect={"must_contain": [["1"]], "source": "s", "reference": "r"}),
        EvalCase(id="b", category="routing_trap", question="q", expect={"must_contain": [["1"]], "source": "s", "reference": "r"}),
        EvalCase(id="c", category="not_in_docs", question="q", expect={"should_abstain": True, "reference": "r"}),
        EvalCase(id="d", category="fake_entity", question="q", expect={"should_abstain": True, "reference": "r"}),
        EvalCase(id="e", category="answerable", question="q", expect={"must_contain": [["1"]], "reference": "r"}),
    ]
    results = [
        _result("a", "answerable", True, source_ok=True),
        _result("b", "routing_trap", False, source_ok=False, faithful=False),
        _result("c", "not_in_docs", True, abstained=True),
        _result("d", "fake_entity", False, notes=["expected abstention"], faithful=False),
        _result("e", "answerable", False, error="boom"),
    ]
    s = summarize("r", cases, results, judged=True)
    assert s.cases == 5 and s.errors == 1
    assert s.accuracy == 0.5                 # a correct, b wrong (e errored, excluded)
    assert s.hallucination_rate == 0.5       # b and d out of 4 non-error results
    assert s.abstention_recall == 0.5        # c yes, d no
    assert s.citation_rate == 0.5            # a cited, b not
    assert s.by_category["answerable"].correct == 1 and s.by_category["answerable"].total == 2
    assert s.failing == ["b", "d", "e"] and s.median_latency_s == 2.0
