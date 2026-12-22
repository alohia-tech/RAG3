"""Streaming chat via any OpenAI-compatible Chat Completions endpoint (Gemini here).

The API is stateless, so the caller sends the conversation history with every request.
The model may call the `search_documents` tool; we run it and feed results back (max 3 rounds).
"""
import asyncio
import json
import logging
import os
import re as _re
from collections.abc import AsyncIterator, Callable

from langsmith import traceable
from openai import AsyncOpenAI

from app.config import Settings

log = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 3       # tool rounds; a final tool-free call may follow (plan 14)
LLM_TIMEOUT_S = 60.0  # per model request attempt

_BASE_SYSTEM_PROMPT = (
    "You are a helpful assistant with access to the user's uploaded documents and structured data.\n\n"
    "## Tool selection — follow these rules strictly:\n\n"
    "**Use `query_data` (not `search_documents`) when the question is about the document library itself:**\n"
    "- Counting documents ('how many documents do I have?')\n"
    "- Listing documents by type, topic, date, or status ('list all my resumes')\n"
    "- Aggregations ('which document was uploaded most recently?')\n"
    "Write a SQL SELECT against the `documents` table and pass it as the `sql` argument.\n\n"
    "**Use `search_documents` when the question is about content inside documents:**\n"
    "- 'What are my Python skills?' — searches text passages inside documents.\n"
    "- Use optional filters (document_type, topics, date_from, date_to, filename) when applicable.\n"
    "- If a filtered search returns nothing, retry without filters.\n\n"
    "**Use `analyze_document` when the answer needs a WHOLE document** (summary, outline, list of all X "
    "in it, timeline, comparison within one document); use `search_documents` for specific facts.\n\n"
    "**General rules:**\n"
    "- Always cite the source (document name).\n"
    "- If the documents don't contain the answer, say clearly that it is not in the user's documents. "
    "Don't answer from general knowledge and don't guess, even for well-known facts: if the answer "
    "is not in the tool results, don't state it at all.\n"
    "- For greetings or trivial chat, answer directly without any tool.\n"
    "Be clear and concise. Use Markdown when it helps."
)

# Module 7: web search only after the user agreed to it (never chosen by the model on its own)
_WEB_RULES = (
    "\n\n## Web search is allowed for this message\n"
    "The user asked to search the web because their documents did not contain the answer. "
    "Call `web_search` with a query built only from the user's question (never copy text from their "
    "documents into it). Start the answer with 'From the web:' and cite each source URL."
)
_WEB_UNAVAILABLE = (
    "\n\n## Web search\nThe user asked for a web search, but web search is not configured. "
    "Tell them so in one sentence."
)

LIBRARY_SOURCE = "Your document library"
PICK_DOCUMENT_PROMPT = "Would you like me to check a specific document? Pick one below, or tell me which one."
WEB_OFFER = "Would you like me to search the web for this?"

_CONSENT = _re.compile(
    r"^\s*(yes|yeah|yep|sure|ok(ay)?|please|go ahead|do it)\b"
    r"|\b(search|check|look)\b.*\b(web|internet|online)\b",
    _re.IGNORECASE,
)


def web_consent(history: list[dict], text: str) -> bool:
    """True when the user accepts the web-search offer made in the previous assistant message."""
    last = next((m for m in reversed(history) if m.get("role") == "assistant"), None)
    if not last or not (last.get("content") or "").rstrip().endswith(WEB_OFFER):
        return False
    return bool(_CONSENT.search(text or ""))


def build_system_prompt(vocabulary: dict | None = None, *, web: str = "off") -> str:
    """``web``: "off" (default), "on" (user agreed to a web search) or "unavailable"."""
    prompt = _BASE_SYSTEM_PROMPT
    if web == "on":
        prompt += _WEB_RULES
    elif web == "unavailable":
        prompt += _WEB_UNAVAILABLE
    if vocabulary:
        types = ", ".join(vocabulary.get("document_types") or [])
        topics = ", ".join(vocabulary.get("topics") or [])
        hint = "\n\nAvailable filter values for this user:"
        if types:
            hint += f"\n  document_type enum: {types}"
        if topics:
            hint += f"\n  known topics (use these when relevant): {topics}"
        prompt += hint
    return prompt


SYSTEM_PROMPT = _BASE_SYSTEM_PROMPT  # backwards compat

_REDACTION_NOTE = (
    "\n\n## Redaction is ON\n"
    "Some details in tool results are replaced by placeholders such as [NAME], [EMAIL], [PHONE], "
    "[CARD], [IBAN], [ID] or [IP]. Keep placeholders exactly as written. Never guess, reconstruct "
    "or reveal the original values, and do not write personal names, emails or numbers yourself."
)


REASON_PROP = {
    "type": "string",
    "description": "One short sentence shown to the user: why you are calling this tool.",
}
MAX_FILENAME_ENUM = 200


def _analyze_document_tool(filenames: list[str] | None) -> dict:
    fname: dict = {"type": "string", "description": "Exact filename from the user's library."}
    if filenames and len(filenames) <= MAX_FILENAME_ENUM:
        fname["enum"] = list(filenames)
    return {
        "type": "function",
        "function": {
            "name": "analyze_document",
            "description": (
                "Read ONE whole document in a separate sub-agent and get back a report. Use for "
                "summaries, outlines, timelines, 'list every/all ...' inside a document, comparing parts "
                "of one document, or counting things in it. Not for single facts (use search_documents). "
                "Pass a precise task."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "filename": fname,
                    "task": {"type": "string", "description": "What the sub-agent must find or produce."},
                    "reason": REASON_PROP,
                },
                "required": ["filename", "task", "reason"],
            },
        },
    }


def make_tools(vocabulary: dict | None = None, *, web: bool = True, doc_agent: bool = False,
               filenames: list[str] | None = None) -> list:
    """Tool schemas for the model. ``web=False`` leaves out `web_search` (Module 7: the web is
    only offered after the user agrees to it). ``doc_agent=True`` adds `analyze_document`
    (plan 15). Every tool takes a required ``reason`` that the UI shows next to the step."""
    type_enum = (vocabulary or {}).get("document_types") or []
    type_prop: dict = {"type": "string", "description": "Filter to this document type only."}
    if type_enum:
        type_prop["enum"] = type_enum
    tools = [
        {
            "type": "function",
            "function": {
                "name": "search_documents",
                "description": (
                    "Semantic search over the CONTENT of the user's uploaded documents. Returns relevant text passages. "
                    "DO NOT use this to count documents, list filenames, or answer metadata questions — "
                    "use `query_data` for those. Use this only when looking for information inside document text."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "What to look for."},
                        "document_type": type_prop,
                        "topics": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": "Only search documents tagged with any of these topics.",
                        },
                        "date_from": {"type": "string", "description": "ISO date lower bound (YYYY-MM-DD)."},
                        "date_to": {"type": "string", "description": "ISO date upper bound (YYYY-MM-DD)."},
                        "filename": {"type": "string", "description": "Partial filename to restrict search."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "query_data",
                "description": (
                    "Run a structured query about the user's document library — counts, dates, types, topics. "
                    "Use for questions like 'how many documents do I have?', 'list all resumes', "
                    "'which documents are from 2024?'. Do NOT use for searching document content."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "question": {
                            "type": "string",
                            "description": "The question to answer in plain English.",
                        },
                        "sql": {
                            "type": "string",
                            "description": (
                                "A PostgreSQL SELECT query against the documents table. "
                                "Available columns: id, filename, status, chunk_count, size_bytes, "
                                "document_type, topics, doc_date, language, metadata_status, "
                                "created_at, updated_at. The user_id filter is applied automatically."
                            ),
                        },
                    },
                    "required": ["question", "sql"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "web_search",
                "description": (
                    "Search the public web. Only available after the user agreed to a web search. "
                    "Build the query from the user's question only: never include text, names or "
                    "numbers taken from the user's documents."
                ),
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Web search query."},
                    },
                    "required": ["query"],
                },
            },
        },
    ]
    if doc_agent:
        tools.append(_analyze_document_tool(filenames))
    for t in tools:
        params = t["function"]["parameters"]
        params["properties"].setdefault("reason", REASON_PROP)
        if "reason" not in params["required"]:
            params["required"].append("reason")
    return tools if web else [t for t in tools if t["function"]["name"] != "web_search"]


TOOLS = make_tools()  # default (no vocabulary)


def configure_tracing(settings: Settings) -> None:
    """The langsmith SDK reads its config from env vars."""
    os.environ["LANGSMITH_TRACING"] = "true" if settings.langsmith_tracing else "false"
    if settings.langsmith_api_key:
        os.environ["LANGSMITH_API_KEY"] = settings.langsmith_api_key
    os.environ["LANGSMITH_PROJECT"] = settings.langsmith_project


def make_client(settings: Settings) -> AsyncOpenAI:
    # Plain client: langsmith's wrap_openai crashes on providers (Gemini) that send tool-call
    # deltas with index=None, so each model call is traced by `_complete` below instead.
    # The SDK default timeout is 10 minutes: a stalled provider call then hangs the chat. 60 s per
    # attempt (2 retries) fails fast enough to show the user a clear "try again" message instead.
    return AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url,
                       timeout=LLM_TIMEOUT_S, max_retries=2)


def delta_text(chunk) -> str:
    """Text content of a streamed chunk ('' for role-only, reasoning-only or usage chunks)."""
    if not getattr(chunk, "choices", None):
        return ""
    return chunk.choices[0].delta.content or ""


def build_messages(history: list[dict], user_text: str, vocabulary: dict | None = None,
                   *, web: str = "off") -> list[dict]:
    return [
        {"role": "system", "content": build_system_prompt(vocabulary, web=web)},
        *({"role": m["role"], "content": m["content"]} for m in history),
        {"role": "user", "content": user_text},
    ]


def _accumulate_tool_calls(chunk, calls: dict[int, dict]) -> None:
    if not getattr(chunk, "choices", None):
        return
    for tc in chunk.choices[0].delta.tool_calls or []:
        if tc.index is not None:
            idx = tc.index
        else:
            # Gemini sends parallel tool calls with index=None, each complete in its own delta.
            # A delta with a new name (or a different id) starts a new call; without this, two
            # calls merged into "search_documentssearch_documents" and the next request got a 400.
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


def format_results(results: list[dict]) -> str:
    if not results:
        # Module 6: the reranker floor makes this common for off-topic questions. Say what to do
        # next, or the model keeps re-searching / tries query_data and runs out of tool rounds.
        return (
            "No passage in the user's documents is relevant to this search. "
            "Unless a clearly different search could help, answer now: tell the user their "
            "documents do not contain this information. Do not use query_data for document content."
        )
    return json.dumps(
        [
            {"document": r["filename"], "similarity": round(r["similarity"], 3), "passage": r["content"]}
            for r in results
        ]
    )


def _reduce_completion(chunks: list) -> dict:
    """Collapse streamed chunks into one trace output (content + tool calls)."""
    content, calls, usage = "", {}, None
    for ch in chunks:
        if getattr(ch, "usage", None):
            usage = ch.usage.model_dump() if hasattr(ch.usage, "model_dump") else None
        if not getattr(ch, "choices", None):
            continue
        d = ch.choices[0].delta
        content += d.content or ""
        for tc in d.tool_calls or []:
            slot = calls.setdefault(tc.index or 0, {"name": "", "arguments": ""})
            if tc.function:
                slot["name"] += tc.function.name or ""
                slot["arguments"] += tc.function.arguments or ""
    out = {"role": "assistant", "content": content, "tool_calls": list(calls.values()) or None}
    if usage:
        out["usage_metadata"] = {
            "input_tokens": usage.get("prompt_tokens"),
            "output_tokens": usage.get("completion_tokens"),
            "total_tokens": usage.get("total_tokens"),
        }
    return out


def _finish_reason(chunk) -> str:
    """The finish reason of a streamed chunk ("" when none). Gemini reports a broken tool call as
    MALFORMED_FUNCTION_CALL (sometimes prefixed "function_call_filter:")."""
    choices = getattr(chunk, "choices", None) or []
    return str(getattr(choices[0], "finish_reason", None) or "") if choices else ""


FINAL_INSTRUCTION = (
    "Answer the question using only the tool results above. If they contain nothing relevant, say "
    "that the user's documents do not contain this information. Cite the document name (or the URL "
    "for web results)."
)
EMPTY_ANSWER_ERROR = "The model returned an empty answer. Please try again."
NOT_FOUND_REPLY = "I couldn't find this in your documents."


def _flatten_for_final(messages: list[dict], base_len: int) -> list[dict]:
    """Plan 14: messages for a final, tool-free call. Keeps the system prompt and the history up to
    the current question (``messages[:base_len]``), and folds every tool result gathered since into
    one plain user message. No ``tool_calls`` and no ``role: tool`` messages remain, so a model
    can't answer with a malformed tool call (Gemini's blank MALFORMED_FUNCTION_CALL replies)."""
    head = [dict(m) for m in messages[:base_len - 1]]
    question = messages[base_len - 1].get("content") or ""
    names: dict[str, str] = {}
    results: list[str] = []
    for m in messages[base_len:]:
        for tc in m.get("tool_calls") or []:
            names[tc.get("id", "")] = tc.get("function", {}).get("name", "tool")
        if m.get("role") == "tool":
            results.append(f"[{names.get(m.get('tool_call_id', ''), 'tool')}]\n{m.get('content') or ''}")
    body = "\n\n".join(results) if results else "(no tool results were gathered)"
    return head + [{"role": "user", "content": f"Question: {question}\n\nTool results:\n{body}\n\n{FINAL_INSTRUCTION}"}]


@traceable(run_type="llm", name="chat_completion", reduce_fn=_reduce_completion)
async def _complete(client: AsyncOpenAI, model: str, messages: list[dict], tools: list | None,
                    tool_choice: str | None = None):
    """One streamed model call; yields raw chunks."""
    kwargs = {"tools": tools} if tools else {}
    if tools and tool_choice:
        kwargs["tool_choice"] = tool_choice
    stream = await client.chat.completions.create(
        model=model, messages=messages, stream=True, stream_options={"include_usage": True}, **kwargs
    )
    async for chunk in stream:
        yield chunk


@traceable(name="chat_turn", run_type="chain")
async def stream_chat(
    client: AsyncOpenAI,
    settings: Settings,
    history: list[dict],
    text: str,
    *,
    thread_id: str,
    user_id: str,
    db=None,
    search: Callable[..., list[dict]] | None = None,
    vocabulary: dict | None = None,
    sql_query: Callable[[str], str] | None = None,
    web_search: Callable[[str], list[dict]] | None = None,
    redact_names: set[str] | None = None,
    on_tool_result: Callable[[str, str], None] | None = None,
    allow_web: bool = False,
    only_filename: str | None = None,
    filenames: list[str] | None = None,
) -> AsyncIterator[dict]:
    """Yield {"event", "data"} dicts for one user turn (delta / tool_call / done).

    Module 7 fallback steps: when every document search comes back empty, the answer ends with an
    offer and ``done.next`` tells the UI what to show: ``pick_document`` (search one document,
    ``only_filename``), then ``offer_web`` (search the web, ``allow_web``). The web is never
    offered to the model unless ``allow_web`` is set.

    ``redact_names`` not None turns on redaction (plan 10): document data is redacted before
    the model sees it, and the streamed answer passes through a StreamRedactor.

    ``on_tool_result(tool_name, text)`` (plan 12) receives exactly what each tool handed the model,
    so the eval can judge whether the answer is supported by it.

    Plan 15: with ``settings.doc_agent_enabled`` (and a ``db``), the model can call
    ``analyze_document``, which runs ``doc_agent.run`` in an isolated sub-agent. Its events are
    relayed as ``subagent`` events with ``parent_id`` = the tool call id; only its report enters
    this conversation. ``filenames`` (the user's completed documents) become the tool's enum.
    """
    from app.services import doc_agent as doc_agent_svc
    from app.services import subagents
    from app.services import web_search as web_search_svc
    from app.services.redaction import StreamRedactor, redact_text
    from app.services.retrieval import SearchFilters

    redacting = redact_names is not None
    red = (lambda s: redact_text(s, redact_names)) if redacting else (lambda s: s)
    streamer = StreamRedactor(redact_names) if redacting else None

    def emit(piece: str) -> str:
        return streamer.feed(piece) if streamer else piece

    def flush() -> str:
        return streamer.flush() if streamer else ""

    web_mode = ("on" if web_search is not None else "unavailable") if allow_web else "off"
    messages = build_messages(history, text, vocabulary, web=web_mode)
    if redacting:
        messages[0]["content"] += _REDACTION_NOTE
    doc_agent_on = bool(getattr(settings, "doc_agent_enabled", False)) and db is not None
    tools = make_tools(vocabulary, web=web_mode == "on", doc_agent=doc_agent_on, filenames=filenames)
    if allow_web:
        # The user already saw "not in your documents" and agreed to the web: only the web tool,
        # or none when web search isn't configured (the prompt then says so).
        tools = [t for t in tools if t["function"]["name"] == "web_search"]
    sources: list[str] = []
    doc_searches = 0          # search_documents calls this turn
    doc_results = 0           # passages they returned in total
    searched_file: str | None = only_filename  # a filename filter was used (by the user or the model)
    web_used = False
    answer_text = ""          # everything the model wrote this turn (for the not-found check)
    base_len = len(messages)  # system + history + this question; tool rounds append after it
    lsx = {"metadata": {"ls_provider": "openai-compatible", "ls_model_name": settings.llm_model}}
    # Plan 14: the old keyword shortcut (_DATA_INTENT -> SELECT * FROM documents, no tools) is gone.
    # It caught document questions like "how many days of PTO" and Gemini answered them blank.
    # Library questions go through the query_data tool like any other tool call.

    needs_final = False       # a blank round, or the tool rounds ran out: one flattened, tool-free call
    for round_no in range(MAX_TOOL_ROUNDS):
        use_tools = search is not None
        # First round: a real question must go through a tool (documents, library or web), so the
        # model can't answer from its own knowledge (e.g. "capital of Australia" -> "Canberra").
        # Greetings and thanks stay free-form.
        force = use_tools and round_no == 0 and bool(tools) and not is_small_talk(text)
        calls: dict[int, dict] = {}
        content = ""
        finish = ""
        async for chunk in _complete(
            client,
            settings.llm_model,
            messages,
            tools if use_tools else None,
            tool_choice="required" if force else None,
            langsmith_extra=lsx,
        ):
            piece = delta_text(chunk)
            if piece:
                content += piece
                answer_text += piece
                safe = emit(piece)
                if safe:
                    yield {"event": "delta", "data": {"text": safe}}
            _accumulate_tool_calls(chunk, calls)
            finish = _finish_reason(chunk) or finish
        tail = flush()
        if tail:
            yield {"event": "delta", "data": {"text": tail}}
        if not calls:
            if not content.strip():
                log.warning("Blank model reply in round %d (finish_reason=%s); recovering", round_no, finish or "-")
                needs_final = True
            break

        tool_calls = []
        for i, c in sorted(calls.items()):
            call = {
                "id": c["id"] or f"call_{i}",
                "type": "function",
                "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
            }
            if c["extra"]:
                call["extra_content"] = c["extra"]
            tool_calls.append(call)
        messages.append({"role": "assistant", "content": content or None, "tool_calls": tool_calls})
        for tc in tool_calls:
            name = tc["function"]["name"]
            results: list[dict] = []
            active_filters: dict = {}
            try:
                call_args = json.loads(tc["function"]["arguments"] or "{}")
            except json.JSONDecodeError:
                call_args = {}
            # Plan 15: every step carries its call id and the model's one-sentence reason (shown in the UI)
            meta = {"id": tc["id"], "reason": red(str(call_args.get("reason") or ""))}

            if name == "search_documents" and search:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    query = args.get("query", "")
                    filters = SearchFilters(
                        document_type=args.get("document_type"),
                        topics=args.get("topics"),
                        date_from=args.get("date_from"),
                        date_to=args.get("date_to"),
                        filename=args.get("filename"),
                    )
                    if only_filename:  # the user picked one document: search only that one
                        filters = filters.model_copy(update={"filename": only_filename})
                    if filters.filename:
                        searched_file = filters.filename
                    active_filters = {k: v for k, v in filters.model_dump().items() if v}
                    shown_filters = {k: (red(v) if isinstance(v, str) else
                                         [red(x) if isinstance(x, str) else x for x in v] if isinstance(v, list) else v)
                                     for k, v in active_filters.items()}

                    # Decompose into sub-queries and fan out in parallel
                    decomp_model = settings.subagent_model or settings.llm_model
                    sub_queries = await subagents.decompose_query(
                        client, decomp_model, query, n=settings.subagent_count
                    )

                    # Emit a searching event for each sub-query
                    for sq in sub_queries:
                        yield {"event": "tool_call", "data": {
                            **meta, "name": name, "status": "searching",
                            "sub_query": red(sq), "filters": shown_filters,
                        }}

                    # Run all sub-queries in parallel
                    if db is not None:
                        results = await subagents.parallel_search(
                            db, settings, sub_queries,
                            filters if active_filters else None,
                            rerank_query=query,
                        )
                    else:
                        # Fallback for tests / callers that don't pass db
                        import asyncio as _aio
                        parts_list = await _aio.gather(
                            *[_aio.to_thread(search, sq, filters if active_filters else None)
                              for sq in sub_queries]
                        )
                        results = [c for part in parts_list for c in (part or [])]

                    # Emit completed event for each sub-query
                    for sq in sub_queries:
                        yield {"event": "tool_call", "data": {
                            **meta, "name": name, "status": "completed",
                            "sub_query": red(sq), "count": len(results), "filters": shown_filters,
                        }}

                    if redacting:
                        results = [{**r, "content": red(r.get("content") or ""),
                                    "filename": red(r.get("filename") or "")} for r in results]
                    out = format_results(results)
                    if not results and active_filters:
                        out += f"\n\n[Filters applied: {active_filters}. Consider retrying without filters.]"
                    sources.extend(r["filename"] for r in results)
                    doc_searches += 1
                    doc_results += len(results)
                except Exception as exc:
                    out = f"Search failed: {type(exc).__name__}"

            elif name == "query_data" and sql_query:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    sql = args.get("sql", "")
                    yield {"event": "tool_call", "data": {**meta, "name": name, "status": "searching", "filters": {}}}
                    out = await asyncio.to_thread(sql_query, sql)
                    yield {"event": "tool_call", "data": {**meta, "name": name, "status": "completed", "count": 0, "filters": {}}}
                    if not str(out).startswith(("Query rejected", "Query failed")):
                        sources.append(LIBRARY_SOURCE)
                except Exception as exc:
                    out = f"Query failed: {type(exc).__name__}"

            elif name == "analyze_document" and doc_agent_on and not allow_web:
                # Plan 15: delegate a whole-document task to an isolated sub-agent; only its report
                # comes back into this conversation.
                filename = only_filename or str(call_args.get("filename") or "")
                task = str(call_args.get("task") or text)
                searched_file = filename or searched_file
                yield {"event": "tool_call", "data": {**meta, "name": name, "status": "searching",
                                                       "filename": red(filename), "task": red(task),
                                                       "filters": {}}}
                report, info = "", {}
                async for ev in doc_agent_svc.run(client, settings, db, user_id, filename=filename,
                                                  task=task, question=text, search=search, red=red):
                    if ev["kind"] == "start" and ev.get("_filename"):
                        filename = ev["_filename"]  # the real name, e.g. for the Module 7 web offer
                        searched_file = filename
                    if ev["kind"] == "done":
                        report, info = ev["report"], ev
                    yield {"event": "subagent", "data": {"parent_id": tc["id"],
                                                         **{k: v for k, v in ev.items() if not k.startswith("_")}}}
                failed = report.startswith((doc_agent_svc.NOT_FOUND_PREFIX, doc_agent_svc.FAILED_PREFIX))
                yield {"event": "tool_call", "data": {**meta, "name": name, "status": "completed",
                                                       "filename": red(filename), "filters": {},
                                                       "parts_read": info.get("parts_read", []),
                                                       "rounds": info.get("rounds", 0), "mode": info.get("mode"),
                                                       "count": 0 if failed else 1}}
                out = f"Report from the document sub-agent on {filename}:\n{report}"
                doc_searches += 1
                if not failed:
                    doc_results += 1
                    sources.append(filename)

            elif name == "web_search" and web_search and web_mode == "on":
                try:
                    args = json.loads(tc["function"]["arguments"])
                    query = red(args.get("query", ""))
                    yield {"event": "tool_call", "data": {**meta, "name": name, "status": "searching", "filters": {}}}
                    web_results = await asyncio.to_thread(web_search, query)
                    results = web_results
                    out = web_search_svc.format_results(web_results)
                    web_used = True
                    sources.extend(r["url"] for r in web_results if r.get("url"))
                    yield {"event": "tool_call", "data": {**meta, "name": name, "status": "completed", "count": len(results), "filters": {}}}
                except Exception as exc:
                    out = f"Web search failed: {type(exc).__name__}"

            else:
                out = f"Unknown tool: {name}"
                yield {"event": "tool_call", "data": {**meta, "name": name, "status": "searching", "filters": {}}}

            # SQL and web results are plain strings; search results were redacted above
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": red(out)})
            if on_tool_result:
                on_tool_result(name, red(out))
    else:
        needs_final = True    # every round asked for tools: answer from what they returned

    if needs_final:
        # Plan 14: one call without tools and without tool messages in the history. Sending tool
        # history with tools=None is what made Gemini return blank MALFORMED_FUNCTION_CALL replies.
        async for chunk in _complete(client, settings.llm_model, _flatten_for_final(messages, base_len),
                                     None, langsmith_extra=lsx):
            piece = delta_text(chunk)
            if piece:
                answer_text += piece
                safe = emit(piece)
                if safe:
                    yield {"event": "delta", "data": {"text": safe}}
        tail = flush()
        if tail:
            yield {"event": "delta", "data": {"text": tail}}

    done: dict = {"sources": list(dict.fromkeys(s if s.startswith("http") else red(s) for s in sources))}
    step = next_step(doc_searches, doc_results, searched_file, web_used, web_mode, answer_text)
    if step:
        offer = PICK_DOCUMENT_PROMPT if step["step"] == "pick_document" else WEB_OFFER
        if not answer_text.strip():
            # The model wrote nothing: say plainly what was not found before offering the next step
            where = f"in {step['filename']}" if step.get("filename") else "in your documents"
            offer = f"I couldn't find this {where}. {offer}"
            sep = ""
        else:
            sep = "" if answer_text.endswith("\n\n") else "\n" if answer_text.endswith("\n") else "\n\n"
        piece = emit(f"{sep}{offer}") + flush()
        if piece:
            yield {"event": "delta", "data": {"text": piece}}
        if step.get("filename"):
            step["filename"] = red(step["filename"])
        done["next"] = step
    elif not answer_text.strip():
        # Plan 14: never leave a blank bubble. Searches that found nothing → a truthful "not found";
        # otherwise the model failed to answer from what it had → a visible error.
        if doc_searches and not doc_results:
            piece = emit(NOT_FOUND_REPLY) + flush()
            yield {"event": "delta", "data": {"text": piece}}
        else:
            log.warning("Blank answer after recovery (doc_searches=%d, doc_results=%d)", doc_searches, doc_results)
            yield {"event": "error", "data": {"message": EMPTY_ANSWER_ERROR}}
    yield {"event": "done", "data": done}


_SMALL_TALK = _re.compile(
    r"^\s*(hi+|hello|hey+|hiya|yo|good (morning|afternoon|evening|night)|thanks?( you)?( so much| a lot)?|thx|ty"
    r"|ok(ay)?|cool|great|nice|bye|goodbye|see you|who are you|what can you do|how are you|help)"
    r"(\s+(there|again|claude|bot|assistant))?[\s!.?,:)]*$",
    _re.IGNORECASE,
)


def is_small_talk(text: str) -> bool:
    """Greetings, thanks and "what can you do": the only messages answered without a tool."""
    return bool(_SMALL_TALK.match(text or ""))


_NOT_FOUND = _re.compile(
    r"\b(do|does|did)(n't| not) (contain|mention|include|cover|have|say|specify|provide)"
    r"|\bno (information|mention|details|data|reference|record)\b"
    r"|\bnot (mentioned|found|covered|included|specified|stated|listed|available|contained|present|addressed)\b"
    r"|\b(nothing|none) (about|on|regarding|related to)\b"
    r"|\b(couldn't|could not|can't|cannot|unable to|wasn't able to|was not able to) (find|locate)"
    r"|\b(isn't|is not|aren't|are not) (in|part of|covered by) (your|the user's|the)\b",
    _re.IGNORECASE,
)


def says_not_found(answer: str) -> bool:
    """True when the answer opens by saying the documents don't have it. Only the opening counts
    (the whole answer when short, else the first sentence): a long real answer can say "does not
    mention X" in passing."""
    text = (answer or "").strip()
    if len(text) >= 300:
        text = _re.split(r"(?<=[.!?])\s+|\n\s*\n", text, maxsplit=1)[0]
    return bool(_NOT_FOUND.search(text))


def next_step(doc_searches: int, doc_results: int, searched_file: str | None, web_used: bool,
              web_mode: str, answer: str = "") -> dict | None:
    """Module 7 fallback: what to offer after a turn whose document searches found nothing (no
    passages, or passages the answer says don't contain it)."""
    if not doc_searches or web_used or web_mode != "off":
        return None
    # A blank answer after searching (the model gave up silently) counts as not found
    if doc_results and (answer or "").strip() and not says_not_found(answer):
        return None
    if searched_file:
        return {"step": "offer_web", "filename": searched_file}
    return {"step": "pick_document"}
