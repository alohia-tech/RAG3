"""Plan 14: no keyword shortcut, blank-reply recovery with a flattened tool-free call, never a blank answer."""
from types import SimpleNamespace

from app.services import llm
from evals.run_eval import token_expires_soon
from tests.test_tool_flow import _answer, _call, _chunk, _done, run

HIT = [{"filename": "handbook.pdf", "similarity": 0.8, "content": "Full-time staff get 24 days of PTO."}]


def _search():
    return [_chunk(tool_call=_call("search_documents", {"query": "PTO", "reason": "find PTO"}))]


def _malformed():
    """Gemini's blank reply: no text, no tool call, finish_reason MALFORMED_FUNCTION_CALL."""
    choice = SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=None),
                             finish_reason="function_call_filter: MALFORMED_FUNCTION_CALL")
    return [SimpleNamespace(choices=[choice], usage=None)]


def _no_tool_messages(messages):
    return all(m.get("role") != "tool" and not m.get("tool_calls") for m in messages)


# ------------------------------------------------------------- task 1: shortcut removed

def test_document_question_with_how_many_goes_through_tools(monkeypatch):
    sql_runs = []
    rounds = [_search(), [_chunk("Employees get 24 days of PTO (handbook.pdf).")]]
    events, calls, _ = run(monkeypatch, rounds, results=HIT, text="How many days of PTO do employees get?",
                           sql_query=lambda s: sql_runs.append(s) or "[]")
    assert not hasattr(llm, "_DATA_INTENT")
    assert sql_runs == [] and calls[0]["tools"] and calls[0]["tool_choice"] == "required"
    assert not any(e["event"] == "tool_call" and e["data"].get("shortcut") for e in events)
    assert "24 days" in _answer(events) and _done(events)["sources"] == ["handbook.pdf"]


def test_library_question_uses_query_data_tool(monkeypatch):
    rounds = [[_chunk(tool_call=_call("query_data", {"question": "count", "sql": "select count(*) from documents",
                                                    "reason": "count documents"}))],
              [_chunk("You have 2 documents.")]]
    events, calls, _ = run(monkeypatch, rounds, text="How many documents do I have?",
                           sql_query=lambda s: '[{"count": 2}]')
    assert "query_data" in [t["function"]["name"] for t in calls[0]["tools"]]
    assert _done(events)["sources"] == [llm.LIBRARY_SOURCE]


# ------------------------------------------------------------- task 2/3: detection + flattened recovery

def test_flatten_for_final_drops_tool_messages():
    messages = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": "earlier"}, {"role": "assistant", "content": "earlier answer"},
        {"role": "user", "content": "How much PTO?"},
        {"role": "assistant", "content": None, "tool_calls": [
            {"id": "c1", "type": "function", "function": {"name": "search_documents", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "[handbook.pdf] 24 days of PTO"},
    ]
    out = llm._flatten_for_final(messages, base_len=4)
    assert _no_tool_messages(out) and out[:3] == messages[:3] and len(out) == 4
    last = out[-1]
    assert last["role"] == "user" and "How much PTO?" in last["content"]
    assert "[search_documents]" in last["content"] and "24 days of PTO" in last["content"]
    assert llm.FINAL_INSTRUCTION in last["content"]
    assert "no tool results" in llm._flatten_for_final(messages[:4], 4)[-1]["content"]


def test_finish_reason_helper():
    assert "MALFORMED" in llm._finish_reason(_malformed()[0])
    assert llm._finish_reason(SimpleNamespace(choices=[], usage={})) == ""
    assert llm._finish_reason(_chunk("x")) == ""


def test_blank_reply_after_search_recovers_with_flat_call(monkeypatch):
    rounds = [_search(), _malformed(), [_chunk("Employees get 24 days of PTO.")]]
    events, calls, _ = run(monkeypatch, rounds, results=HIT, text="What PTO do employees get?")
    assert len(calls) == 3
    final = calls[2]
    assert final["tools"] is None and _no_tool_messages(final["messages"])
    assert "24 days of PTO" in final["messages"][-1]["content"]
    assert _answer(events) == "Employees get 24 days of PTO."
    assert not any(e["event"] == "error" for e in events)


def test_tool_rounds_used_up_ends_with_flat_call(monkeypatch):
    rounds = [_search() for _ in range(llm.MAX_TOOL_ROUNDS)] + [[_chunk("24 days.")]]
    events, calls, _ = run(monkeypatch, rounds, results=HIT, text="What PTO do employees get?")
    assert len(calls) == llm.MAX_TOOL_ROUNDS + 1
    assert all(c["tools"] for c in calls[:-1])
    assert calls[-1]["tools"] is None and _no_tool_messages(calls[-1]["messages"])
    assert _answer(events) == "24 days."


def test_tool_results_reported_once_with_recovery(monkeypatch):
    seen = []
    rounds = [_search(), _malformed(), [_chunk("24 days.")]]
    run(monkeypatch, rounds, results=HIT, text="What PTO?", on_tool_result=lambda n, t: seen.append(n))
    assert seen == ["search_documents"]


# ------------------------------------------------------------- task 4: never blank

def test_all_blank_with_results_falls_back_to_module7_offer(monkeypatch):
    # Module 7 counts a blank answer after a search as "not found": the user gets the offer, not a blank bubble
    rounds = [_search(), _malformed(), _malformed()]
    events, _, _ = run(monkeypatch, rounds, results=HIT, text="What PTO do employees get?")
    assert _answer(events).startswith("I couldn't find this in your documents.")
    assert _done(events)["next"]["step"] == "pick_document"


def test_all_blank_without_any_offer_sends_error(monkeypatch):
    # No document search happened (only query_data), so there is no not-found offer → a visible error
    q = [_chunk(tool_call=_call("query_data", {"question": "c", "sql": "select count(*) from documents",
                                              "reason": "r"}))]
    events, _, _ = run(monkeypatch, [q, _malformed(), _malformed()], text="How many documents do I have?",
                       sql_query=lambda s: '[{"count": 2}]')
    assert [e["data"]["message"] for e in events if e["event"] == "error"] == [llm.EMPTY_ANSWER_ERROR]
    assert _answer(events) == "" and events[-1]["event"] == "done"


def test_all_blank_with_empty_search_says_not_found(monkeypatch):
    rounds = [_search(), _malformed(), _malformed()]
    events, _, _ = run(monkeypatch, rounds, results=[], text="What is the dental policy?")
    assert _answer(events).startswith("I couldn't find this in your documents.")
    assert _done(events)["next"]["step"] == "pick_document"
    assert not any(e["event"] == "error" for e in events)


def test_blank_after_empty_search_with_no_offer_uses_fixed_reply(monkeypatch):
    # Web mode: no next-step offer, every document search came back empty → the fixed not-found reply
    rounds = [_search(), _malformed(), _malformed()]
    monkeypatch.setattr(llm, "next_step", lambda *a, **k: None)
    events, _, _ = run(monkeypatch, rounds, results=[], text="What is the dental policy?")
    assert _answer(events) == llm.NOT_FOUND_REPLY
    assert not any(e["event"] == "error" for e in events)


def test_small_talk_unchanged(monkeypatch):
    events, calls, _ = run(monkeypatch, [[_chunk("Hello!")]], text="hi")
    assert len(calls) == 1 and calls[0]["tool_choice"] is None and _answer(events) == "Hello!"


# ------------------------------------------------------------- eval CLI token refresh

def _jwt(exp):
    import base64
    import json
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"h.{body}.s"


def test_token_expires_soon():
    assert token_expires_soon(_jwt(1000), now=950)
    assert not token_expires_soon(_jwt(1000), now=500)
    assert not token_expires_soon("not-a-jwt")
