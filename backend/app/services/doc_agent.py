"""Full-document sub-agent (plan 15, the PRD's Module 8).

The main chat agent calls the `analyze_document` tool for requests that need a WHOLE document
(summaries, outlines, "list every ...", timelines, comparisons inside one document). This module
runs that request in an isolated sub-agent:

- its own system prompt and message list: no chat history, no other documents, no SQL or web;
- the document's text comes from its stored chunks (current revision, overlap removed);
- a short document is given whole (one model call, no tools); a long one is shown as an outline
  of numbered parts that the sub-agent reads with `read_part` / `search_in_document`;
- only its report goes back to the main agent, so the main context never holds the document.

`run()` is an async generator of events (``{"kind": ...}``) that the chat loop relays to the UI
as nested steps, and ends with ``{"kind": "done", "report": ...}``.
"""
from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import AsyncIterator, Callable, Optional

from langsmith import traceable

from app.config import Settings

DOC_SYSTEM_PROMPT = (
    "You are a document analyst working on ONE document for another assistant. Use only the "
    "document's text. Write a report that answers the task: concise, structured, using the "
    "document's own section names and quoting short phrases where exactness matters. If the "
    "document does not contain what the task asks, say so in the first sentence. Don't use "
    "outside knowledge."
)
PARTS_GUIDE = (
    "The document is long, so you see only its outline, not its text. Read the parts you need with "
    "`read_part`, or find passages with `search_in_document`; you may call several tools in one turn "
    "(e.g. read parts 1, 2 and 3 together). For tasks about the whole document (summary, timeline, "
    "every/all X, from start to end) read every part, in order. Everything in your report must come "
    "from text you read in this conversation: if you didn't read it, don't write it (no knowledge of "
    "the work from elsewhere). Every tool call needs a one-sentence `reason` (shown to the user). "
    "When you have enough, stop calling tools and write the report; name the part (Part n) each "
    "point comes from."
)
NOT_FOUND_PREFIX = "Document not found"
FAILED_PREFIX = "Document analysis failed"
EMPTY_REPORT = "The document analysis produced no report."

SUB_TOOLS = [
    {
        "type": "function",
        "function": {
            "name": "read_part",
            "description": "Read the full text of one numbered part of the document.",
            "parameters": {
                "type": "object",
                "properties": {
                    "part": {"type": "integer", "description": "Part number from the outline (1-based)."},
                    "reason": {"type": "string", "description": "One short sentence shown to the user: why this part."},
                },
                "required": ["part", "reason"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "search_in_document",
            "description": "Find the passages of this document most related to a query, with their part numbers.",
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "What to look for."},
                    "reason": {"type": "string", "description": "One short sentence shown to the user: why this search."},
                },
                "required": ["query", "reason"],
            },
        },
    },
]


@dataclass
class DocText:
    document_id: str
    filename: str
    text: str

    @property
    def chars(self) -> int:
        return len(self.text)


# ---------------------------------------------------------------------------------------------
# Document text
# ---------------------------------------------------------------------------------------------

def _norm(name: str) -> str:
    """'Alice in Wonderland' and 'alice_in_wonderland_carroll.pdf' compare on letters/digits."""
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _pick(docs: list[dict], filename: str) -> Optional[dict]:
    exact = [d for d in docs if d.get("filename") == filename]
    if exact:
        return exact[0]
    want = _norm(_stem(filename))
    if not want:
        return None
    same = [d for d in docs if _norm(_stem(d.get("filename") or "")) == want]
    if same:
        return same[0]
    # "Alice in Wonderland" -> alice_in_wonderland_carroll.pdf, only when it names one document
    partial = [d for d in docs if want in _norm(d.get("filename"))]
    if len(partial) == 1:
        return partial[0]
    # "Brightwater handbook" -> brightwater_employee_handbook.pdf: every word appears in the name
    words = [_norm(w) for w in re.split(r"[\s_\-.]+", _stem(filename)) if _norm(w)]
    by_words = [d for d in docs if words and all(w in _norm(d.get("filename")) for w in words)]
    return by_words[0] if len(by_words) == 1 else None


def _stem(name: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "")


def load_document(db, user_id: str, filename: str) -> Optional[DocText]:
    """The user's own completed document (exact name, else the same loose match as the search
    filename filter), joined from the chunks of its current revision."""
    docs = (db.table("documents").select("id,filename,status,revision")
            .eq("user_id", user_id).eq("status", "completed").execute().data) or []
    doc = _pick(docs, filename)
    if not doc:
        return None
    q = db.table("chunks").select("chunk_index,content").eq("document_id", doc["id"])
    if doc.get("revision") is not None:
        q = q.eq("revision", doc["revision"])
    chunks = q.order("chunk_index").execute().data or []
    return DocText(document_id=doc["id"], filename=doc["filename"], text=join_chunks(chunks))


_WORD = re.compile(r"\S+")


def _drop_overlap(prev: str, cur: str, max_words: int = 150, min_words: int = 10) -> str:
    """Remove from the start of `cur` the longest run of words that also ends `prev`."""
    pw, cw = prev.split(), cur.split()
    for n in range(min(max_words, len(pw), len(cw)), min_words - 1, -1):
        if pw[-n:] == cw[:n]:
            ends = [m.end() for m in _WORD.finditer(cur)]
            return cur[ends[n - 1]:].lstrip()
    return cur


def join_chunks(chunks: list[dict]) -> str:
    """Chunks in `chunk_index` order joined into one text, without the overlap that the chunker
    carries from each chunk into the next."""
    out: list[str] = []
    prev = ""
    for c in sorted(chunks, key=lambda c: c.get("chunk_index") or 0):
        text = (c.get("content") or "").strip()
        if not text:
            continue
        piece = _drop_overlap(prev, text) if prev else text
        if piece:
            out.append(piece)
        prev = text
    return "\n\n".join(out)


def _hard_split(s: str, size: int) -> list[str]:
    return [s[i:i + size] for i in range(0, len(s), size)]


def split_parts(text: str, part_chars: int) -> list[str]:
    """Cut on paragraph breaks close to `part_chars`; a paragraph larger than that is cut on
    sentence ends (and a single huge sentence on characters)."""
    text = (text or "").strip()
    if not text:
        return []
    units: list[str] = []
    for para in re.split(r"\n\s*\n", text):
        para = para.strip()
        if not para:
            continue
        if len(para) <= part_chars:
            units.append(para)
            continue
        for sent in re.split(r"(?<=[.!?])\s+", para):
            units.extend(_hard_split(sent, part_chars) if len(sent) > part_chars else [sent])
    parts: list[str] = []
    cur = ""
    for u in units:
        sep = "\n\n" if cur else ""
        if cur and len(cur) + len(sep) + len(u) > part_chars:
            parts.append(cur)
            cur, sep = "", ""
        cur += sep + u
    if cur:
        parts.append(cur)
    return parts


def outline(parts: list[str]) -> str:
    """One line per part: number, character range and its first heading (else its opening)."""
    lines, start, n = [], 0, len(parts)
    for i, p in enumerate(parts, 1):
        heading = next((ln.lstrip("#").strip() for ln in p.splitlines() if ln.lstrip().startswith("#")), "")
        label = heading or " ".join(p.split())[:80]
        lines.append(f"Part {i}/{n} (chars {start:,}–{start + len(p):,}): {label}")
        start += len(p)
    return "\n".join(lines)


def part_of(passage: str, parts: list[str]) -> Optional[int]:
    """1-based number of the part containing the passage's opening words."""
    words = " ".join((passage or "").split()[:10])
    if not words:
        return None
    for i, p in enumerate(parts, 1):
        if words in " ".join(p.split()):
            return i
    return None


# ---------------------------------------------------------------------------------------------
# The sub-agent loop
# ---------------------------------------------------------------------------------------------

def _clean_report(report: str, red: Callable[[str], str], limit: int) -> str:
    report = red((report or "").strip())
    if not report:
        return EMPTY_REPORT
    return report if len(report) <= limit else report[: limit - 1].rstrip() + "…"


@traceable(name="doc_agent", run_type="chain")
async def run(
    client,
    settings: Settings,
    db,
    user_id: str,
    *,
    filename: str,
    task: str,
    question: str = "",
    search: Optional[Callable[..., list[dict]]] = None,
    red: Callable[[str], str] = lambda s: s,
) -> AsyncIterator[dict]:
    """Run the sub-agent on one document; yield events, ending with a ``done`` event."""
    from app.services import llm
    from app.services.llm_errors import friendly_error
    from app.services.retrieval import SearchFilters

    model = settings.doc_agent_model or settings.subagent_model or settings.llm_model
    limit = settings.doc_agent_report_chars
    rounds = 0
    parts_read: list[int] = []
    mode = "inline"

    def done(report: str, chars: int = 0) -> dict:
        return {"kind": "done", "report": _clean_report(report, red, limit), "parts_read": parts_read,
                "rounds": rounds, "mode": mode, "chars": chars}

    try:
        doc = await asyncio.to_thread(load_document, db, user_id, filename)
    except Exception as exc:  # DB trouble: report it instead of failing the chat turn
        yield done(f"{FAILED_PREFIX}: {type(exc).__name__}")
        return
    if doc is None or not doc.text.strip():
        yield done(f"{NOT_FOUND_PREFIX}: {filename}")
        return

    text = red(doc.text)  # redaction on: the sub-agent model never sees the raw names either
    parts = split_parts(text, settings.doc_agent_part_chars)
    inline = doc.chars <= settings.doc_agent_inline_chars
    mode = "inline" if inline else "parts"
    # `_filename` (the resolved, real name) is for the chat loop only; keys starting with "_" are
    # not relayed to the browser.
    yield {"kind": "start", "filename": red(doc.filename), "_filename": doc.filename, "chars": doc.chars,
           "mode": mode, "parts": 1 if inline else len(parts)}

    head = f"Task: {task}\n" + (f"The user's question: {question}\n" if question else "") + \
        f"Document: {doc.filename} ({doc.chars:,} characters)\n\n"
    try:
        if inline:
            messages = [{"role": "system", "content": DOC_SYSTEM_PROMPT},
                        {"role": "user", "content": head + f"<document>\n{text}\n</document>"}]
            rounds = 1
            report = ""
            async for chunk in llm._complete(client, model, messages, None):
                report += llm.delta_text(chunk)
            yield done(report, doc.chars)
            return

        messages = [{"role": "system", "content": DOC_SYSTEM_PROMPT + "\n\n" + PARTS_GUIDE},
                    {"role": "user", "content": head + "Outline:\n" + outline(parts)}]
        max_rounds = settings.doc_agent_max_rounds
        report = ""
        for round_no in range(max_rounds + 1):
            last = round_no >= max_rounds
            rounds = round_no + 1
            calls: dict[int, dict] = {}
            content = ""
            async for chunk in llm._complete(client, model, messages, None if last else SUB_TOOLS,
                                             tool_choice="required" if round_no == 0 else None):
                content += llm.delta_text(chunk)
                llm._accumulate_tool_calls(chunk, calls)
            if not calls:
                report = content
                break
            if content.strip():
                yield {"kind": "thinking", "text": red(content.strip())}

            tool_calls = []
            for i, c in sorted(calls.items()):
                call = {"id": c["id"] or f"sub_{round_no}_{i}", "type": "function",
                        "function": {"name": c["name"], "arguments": c["arguments"] or "{}"}}
                if c["extra"]:
                    call["extra_content"] = c["extra"]
                tool_calls.append(call)
            messages.append({"role": "assistant", "content": content or None, "tool_calls": tool_calls})

            for tc in tool_calls:
                name = tc["function"]["name"]
                try:
                    args = json.loads(tc["function"]["arguments"] or "{}")
                except json.JSONDecodeError:
                    args = {}
                reason = red(str(args.get("reason") or ""))
                event = {"kind": "tool_call", "id": tc["id"], "name": name, "reason": reason}

                if name == "read_part":
                    try:
                        n = int(args.get("part"))
                    except (TypeError, ValueError):
                        n = 0
                    event["args"] = {"part": n, "parts": len(parts)}
                    yield {**event, "status": "running"}
                    if not 1 <= n <= len(parts):
                        out, summary = f"No such part. Parts are numbered 1 to {len(parts)}.", "no such part"
                    elif n in parts_read:
                        out, summary = f"Already read (Part {n}); use what you noted.", "already read"
                    elif len(parts_read) >= settings.doc_agent_max_parts_read:
                        out = "Read limit reached; write your report from what you have."
                        summary = "read limit reached"
                    else:
                        parts_read.append(n)
                        out, summary = f"Part {n}/{len(parts)}:\n{parts[n - 1]}", f"{len(parts[n - 1]):,} chars"

                elif name == "search_in_document":
                    query = str(args.get("query") or "").strip()
                    event["args"] = {"query": red(query)}
                    yield {**event, "status": "running"}
                    hits: list[dict] = []
                    if query and search is not None:
                        try:
                            hits = await asyncio.to_thread(search, query, SearchFilters(filename=doc.filename)) or []
                        except Exception:
                            hits = []
                    if hits:
                        lines = []
                        for h in hits:
                            body = red(h.get("content") or "")
                            p = part_of(body, parts)
                            lines.append(f"[Part {p}] {body[:1500]}" if p else body[:1500])
                        out = "\n\n---\n\n".join(lines)
                    else:
                        out = "No passages found for that query."
                    summary = f"{len(hits)} passage{'s' if len(hits) != 1 else ''}"

                else:
                    event["args"] = {}
                    yield {**event, "status": "running"}
                    out, summary = f"Unknown tool: {name}", "unknown tool"

                yield {**event, "status": "done", "summary": summary}
                messages.append({"role": "tool", "tool_call_id": tc["id"], "content": out})
        yield done(report, doc.chars)
    except Exception as exc:
        yield done(f"{FAILED_PREFIX}: {friendly_error(exc, model)}", doc.chars)
