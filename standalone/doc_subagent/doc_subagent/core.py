"""Full-document sub-agent: the core loop and the text helpers.

No framework, no database, no project imports: only the `openai` SDK (any OpenAI-compatible
endpoint: OpenAI, Gemini, OpenRouter, Ollama, LM Studio, ...). Plug in your storage with a
`DocumentLoader` (see loaders.py) and, optionally, a search function.

    async for ev in run(client, config, loader, user_id, filename=..., task=...):
        ...  # ev["kind"] in {"start", "tool_call", "thinking", "done"}; the last one is "done"

The sub-agent is isolated: it sees only the task, the user's question and ONE document. No chat
history, no other tools. Only its report (``done["report"]``) should go back to your main agent.
"""
from __future__ import annotations

import asyncio
import inspect
import json
import re
from dataclasses import dataclass
from typing import Any, AsyncIterator, Awaitable, Callable, Optional, Protocol, Union

try:  # optional LangSmith tracing; a no-op without the package
    from langsmith import traceable
except ImportError:  # pragma: no cover
    def traceable(*_a, **_k):
        return lambda f: f


# ---------------------------------------------------------------------------------------------
# Configuration and types
# ---------------------------------------------------------------------------------------------

@dataclass
class DocAgentConfig:
    model: str                      # any chat model on your OpenAI-compatible endpoint
    max_rounds: int = 6             # tool rounds before the sub-agent must write its report
    inline_chars: int = 60_000      # documents up to this size are given whole (1 call, no tools)
    part_chars: int = 12_000        # size of one part for read_part
    max_parts_read: int = 14        # read_part cap per run
    report_chars: int = 4_000       # the report is cut to this length


@dataclass
class DocText:
    document_id: str
    filename: str
    text: str

    @property
    def chars(self) -> int:
        return len(self.text)


class DocumentLoader(Protocol):
    """Return the user's document as plain text, or None if it isn't theirs / doesn't exist."""

    def load(self, user_id: str, filename: str) -> Optional[DocText]: ...


# search(query, filename) -> [{"content": "..."}, ...]; sync or async
SearchFn = Callable[[str, str], Union[list[dict], Awaitable[list[dict]]]]

DOC_SYSTEM_PROMPT = (
    "You are a document analyst working on ONE document for another assistant. Use only the "
    "document's text. Write a report that answers the task: concise, structured, using the "
    "document's own section names and quoting short phrases where exactness matters. If the "
    "document does not contain what the task asks, say so in the first sentence. Don't use "
    "outside knowledge."
)
# Learned the hard way: without the "read every part" and "only what you read" rules, a model
# asked for a whole-book timeline did one search and filled the rest from its own memory.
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

_REASON = {"type": "string", "description": "One short sentence shown to the user: why this call."}
SUB_TOOLS = [
    {"type": "function", "function": {
        "name": "read_part",
        "description": "Read the full text of one numbered part of the document.",
        "parameters": {"type": "object", "properties": {
            "part": {"type": "integer", "description": "Part number from the outline (1-based)."},
            "reason": _REASON}, "required": ["part", "reason"]}}},
    {"type": "function", "function": {
        "name": "search_in_document",
        "description": "Find the passages of this document most related to a query, with their part numbers.",
        "parameters": {"type": "object", "properties": {
            "query": {"type": "string", "description": "What to look for."},
            "reason": _REASON}, "required": ["query", "reason"]}}},
]


# ---------------------------------------------------------------------------------------------
# Streaming helpers (OpenAI-compatible chat completions)
# ---------------------------------------------------------------------------------------------

async def complete(client, model: str, messages: list[dict], tools: list | None,
                   tool_choice: str | None = None) -> AsyncIterator[Any]:
    """One streamed model call; yields raw chunks. Override in tests with a fake."""
    kwargs: dict = {"tools": tools} if tools else {}
    if tools and tool_choice:
        kwargs["tool_choice"] = tool_choice
    stream = await client.chat.completions.create(model=model, messages=messages, stream=True, **kwargs)
    async for chunk in stream:
        yield chunk


def delta_text(chunk) -> str:
    """Text content of a streamed chunk ('' for role-only, tool-only or usage chunks)."""
    if not getattr(chunk, "choices", None):
        return ""
    return chunk.choices[0].delta.content or ""


def accumulate_tool_calls(chunk, calls: dict[int, dict]) -> None:
    """Collect streamed tool-call deltas into ``calls`` ({index: {id, name, arguments, extra}}).

    Gemini's OpenAI-compatible endpoint sends parallel tool calls with ``index=None``, each complete
    in its own delta: a delta with a new name (or a different id) starts a new call. Without this,
    two calls merge into one named "read_partread_part" and the next request fails with a 400.
    """
    if not getattr(chunk, "choices", None):
        return
    for tc in chunk.choices[0].delta.tool_calls or []:
        if tc.index is not None:
            idx = tc.index
        else:
            last = max(calls) if calls else -1
            prev = calls.get(last)
            new_name = bool(tc.function and tc.function.name)
            starts_new = prev is None or (new_name and prev["name"]) or (
                tc.id and prev["id"] and tc.id != prev["id"])
            idx = last + 1 if starts_new else last
        slot = calls.setdefault(idx, {"id": None, "name": "", "arguments": "", "extra": None})
        if tc.id:
            slot["id"] = tc.id
        # Gemini 3 attaches a thought signature that must be echoed back with the tool result
        extra = (getattr(tc, "model_extra", None) or {}).get("extra_content")
        if extra:
            slot["extra"] = extra
        if tc.function:
            if tc.function.name:
                slot["name"] += tc.function.name
            if tc.function.arguments:
                slot["arguments"] += tc.function.arguments


# ---------------------------------------------------------------------------------------------
# Text helpers
# ---------------------------------------------------------------------------------------------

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
    """Join chunks ({"chunk_index", "content"}) in order, removing the overlap a chunker carries
    from each chunk into the next. Use it in a loader when your documents are stored as chunks."""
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
    """Cut on paragraph breaks close to `part_chars`; a larger paragraph is cut on sentence ends
    (and a single huge sentence on characters)."""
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
    """One line per part: number, character range and its first Markdown heading (else its opening)."""
    lines, start, n = [], 0, len(parts)
    for i, p in enumerate(parts, 1):
        heading = next((ln.lstrip("#").strip() for ln in p.splitlines() if ln.lstrip().startswith("#")), "")
        label = heading or " ".join(p.split())[:80]
        lines.append(f"Part {i}/{n} (chars {start:,}-{start + len(p):,}): {label}")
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


def _clean_report(report: str, red: Callable[[str], str], limit: int) -> str:
    report = red((report or "").strip())
    if not report:
        return EMPTY_REPORT
    return report if len(report) <= limit else report[: limit - 1].rstrip() + "…"


async def _maybe_await(value):
    return await value if inspect.isawaitable(value) else value


# ---------------------------------------------------------------------------------------------
# The sub-agent loop
# ---------------------------------------------------------------------------------------------

@traceable(name="doc_agent", run_type="chain")
async def run(
    client,
    config: DocAgentConfig,
    loader: DocumentLoader,
    user_id: str,
    *,
    filename: str,
    task: str,
    question: str = "",
    search: Optional[SearchFn] = None,
    red: Callable[[str], str] = lambda s: s,
    error_text: Callable[[Exception], str] = lambda e: f"{type(e).__name__}: {e}"[:300],
) -> AsyncIterator[dict]:
    """Run the sub-agent on one document. Yields events and ends with
    ``{"kind": "done", "report", "parts_read", "rounds", "mode", "chars"}``.

    - ``loader.load(user_id, filename)`` must enforce ownership (return None for other users' files).
    - ``search(query, filename)`` (optional) powers `search_in_document`; without it the tool says
      "No passages found" and the sub-agent reads parts instead.
    - ``red`` redacts every string the sub-agent sees and emits (identity by default).
    - The start event's ``_filename`` (the resolved real name) is for your loop; don't send keys
      starting with "_" to a browser.
    """
    limit = config.report_chars
    rounds = 0
    parts_read: list[int] = []
    mode = "inline"

    def done(report: str, chars: int = 0) -> dict:
        return {"kind": "done", "report": _clean_report(report, red, limit), "parts_read": parts_read,
                "rounds": rounds, "mode": mode, "chars": chars}

    try:
        doc = await asyncio.to_thread(loader.load, user_id, filename)
    except Exception as exc:  # storage trouble: report it instead of failing the chat turn
        yield done(f"{FAILED_PREFIX}: {type(exc).__name__}")
        return
    if doc is None or not doc.text.strip():
        yield done(f"{NOT_FOUND_PREFIX}: {filename}")
        return

    text = red(doc.text)  # redaction on: the sub-agent model never sees the raw values either
    parts = split_parts(text, config.part_chars)
    inline = doc.chars <= config.inline_chars
    mode = "inline" if inline else "parts"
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
            async for chunk in complete(client, config.model, messages, None):
                report += delta_text(chunk)
            yield done(report, doc.chars)
            return

        messages = [{"role": "system", "content": DOC_SYSTEM_PROMPT + "\n\n" + PARTS_GUIDE},
                    {"role": "user", "content": head + "Outline:\n" + outline(parts)}]
        report = ""
        for round_no in range(config.max_rounds + 1):
            last = round_no >= config.max_rounds
            rounds = round_no + 1
            calls: dict[int, dict] = {}
            content = ""
            async for chunk in complete(client, config.model, messages, None if last else SUB_TOOLS,
                                        tool_choice="required" if round_no == 0 else None):
                content += delta_text(chunk)
                accumulate_tool_calls(chunk, calls)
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
                event = {"kind": "tool_call", "id": tc["id"], "name": name,
                         "reason": red(str(args.get("reason") or ""))}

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
                    elif len(parts_read) >= config.max_parts_read:
                        out, summary = "Read limit reached; write your report from what you have.", "read limit reached"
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
                            if inspect.iscoroutinefunction(search):
                                hits = await search(query, doc.filename) or []
                            else:
                                hits = await _maybe_await(await asyncio.to_thread(search, query, doc.filename)) or []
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
        yield done(f"{FAILED_PREFIX}: {error_text(exc)}", doc.chars)
