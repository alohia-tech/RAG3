"""Plan 15: the full-document sub-agent (doc_agent) — text assembly, parts, and the isolated loop."""
import asyncio
import json
from types import SimpleNamespace

import pytest

from app.services import doc_agent, llm


# ---------------------------------------------------------------- fakes

class Q:
    """Minimal supabase query builder over in-memory rows."""

    def __init__(self, rows):
        self.rows = rows

    def select(self, *_):
        return self

    def eq(self, col, val):
        return Q([r for r in self.rows if r.get(col) == val])

    def order(self, col):
        return Q(sorted(self.rows, key=lambda r: r.get(col) or 0))

    def execute(self):
        return SimpleNamespace(data=self.rows)


class FakeDB:
    def __init__(self, documents, chunks):
        self.tables = {"documents": documents, "chunks": chunks}

    def table(self, name):
        return Q(self.tables[name])


DOCS = [
    {"id": "d1", "user_id": "u1", "filename": "brightwater_employee_handbook.pdf", "status": "completed", "revision": 2},
    {"id": "d2", "user_id": "u1", "filename": "alice_in_wonderland_carroll.pdf", "status": "completed", "revision": 1},
    {"id": "d3", "user_id": "u2", "filename": "other_users_file.pdf", "status": "completed", "revision": 1},
]
CHUNKS = [
    {"document_id": "d1", "revision": 1, "chunk_index": 0, "content": "OLD REVISION TEXT"},
    {"document_id": "d1", "revision": 2, "chunk_index": 1, "content": "Second part about sick leave."},
    {"document_id": "d1", "revision": 2, "chunk_index": 0, "content": "# Handbook\n\nPaid time off rules."},
    {"document_id": "d2", "revision": 1, "chunk_index": 0, "content": "Alice meets the Hatter."},
    {"document_id": "d3", "revision": 1, "chunk_index": 0, "content": "secret"},
]


def settings(**kw):
    base = dict(llm_model="main", subagent_model="", doc_agent_model="", doc_agent_max_rounds=3,
                doc_agent_inline_chars=60000, doc_agent_part_chars=40, doc_agent_max_parts_read=14,
                doc_agent_report_chars=4000)
    base.update(kw)
    return SimpleNamespace(**base)


def text_chunk(text):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=None))], usage=None)


def call_chunk(*calls):
    tcs = [SimpleNamespace(index=None, id=cid, function=SimpleNamespace(name=n, arguments=json.dumps(a)),
                           model_extra={}) for cid, n, a in calls]
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=tcs))], usage=None)


def run_agent(monkeypatch, rounds, *, s=None, filename="brightwater_employee_handbook.pdf", search=None,
              red=lambda t: t, db=None):
    seen = []

    async def fake_complete(client, model, messages, tools, tool_choice=None, **_):
        seen.append({"model": model, "messages": [dict(m) for m in messages], "tools": tools,
                     "tool_choice": tool_choice})
        for c in rounds.pop(0):
            yield c

    monkeypatch.setattr(llm, "_complete", fake_complete)

    async def go():
        return [ev async for ev in doc_agent.run(
            None, s or settings(), db or FakeDB(DOCS, CHUNKS), "u1", filename=filename,
            task="Summarize it", question="Summarize the handbook", search=search, red=red)]
    return asyncio.run(go()), seen


# ---------------------------------------------------------------- task 2: text and parts

def test_join_chunks_drops_overlap_once():
    shared = " ".join(f"w{i}" for i in range(12))
    a = {"chunk_index": 0, "content": "Intro words here. " + shared}
    b = {"chunk_index": 1, "content": shared + " and the new text."}
    joined = doc_agent.join_chunks([b, a])
    assert joined.count(shared) == 1
    assert joined.endswith("and the new text.")


def test_join_chunks_keeps_text_without_overlap_and_skips_empty():
    out = doc_agent.join_chunks([{"chunk_index": 0, "content": "One."}, {"chunk_index": 1, "content": ""},
                                 {"chunk_index": 2, "content": "Two."}])
    assert out == "One.\n\nTwo."
    # a short accidental match (< 10 words) is not treated as overlap
    assert doc_agent.join_chunks([{"chunk_index": 0, "content": "a b c"},
                                  {"chunk_index": 1, "content": "b c d"}]) == "a b c\n\nb c d"


def test_split_parts_sizes_and_round_trip():
    text = "\n\n".join(f"Paragraph {i} " + "x" * 30 for i in range(10))
    parts = doc_agent.split_parts(text, 100)
    assert len(parts) > 1 and all(len(p) <= 100 for p in parts)
    assert "".join("".join(parts).split()) == "".join(text.split())
    assert doc_agent.split_parts("short text", 100) == ["short text"]
    assert doc_agent.split_parts("   ", 100) == []


def test_split_parts_cuts_big_paragraph_on_sentences():
    para = " ".join(f"Sentence number {i} is here." for i in range(20))
    parts = doc_agent.split_parts(para, 80)
    assert all(len(p) <= 80 for p in parts)
    assert all(p.rstrip().endswith(".") for p in parts)


def test_outline_uses_headings_then_opening():
    out = doc_agent.outline(["# Paid Time Off\nbody", "No heading here, just text"])
    assert "Part 1/2 (chars 0–" in out and ": Paid Time Off" in out
    assert "Part 2/2" in out and "No heading here" in out


def test_load_document_scoping_revision_and_loose_names():
    db = FakeDB(DOCS, CHUNKS)
    doc = doc_agent.load_document(db, "u1", "brightwater_employee_handbook.pdf")
    assert doc.document_id == "d1"
    assert "OLD REVISION" not in doc.text
    assert doc.text.index("Paid time off") < doc.text.index("sick leave")  # chunk_index order
    assert doc_agent.load_document(db, "u1", "Alice in Wonderland").document_id == "d2"
    assert doc_agent.load_document(db, "u1", "other_users_file.pdf") is None  # someone else's
    assert doc_agent.load_document(db, "u1", "missing.pdf") is None


def test_part_of_finds_the_part():
    parts = ["alpha beta gamma delta", "epsilon zeta eta theta"]
    assert doc_agent.part_of("zeta eta", parts) == 2
    assert doc_agent.part_of("nowhere", parts) is None


# ---------------------------------------------------------------- task 3: the loop

def test_inline_path_one_call_no_tools(monkeypatch):
    events, seen = run_agent(monkeypatch, [[text_chunk("Covers PTO and sick leave (Part 1).")]])
    assert len(seen) == 1 and seen[0]["tools"] is None
    prompt = seen[0]["messages"][1]["content"]
    assert "Paid time off rules." in prompt and "Summarize it" in prompt
    assert events[0]["kind"] == "start" and events[0]["mode"] == "inline"
    assert events[-1] == {"kind": "done", "report": "Covers PTO and sick leave (Part 1).", "parts_read": [],
                          "rounds": 1, "mode": "inline", "chars": events[0]["chars"]}


def test_model_falls_back_doc_then_subagent_then_main(monkeypatch):
    _, seen = run_agent(monkeypatch, [[text_chunk("r")]], s=settings(subagent_model="sub"))
    assert seen[0]["model"] == "sub"
    _, seen = run_agent(monkeypatch, [[text_chunk("r")]], s=settings(subagent_model="sub", doc_agent_model="doc"))
    assert seen[0]["model"] == "doc"


def _long_db():
    paras = [f"# Chapter {i}\n" + f"Chapter {i} text about topic{i}. " * 3 for i in range(1, 6)]
    chunks = [{"document_id": "d2", "revision": 1, "chunk_index": i, "content": p} for i, p in enumerate(paras)]
    return FakeDB(DOCS, chunks)


def test_parts_path_reads_parts_and_reports(monkeypatch):
    s = settings(doc_agent_inline_chars=50, doc_agent_part_chars=120)
    rounds = [
        [call_chunk(("c1", "read_part", {"part": 2, "reason": "Chapter 2 has it"}))],
        [text_chunk("Noted chapter 2."), call_chunk(("c2", "read_part", {"part": 2, "reason": "again"}))],
        [text_chunk("Chapter 2 is about topic2 (Part 2).")],
    ]
    events, seen = run_agent(monkeypatch, rounds, s=s, filename="alice_in_wonderland_carroll.pdf", db=_long_db())
    start = events[0]
    assert start["mode"] == "parts" and start["parts"] > 2
    assert "Outline:" in seen[0]["messages"][1]["content"] and "Part 1/" in seen[0]["messages"][1]["content"]
    assert seen[0]["tool_choice"] == "required" and seen[1]["tool_choice"] is None
    # round 2 request carries part 2's text as the tool result
    assert "Part 2/" in seen[1]["messages"][-1]["content"] and "topic2" in seen[1]["messages"][-1]["content"]
    # re-reading the same part is refused
    assert seen[2]["messages"][-1]["content"].startswith("Already read (Part 2)")
    kinds = [(e["kind"], e.get("status")) for e in events]
    assert ("tool_call", "running") in kinds and ("tool_call", "done") in kinds and ("thinking", None) in kinds
    tc_done = [e for e in events if e["kind"] == "tool_call" and e["status"] == "done"]
    assert tc_done[0]["reason"] == "Chapter 2 has it" and tc_done[0]["args"]["part"] == 2
    assert events[-1]["report"] == "Chapter 2 is about topic2 (Part 2)." and events[-1]["parts_read"] == [2]


def test_last_round_withholds_tools_and_read_cap(monkeypatch):
    s = settings(doc_agent_inline_chars=50, doc_agent_part_chars=120, doc_agent_max_rounds=2,
                 doc_agent_max_parts_read=1)
    rounds = [
        [call_chunk(("c1", "read_part", {"part": 1, "reason": "r"}))],
        [call_chunk(("c2", "read_part", {"part": 3, "reason": "r"}))],
        [text_chunk("Report.")],
    ]
    events, seen = run_agent(monkeypatch, rounds, s=s, filename="alice_in_wonderland_carroll.pdf", db=_long_db())
    assert seen[1]["messages"][-1]["content"].startswith("Part 1/")       # first read allowed
    assert seen[2]["messages"][-1]["content"].startswith("Read limit reached")  # second over the cap
    assert seen[2]["tools"] is None  # last round: must write the report
    assert events[-1]["report"] == "Report." and events[-1]["rounds"] == 3


def test_search_in_document_forces_filename_and_tags_parts(monkeypatch):
    s = settings(doc_agent_inline_chars=50, doc_agent_part_chars=120)
    got = []

    def search(q, f):
        got.append((q, f.filename))
        return [{"content": "Chapter 3 text about topic3. Chapter 3 text", "filename": "x"}]

    rounds = [[call_chunk(("c1", "search_in_document", {"query": "topic3", "reason": "find it"}))],
              [text_chunk("Done.")]]
    events, seen = run_agent(monkeypatch, rounds, s=s, filename="alice_in_wonderland_carroll.pdf",
                             db=_long_db(), search=search)
    assert got == [("topic3", "alice_in_wonderland_carroll.pdf")]
    assert seen[1]["messages"][-1]["content"].startswith("[Part ")
    assert [e["summary"] for e in events if e.get("status") == "done"] == ["1 passage"]


def test_isolated_context_no_history_no_other_tools(monkeypatch):
    s = settings(doc_agent_inline_chars=50, doc_agent_part_chars=120)
    rounds = [[call_chunk(("c1", "read_part", {"part": 1, "reason": "r"}))], [text_chunk("ok")]]
    _, seen = run_agent(monkeypatch, rounds, s=s, filename="alice_in_wonderland_carroll.pdf", db=_long_db())
    assert [m["role"] for m in seen[0]["messages"]] == ["system", "user"]
    names = {t["function"]["name"] for t in seen[0]["tools"]}
    assert names == {"read_part", "search_in_document"}


def test_redaction_applies_to_prompt_events_and_report(monkeypatch):
    red = lambda t: t.replace("Hatter", "[NAME]")
    s = settings(doc_agent_inline_chars=5, doc_agent_part_chars=1000)
    rounds = [[text_chunk("Hmm Hatter."), call_chunk(("c1", "read_part", {"part": 1, "reason": "Hatter part"}))],
              [text_chunk("Alice meets the Hatter.")]]
    events, seen = run_agent(monkeypatch, rounds, s=s, filename="alice_in_wonderland_carroll.pdf", red=red)
    assert "Hatter" not in seen[1]["messages"][-1]["content"]  # document text sent to the model
    assert all("Hatter" not in json.dumps(e) for e in events)


def test_unknown_document_and_model_failure(monkeypatch):
    events, seen = run_agent(monkeypatch, [], filename="nope.pdf")
    assert seen == [] and events[-1]["report"] == "Document not found: nope.pdf"

    async def boom(*a, **k):
        raise RuntimeError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(llm, "_complete", boom)

    async def go():
        return [ev async for ev in doc_agent.run(None, settings(), FakeDB(DOCS, CHUNKS), "u1",
                                                 filename="brightwater_employee_handbook.pdf", task="t")]
    events = asyncio.run(go())
    assert events[-1]["report"].startswith("Document analysis failed: RuntimeError")


def test_empty_report_gets_default_and_long_report_is_cut(monkeypatch):
    events, _ = run_agent(monkeypatch, [[text_chunk("")]])
    assert events[-1]["report"] == doc_agent.EMPTY_REPORT
    events, _ = run_agent(monkeypatch, [[text_chunk("x" * 50)]], s=settings(doc_agent_report_chars=10))
    assert len(events[-1]["report"]) == 10 and events[-1]["report"].endswith("…")


def test_load_document_matches_words_in_any_order():
    db = FakeDB(DOCS, CHUNKS)
    assert doc_agent.load_document(db, "u1", "Brightwater handbook").document_id == "d1"
    assert doc_agent.load_document(db, "u1", "handbook").document_id == "d1"
    assert doc_agent.load_document(db, "u1", "pdf") is None  # matches several: not guessed
