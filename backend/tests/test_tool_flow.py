"""Module 7: the not-found → one document → web steps, tool gating and attribution in stream_chat."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.services import llm, subagents


def _chunk(text=None, tool_call=None):
    delta = SimpleNamespace(content=text, tool_calls=[tool_call] if tool_call else None)
    return SimpleNamespace(choices=[SimpleNamespace(delta=delta)], usage=None)


def _call(name, args):
    fn = SimpleNamespace(name=name, arguments=json.dumps(args))
    return SimpleNamespace(index=0, id="call_1", function=fn, model_extra={})


def run(monkeypatch, rounds, *, results=(), text="What is the dental policy?", **kw):
    """Run stream_chat with scripted model rounds. Returns (events, model calls, search filters)."""
    calls, filters_seen = [], []

    async def fake_complete(client, model, messages, tools, tool_choice=None, **_):
        calls.append({"messages": [dict(m) for m in messages], "tools": tools, "tool_choice": tool_choice})
        for c in rounds.pop(0):
            yield c

    async def fake_decompose(client, model, query, n=3):
        return [query]

    async def fake_parallel(db, settings, queries, filters, **_):
        filters_seen.append(filters)
        return list(results)

    monkeypatch.setattr(llm, "_complete", fake_complete)
    monkeypatch.setattr(subagents, "decompose_query", fake_decompose)
    monkeypatch.setattr(subagents, "parallel_search", fake_parallel)
    settings = kw.pop("settings", None) or SimpleNamespace(llm_model="m", subagent_model="", subagent_count=1)
    db = kw.pop("db", None) or object()

    async def go():
        return [ev async for ev in llm.stream_chat(
            None, settings, kw.pop("history", []), text, thread_id="t", user_id="u", db=db,
            search=lambda q, f=None: [], **kw)]

    return asyncio.run(go()), calls, filters_seen


def _done(events):
    return next(e["data"] for e in events if e["event"] == "done")


def _answer(events):
    return "".join(e["data"]["text"] for e in events if e["event"] == "delta")


def _tool_names(tools):
    return [t["function"]["name"] for t in tools or []]


def test_web_tool_hidden_unless_allowed(monkeypatch):
    events, calls, _ = run(monkeypatch, [[_chunk("Hello!")]], text="hi",
                           web_search=lambda q: [])
    assert "web_search" not in _tool_names(calls[0]["tools"])
    assert "web_search" not in calls[0]["messages"][0]["content"]
    assert "next" not in _done(events)


def test_empty_search_offers_document_pick(monkeypatch):
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "dental policy"}))],
              [_chunk("This is not in your documents.")]]
    events, _, _ = run(monkeypatch, rounds)
    assert _done(events)["next"] == {"step": "pick_document"}
    assert _answer(events).endswith(llm.PICK_DOCUMENT_PROMPT)


def test_only_filename_forces_filter_then_offers_web(monkeypatch):
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "dental", "filename": "other.pdf"}))],
              [_chunk("Not in the handbook.")]]
    events, _, filters = run(monkeypatch, rounds, only_filename="handbook.pdf")
    assert filters[0].filename == "handbook.pdf"
    assert _done(events)["next"] == {"step": "offer_web", "filename": "handbook.pdf"}
    assert _answer(events).endswith(llm.WEB_OFFER)


def test_found_results_mean_no_offer(monkeypatch):
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "pto"}))], [_chunk("24 days.")]]
    hit = [{"filename": "handbook.pdf", "similarity": 0.8, "content": "24 days of PTO"}]
    events, _, _ = run(monkeypatch, rounds, results=hit, text="How much PTO?")
    done = _done(events)
    assert "next" not in done and done["sources"] == ["handbook.pdf"]
    assert _answer(events) == "24 days."


def test_passages_found_but_answer_says_not_found_offers_web(monkeypatch):
    # Live case: searching one document returns its (unrelated) passages; the answer says it isn't there.
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "dental"}))],
              [_chunk("Your documents do not contain any information about dental insurance.\n\n")]]
    hit = [{"filename": "handbook.pdf", "similarity": 0.5, "content": "Expenses policy"}]
    events, _, _ = run(monkeypatch, rounds, results=hit, only_filename="handbook.pdf")
    assert _done(events)["next"] == {"step": "offer_web", "filename": "handbook.pdf"}
    assert _answer(events).endswith("dental insurance.\n\n" + llm.WEB_OFFER)  # no extra blank lines


def _raw(index=None, id=None, name=None, args=None, extra=None):
    fn = SimpleNamespace(name=name, arguments=args)
    return SimpleNamespace(index=index, id=id, function=fn, model_extra={"extra_content": extra} if extra else {})


def _acc(*deltas):
    calls = {}
    for d in deltas:
        llm._accumulate_tool_calls(SimpleNamespace(choices=[SimpleNamespace(
            delta=SimpleNamespace(tool_calls=[d]))]), calls)
    return [(c["id"], c["name"], c["arguments"]) for _, c in sorted(calls.items())]


def test_parallel_calls_without_index_stay_separate():
    # Live bug: Gemini streams two parallel calls with index=None -> merged into "search_documentssearch_documents"
    out = _acc(_raw(id="a", name="search_documents", args='{"query": "remote work"}'),
               _raw(id="b", name="search_documents", args='{"query": "Alice tea party"}'))
    assert out == [("a", "search_documents", '{"query": "remote work"}'),
                   ("b", "search_documents", '{"query": "Alice tea party"}')]


def test_one_call_streamed_in_pieces_is_joined():
    out = _acc(_raw(id="a", name="search_documents", args='{"query": '), _raw(args='"pto"}'))
    assert out == [("a", "search_documents", '{"query": "pto"}')]
    # OpenAI-style indexed deltas are unchanged
    assert _acc(_raw(index=0, id="a", name="x", args="{"), _raw(index=1, id="b", name="y", args="{}"),
                _raw(index=0, args="}")) == [("a", "x", "{}"), ("b", "y", "{}")]


def test_two_parallel_searches_in_one_round(monkeypatch):
    two = SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=[
        _raw(id="a", name="search_documents", args='{"query": "remote work"}'),
        _raw(id="b", name="search_documents", args='{"query": "Alice tea party"}')]))], usage=None)
    hit = [{"filename": "handbook.pdf", "similarity": 0.8, "content": "2 remote days"}]
    events, calls, _ = run(monkeypatch, [[two], [_chunk("Two remote days; the Hatter.")]], results=hit,
                           text="Remote work rules, and who does Alice meet?")
    assistant = calls[1]["messages"][-3]
    assert [tc["function"]["name"] for tc in assistant["tool_calls"]] == ["search_documents"] * 2
    assert [m["tool_call_id"] for m in calls[1]["messages"][-2:]] == ["a", "b"]
    assert _answer(events) == "Two remote days; the Hatter."


def test_blank_answer_after_search_still_says_not_found(monkeypatch):
    # Live case (gemini-3.1-flash-lite): three rounds of searching one document, then no text at all.
    # Plan 14 adds one tool-free recovery call after the blank round; here it is blank too.
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "dental"}))], [_chunk("")], [_chunk("")]]
    hit = [{"filename": "handbook.pdf", "similarity": 0.5, "content": "Expenses policy"}]
    events, _, _ = run(monkeypatch, rounds, results=hit, only_filename="handbook.pdf")
    assert _done(events)["next"] == {"step": "offer_web", "filename": "handbook.pdf"}
    assert _answer(events) == "I couldn't find this in handbook.pdf. " + llm.WEB_OFFER


def test_first_round_requires_a_tool_for_real_questions(monkeypatch):
    rounds = [[_chunk(tool_call=_call("search_documents", {"query": "capital"}))], [_chunk("Not in your documents.")]]
    _, calls, _ = run(monkeypatch, rounds, text="What is the capital of Australia?")
    assert calls[0]["tool_choice"] == "required"
    assert calls[1]["tool_choice"] is None  # later rounds may answer


def test_small_talk_is_not_forced_to_search(monkeypatch):
    _, calls, _ = run(monkeypatch, [[_chunk("Hello! How can I help?")]], text="hi")
    assert calls[0]["tool_choice"] is None


@pytest.mark.parametrize("text,small", [
    ("hi", True), ("Hey there!", True), ("thanks", True), ("Thank you so much!", True),
    ("what can you do?", True), ("good morning", True),
    ("What is the capital of Australia?", False), ("hi, what is my PTO?", False), ("help me find my resume", False),
])
def test_is_small_talk(text, small):
    assert llm.is_small_talk(text) is small


@pytest.mark.parametrize("answer,found", [
    ("The handbook does not mention dental insurance.", True),
    ("I couldn't find anything about pets in your documents.", True),
    ("Dental insurance is not covered in the handbook.", True),
    # live answer from gemini-3.1-flash-lite (long, so only the first sentence counts)
    ("Information regarding Brightwater's dental insurance policy is not contained in the available documents. "
     "The Brightwater Labs Employee Handbook 2026 covers topics such as Paid Time Off, Parental Leave, Remote "
     "Work, Expenses, Learning Budget, Code of Conduct, Information Security, Performance Reviews, Sick Leave, "
     "and Probation, but it does not mention dental insurance.", True),
    ("Alice meets the Hatter, the March Hare and the Dormouse.", False),
    ("You get 24 days of PTO per year. " + "Details follow. " * 30 + "It does not mention rollover.", False),
])
def test_says_not_found(answer, found):
    assert llm.says_not_found(answer) is found


def test_allowed_web_adds_url_sources(monkeypatch):
    rounds = [[_chunk(tool_call=_call("web_search", {"query": "dental insurance basics"}))],
              [_chunk("From the web: ...")]]
    web = [{"title": "A", "url": "https://example.org/dental", "content": "x"}]
    events, calls, _ = run(monkeypatch, rounds, allow_web=True, web_search=lambda q: web)
    assert _tool_names(calls[0]["tools"]) == ["web_search"]  # documents were already checked
    assert "From the web" in calls[0]["messages"][0]["content"]
    done = _done(events)
    assert done["sources"] == ["https://example.org/dental"] and "next" not in done
    assert any(e["event"] == "tool_call" and e["data"]["name"] == "web_search" for e in events)


def test_allow_web_without_provider_says_unavailable(monkeypatch):
    events, calls, _ = run(monkeypatch, [[_chunk("Web search is not configured.")]], allow_web=True)
    assert "web_search" not in _tool_names(calls[0]["tools"])
    assert "not configured" in calls[0]["messages"][0]["content"]


def test_follow_up_steps_skip_sql_shortcut(monkeypatch):
    # "recent" would normally trigger the keyword shortcut; a follow-up step must not
    events, calls, _ = run(monkeypatch, [[_chunk("From the web: ...")]], text="What is the most recent policy?",
                           allow_web=True, web_search=lambda q: [], sql_query=lambda s: "[]")
    assert not any(e["event"] == "tool_call" and e["data"].get("shortcut") for e in events)
    assert calls[0]["tools"] == [t for t in calls[0]["tools"] if t["function"]["name"] == "web_search"]


def test_query_data_attributed_to_library(monkeypatch):
    rounds = [[_chunk(tool_call=_call("query_data", {"question": "resumes?",
                                                    "sql": "select filename from documents"}))],
              [_chunk("You have 2 resumes.")]]
    events, _, _ = run(monkeypatch, rounds, text="Which documents are resumes?",
                       sql_query=lambda s: '[{"filename": "a.pdf"}]')
    assert _done(events)["sources"] == [llm.LIBRARY_SOURCE]


def test_rejected_sql_not_attributed(monkeypatch):
    rounds = [[_chunk(tool_call=_call("query_data", {"question": "x", "sql": "select * from chunks"}))],
              [_chunk("I couldn't run that.")]]
    events, _, _ = run(monkeypatch, rounds, text="Which documents are resumes?",
                       sql_query=lambda s: "Query rejected: Only the documents table can be queried")
    assert _done(events)["sources"] == []


@pytest.mark.parametrize("reply,ok", [
    ("yes", True), ("Yes please", True), ("ok", True), ("search the web", True),
    ("can you check online for it?", True), ("no thanks", False), ("what about my resume?", False),
])
def test_web_consent_after_offer(reply, ok):
    history = [{"role": "user", "content": "dental?"},
               {"role": "assistant", "content": f"Not in the handbook.\n\n{llm.WEB_OFFER}"}]
    assert llm.web_consent(history, reply) is ok


def test_web_consent_needs_the_offer():
    history = [{"role": "assistant", "content": "Your PTO is 24 days."}]
    assert not llm.web_consent(history, "yes")
    assert not llm.web_consent([], "search the web")


# ---------------------------------------------------------------- plan 15: analyze_document

from tests.test_doc_agent import CHUNKS, DOCS, FakeDB  # noqa: E402

DOC_SETTINGS = dict(llm_model="m", subagent_model="", subagent_count=1, doc_agent_enabled=True,
                    doc_agent_model="", doc_agent_max_rounds=3, doc_agent_inline_chars=60000,
                    doc_agent_part_chars=12000, doc_agent_max_parts_read=14, doc_agent_report_chars=4000)


def _db():
    # the run() helper chats as user "u"; the shared fixture's documents belong to "u1"
    return FakeDB([{**d, "user_id": "u"} if d["user_id"] == "u1" else d for d in DOCS], CHUNKS)


def _doc_settings(**kw):
    return SimpleNamespace(**{**DOC_SETTINGS, **kw})


def _analyze(filename="brightwater_employee_handbook.pdf", task="Summarize it", reason="Needs the whole handbook"):
    return _chunk(tool_call=SimpleNamespace(index=0, id="ad1", function=SimpleNamespace(
        name="analyze_document", arguments=json.dumps({"filename": filename, "task": task, "reason": reason})),
        model_extra={}))


def test_analyze_document_offered_only_when_enabled(monkeypatch):
    _, calls, _ = run(monkeypatch, [[_chunk("ok")]], text="hi", settings=_doc_settings(),
                      filenames=["a.pdf", "b.pdf"])
    tools = {t["function"]["name"]: t for t in calls[0]["tools"]}
    assert "analyze_document" in tools
    assert tools["analyze_document"]["function"]["parameters"]["properties"]["filename"]["enum"] == ["a.pdf", "b.pdf"]
    _, calls, _ = run(monkeypatch, [[_chunk("ok")]], text="hi", settings=_doc_settings(doc_agent_enabled=False))
    assert "analyze_document" not in _tool_names(calls[0]["tools"])
    _, calls, _ = run(monkeypatch, [[_chunk("ok")]], text="hi", settings=_doc_settings(), allow_web=True,
                      web_search=lambda q: [])
    assert _tool_names(calls[0]["tools"]) == ["web_search"]


def test_every_tool_requires_a_reason():
    for t in llm.make_tools(None, web=True, doc_agent=True, filenames=["a.pdf"]):
        params = t["function"]["parameters"]
        assert "reason" in params["required"] and params["properties"]["reason"]["type"] == "string"


def test_analyze_document_relays_nested_events_and_keeps_document_out(monkeypatch):
    rounds = [[_analyze()], [_chunk("Covers paid time off and sick leave.")], [_chunk("Summary: PTO and sick leave.")]]
    events, calls, _ = run(monkeypatch, rounds, text="Summarize the handbook", settings=_doc_settings(),
                           db=_db())
    kinds = [(e["event"], e["data"].get("status") or e["data"].get("kind")) for e in events if e["event"] != "delta"]
    i_start = kinds.index(("tool_call", "searching"))
    i_end = kinds.index(("tool_call", "completed"))
    nested = [e["data"] for e in events if e["event"] == "subagent"]
    assert [n["kind"] for n in nested] == ["start", "done"]
    assert all(n["parent_id"] == "ad1" for n in nested)
    assert all("_filename" not in n for n in nested)  # private keys are not relayed
    assert i_start < kinds.index(("subagent", "start")) < kinds.index(("subagent", "done")) < i_end
    first = next(e["data"] for e in events if e["event"] == "tool_call")
    assert first["reason"] == "Needs the whole handbook" and first["id"] == "ad1"
    # the main model's next request has the report, not the document text
    main_next = calls[2]["messages"]
    tool_msg = main_next[-1]["content"]
    assert tool_msg.startswith("Report from the document sub-agent on brightwater_employee_handbook.pdf")
    assert "Covers paid time off" in tool_msg
    assert not any("Paid time off rules." in str(m.get("content")) for m in main_next)
    assert _done(events)["sources"] == ["brightwater_employee_handbook.pdf"] and "next" not in _done(events)


def test_analyze_document_uses_only_filename(monkeypatch):
    rounds = [[_analyze(filename="something_else.pdf")], [_chunk("Alice meets the Hatter.")], [_chunk("The Hatter.")]]
    events, calls, _ = run(monkeypatch, rounds, text="Who does Alice meet?", settings=_doc_settings(),
                           db=_db(), only_filename="alice_in_wonderland_carroll.pdf")
    assert "Alice meets the Hatter." in calls[1]["messages"][1]["content"]  # sub-agent read the picked file
    assert _done(events)["sources"] == ["alice_in_wonderland_carroll.pdf"]


def test_loose_filename_resolved_and_not_found_report_offers_web(monkeypatch):
    rounds = [[_analyze(filename="Brightwater handbook", task="dental insurance")],
              [_chunk("The document does not mention dental insurance.")],
              [_chunk("The handbook does not mention dental insurance.")]]
    events, _, _ = run(monkeypatch, rounds, text="Does the handbook cover dental insurance?",
                       settings=_doc_settings(), db=_db())
    assert _done(events)["next"] == {"step": "offer_web", "filename": "brightwater_employee_handbook.pdf"}


def test_unknown_document_is_not_a_source(monkeypatch):
    rounds = [[_analyze(filename="nope.pdf")], [_chunk("I couldn't find that document.")]]
    events, calls, _ = run(monkeypatch, rounds, text="Summarize nope", settings=_doc_settings(),
                           db=_db())
    assert "Document not found: nope.pdf" in calls[1]["messages"][-1]["content"]
    assert _done(events)["sources"] == []


def test_analyze_reason_is_redacted(monkeypatch):
    rounds = [[_analyze(reason="Bob wants it")], [_chunk("Report.")], [_chunk("Answer.")]]
    events, _, _ = run(monkeypatch, rounds, text="Summarize the handbook", settings=_doc_settings(),
                       db=_db(), redact_names={"Bob"})
    first = next(e["data"] for e in events if e["event"] == "tool_call")
    assert "Bob" not in first["reason"]
