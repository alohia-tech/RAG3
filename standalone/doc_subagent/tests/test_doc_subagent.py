"""doc_subagent tests: no network, no database (fake model + in-memory loaders)."""
import asyncio
import json
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from doc_subagent import (  # noqa: E402
    EMPTY_REPORT, DocAgentConfig, FolderLoader, InMemoryLoader, SupabaseChunksLoader, accumulate_tool_calls,
    analyze_document_tool, handle_analyze_document, join_chunks, outline, part_of, pick_document, run,
    split_parts, with_reasons,
)
from doc_subagent import core  # noqa: E402

HANDBOOK = "# Handbook\n\nPaid time off rules.\n\nSecond part about sick leave."
LONG = "\n\n".join(f"# Chapter {i}\n" + f"Chapter {i} text about topic{i}. " * 3 for i in range(1, 6))
LOADER = InMemoryLoader({"u1": {"brightwater_employee_handbook.pdf": HANDBOOK,
                                "alice_in_wonderland_carroll.pdf": LONG},
                         "u2": {"secret.pdf": "other user's text"}})


def cfg(**kw):
    return DocAgentConfig(**{"model": "m", "max_rounds": 3, "part_chars": 120, **kw})


def text_chunk(text):
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=None))])


def call_chunk(*calls):
    tcs = [SimpleNamespace(index=None, id=cid, function=SimpleNamespace(name=n, arguments=json.dumps(a)),
                           model_extra={}) for cid, n, a in calls]
    return SimpleNamespace(choices=[SimpleNamespace(delta=SimpleNamespace(content=None, tool_calls=tcs))])


def run_agent(monkeypatch, rounds, *, config=None, filename="brightwater_employee_handbook.pdf",
              loader=LOADER, search=None, red=lambda t: t):
    seen = []

    async def fake_complete(client, model, messages, tools, tool_choice=None):
        seen.append({"model": model, "messages": [dict(m) for m in messages], "tools": tools,
                     "tool_choice": tool_choice})
        for c in rounds.pop(0):
            yield c

    monkeypatch.setattr(core, "complete", fake_complete)

    async def go():
        return [ev async for ev in run(None, config or cfg(), loader, "u1", filename=filename,
                                       task="Summarize it", question="q", search=search, red=red)]
    return asyncio.run(go()), seen


# ------------------------------------------------------------- helpers

def test_join_chunks_drops_overlap_once():
    shared = " ".join(f"w{i}" for i in range(12))
    joined = join_chunks([{"chunk_index": 1, "content": shared + " new text."},
                          {"chunk_index": 0, "content": "Intro. " + shared}])
    assert joined.count(shared) == 1 and joined.endswith("new text.")


def test_split_parts_and_outline():
    parts = split_parts(LONG, 120)
    assert len(parts) > 1 and all(len(p) <= 120 for p in parts)
    assert "".join("".join(parts).split()) == "".join(LONG.split())
    assert "Part 1/" in outline(parts) and "Chapter 1" in outline(parts)
    assert part_of("Chapter 3 text about topic3.", parts) is not None


def test_pick_document_rules():
    names = ["brightwater_employee_handbook.pdf", "alice_in_wonderland_carroll.pdf", "notes.pdf"]
    assert pick_document(names, "notes.pdf") == "notes.pdf"
    assert pick_document(names, "Alice in Wonderland") == "alice_in_wonderland_carroll.pdf"
    assert pick_document(names, "Brightwater handbook") == "brightwater_employee_handbook.pdf"
    assert pick_document(names, "pdf") is None and pick_document(names, "missing") is None


def test_accumulate_keeps_parallel_unindexed_calls_apart():
    calls = {}
    accumulate_tool_calls(call_chunk(("a", "read_part", {"part": 1}), ("b", "read_part", {"part": 2})), calls)
    assert [(c["id"], c["name"]) for _, c in sorted(calls.items())] == [("a", "read_part"), ("b", "read_part")]


# ------------------------------------------------------------- loaders

def test_in_memory_and_folder_loaders(tmp_path):
    assert LOADER.load("u1", "secret.pdf") is None  # another user's document
    (tmp_path / "guide.md").write_text("# Guide\nhello", encoding="utf-8")
    doc = FolderLoader(tmp_path).load("anyone", "guide")
    assert doc.filename == "guide.md" and "hello" in doc.text


class Q:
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


def test_supabase_chunks_loader_scopes_user_status_and_revision():
    tables = {
        "documents": [{"id": "d1", "user_id": "u1", "filename": "hb.pdf", "status": "completed", "revision": 2},
                      {"id": "d2", "user_id": "u2", "filename": "x.pdf", "status": "completed", "revision": 1}],
        "chunks": [{"document_id": "d1", "revision": 1, "chunk_index": 0, "content": "OLD"},
                   {"document_id": "d1", "revision": 2, "chunk_index": 1, "content": "second"},
                   {"document_id": "d1", "revision": 2, "chunk_index": 0, "content": "first"}],
    }
    db = SimpleNamespace(table=lambda name: Q(tables[name]))
    doc = SupabaseChunksLoader(db).load("u1", "hb")
    assert doc.text == "first\n\nsecond"
    assert SupabaseChunksLoader(db).load("u1", "x.pdf") is None


# ------------------------------------------------------------- the loop

def test_inline_one_call_no_tools(monkeypatch):
    events, seen = run_agent(monkeypatch, [[text_chunk("Covers PTO and sick leave.")]])
    assert len(seen) == 1 and seen[0]["tools"] is None and "Paid time off" in seen[0]["messages"][1]["content"]
    assert events[0]["mode"] == "inline" and events[-1]["report"] == "Covers PTO and sick leave."


def test_parts_path_reads_and_refuses_rereads(monkeypatch):
    rounds = [[call_chunk(("c1", "read_part", {"part": 2, "reason": "Chapter 2"}))],
              [call_chunk(("c2", "read_part", {"part": 2, "reason": "again"}))],
              [text_chunk("Chapter 2 is about topic2 (Part 2).")]]
    events, seen = run_agent(monkeypatch, rounds, config=cfg(inline_chars=50),
                             filename="alice_in_wonderland_carroll.pdf")
    assert seen[0]["tool_choice"] == "required" and "Outline:" in seen[0]["messages"][1]["content"]
    assert [m["role"] for m in seen[0]["messages"]] == ["system", "user"]  # isolated: no chat history
    assert {t["function"]["name"] for t in seen[0]["tools"]} == {"read_part", "search_in_document"}
    assert "topic2" in seen[1]["messages"][-1]["content"]
    assert seen[2]["messages"][-1]["content"].startswith("Already read (Part 2)")
    done_steps = [e for e in events if e.get("status") == "done"]
    assert done_steps[0]["reason"] == "Chapter 2" and events[-1]["parts_read"] == [2]


def test_last_round_has_no_tools_and_read_cap(monkeypatch):
    rounds = [[call_chunk(("c1", "read_part", {"part": 1, "reason": "r"}))],
              [call_chunk(("c2", "read_part", {"part": 3, "reason": "r"}))],
              [text_chunk("Report.")]]
    events, seen = run_agent(monkeypatch, rounds, config=cfg(inline_chars=50, max_rounds=2, max_parts_read=1),
                             filename="alice_in_wonderland_carroll.pdf")
    assert seen[2]["messages"][-1]["content"].startswith("Read limit reached") and seen[2]["tools"] is None
    assert events[-1]["report"] == "Report."


def test_search_sync_and_async(monkeypatch):
    got = []

    def sync_search(q, filename):
        got.append(("sync", q, filename))
        return [{"content": "Chapter 3 text about topic3. Chapter 3 text"}]

    async def async_search(q, filename):
        got.append(("async", q, filename))
        return [{"content": "Chapter 4 text about topic4."}]

    for fn in (sync_search, async_search):
        rounds = [[call_chunk(("c1", "search_in_document", {"query": "topic", "reason": "find"}))], [text_chunk("ok")]]
        _, seen = run_agent(monkeypatch, rounds, config=cfg(inline_chars=50),
                            filename="alice_in_wonderland_carroll.pdf", search=fn)
        assert seen[1]["messages"][-1]["content"].startswith("[Part ")
    assert [g[0] for g in got] == ["sync", "async"] and all(g[2] == "alice_in_wonderland_carroll.pdf" for g in got)


def test_redaction_everywhere(monkeypatch):
    red = lambda t: t.replace("topic1", "[X]")
    rounds = [[text_chunk("about topic1"), call_chunk(("c1", "read_part", {"part": 1, "reason": "topic1"}))],
              [text_chunk("It is topic1.")]]
    events, seen = run_agent(monkeypatch, rounds, config=cfg(inline_chars=50, part_chars=10_000),
                             filename="alice_in_wonderland_carroll.pdf", red=red)
    assert "topic1" not in seen[1]["messages"][-1]["content"]
    assert all("topic1" not in json.dumps(e) for e in events)


def test_not_found_failure_and_empty(monkeypatch):
    events, seen = run_agent(monkeypatch, [], filename="nope.pdf")
    assert seen == [] and events[-1]["report"] == "Document not found: nope.pdf"

    async def boom(*a, **k):
        raise RuntimeError("down")
        yield  # pragma: no cover

    monkeypatch.setattr(core, "complete", boom)

    async def go():
        return [ev async for ev in run(None, cfg(), LOADER, "u1", filename="brightwater_employee_handbook.pdf", task="t")]
    assert asyncio.run(go())[-1]["report"].startswith("Document analysis failed: RuntimeError")
    events, _ = run_agent(monkeypatch, [[text_chunk("")]])
    assert events[-1]["report"] == EMPTY_REPORT


# ------------------------------------------------------------- integration helpers

def test_tool_schema_and_reasons():
    tools = with_reasons([{"type": "function", "function": {"name": "search", "parameters": {
        "type": "object", "properties": {"query": {"type": "string"}}, "required": ["query"]}}},
        analyze_document_tool(["a.pdf", "b.pdf"])])
    assert all("reason" in t["function"]["parameters"]["required"] for t in tools)
    assert tools[1]["function"]["parameters"]["properties"]["filename"]["enum"] == ["a.pdf", "b.pdf"]
    assert "enum" not in analyze_document_tool(None)["function"]["parameters"]["properties"]["filename"]


def test_handle_analyze_document_relays_then_result(monkeypatch):
    async def fake_complete(client, model, messages, tools, tool_choice=None):
        yield text_chunk("Covers PTO.")

    monkeypatch.setattr(core, "complete", fake_complete)

    async def go(args, only=None):
        return [ev async for ev in handle_analyze_document(None, cfg(), LOADER, "u1", call_id="t1", args=args,
                                                           question="q", only_filename=only)]
    evs = asyncio.run(go({"filename": "Brightwater handbook", "task": "Summarize"}))
    assert [e["event"] for e in evs] == ["subagent", "subagent", "result"]
    assert all(e["data"]["parent_id"] == "t1" and "_filename" not in e["data"] for e in evs[:-1])
    res = evs[-1]["data"]
    assert res["found"] and res["filename"] == "brightwater_employee_handbook.pdf"
    assert res["tool_result"].startswith("Report from the document sub-agent on brightwater_employee_handbook.pdf")
    evs = asyncio.run(go({"filename": "x"}, only="nope.pdf"))
    assert not evs[-1]["data"]["found"]
