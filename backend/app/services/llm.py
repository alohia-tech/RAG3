"""Streaming chat via any OpenAI-compatible Chat Completions endpoint (Gemini here).

The API is stateless, so the caller sends the conversation history with every request.
The model may call the `search_documents` tool; we run it and feed results back (max 3 rounds).
"""
import asyncio
import json
import os
import re as _re
from collections.abc import AsyncIterator, Callable

from langsmith import traceable
from openai import AsyncOpenAI

from app.config import Settings

MAX_TOOL_ROUNDS = 3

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
    "**Use `web_search` only when the answer cannot come from the user's documents:**\n"
    "- Current news, public facts, prices, events not in their library.\n\n"
    "**General rules:**\n"
    "- Always cite the source (document name or URL).\n"
    "- If no tool returns relevant results, say so — don't guess.\n"
    "- For greetings or trivial chat, answer directly without any tool.\n"
    "Be clear and concise. Use Markdown when it helps."
)


def build_system_prompt(vocabulary: dict | None = None) -> str:
    prompt = _BASE_SYSTEM_PROMPT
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


def make_tools(vocabulary: dict | None = None) -> list:
    type_enum = (vocabulary or {}).get("document_types") or []
    type_prop: dict = {"type": "string", "description": "Filter to this document type only."}
    if type_enum:
        type_prop["enum"] = type_enum
    return [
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
                    "Search the web for real-time information not in the user's documents. "
                    "Use only when the question requires current news, prices, public facts, "
                    "or anything the uploaded documents cannot answer."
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
    return AsyncOpenAI(api_key=settings.llm_api_key, base_url=settings.llm_base_url)


def delta_text(chunk) -> str:
    """Text content of a streamed chunk ('' for role-only, reasoning-only or usage chunks)."""
    if not getattr(chunk, "choices", None):
        return ""
    return chunk.choices[0].delta.content or ""


def build_messages(history: list[dict], user_text: str, vocabulary: dict | None = None) -> list[dict]:
    return [
        {"role": "system", "content": build_system_prompt(vocabulary)},
        *({"role": m["role"], "content": m["content"]} for m in history),
        {"role": "user", "content": user_text},
    ]


def _accumulate_tool_calls(chunk, calls: dict[int, dict]) -> None:
    if not getattr(chunk, "choices", None):
        return
    for tc in chunk.choices[0].delta.tool_calls or []:
        idx = tc.index if tc.index is not None else 0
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


_DATA_INTENT = _re.compile(
    r"\b(how many|count|number of|list (all|my)|show (all|my)|total|recent(ly)?|last(est)?|oldest|upload(ed)?)\b",
    _re.IGNORECASE,
)


@traceable(run_type="llm", name="chat_completion", reduce_fn=_reduce_completion)
async def _complete(client: AsyncOpenAI, model: str, messages: list[dict], tools: list | None):
    """One streamed model call; yields raw chunks."""
    kwargs = {"tools": tools} if tools else {}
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
) -> AsyncIterator[dict]:
    """Yield {"event", "data"} dicts for one user turn (delta / tool_call / done).

    ``redact_names`` not None turns on redaction (plan 10): document data is redacted before
    the model sees it, and the streamed answer passes through a StreamRedactor.

    ``on_tool_result(tool_name, text)`` (plan 12) receives exactly what each tool handed the model,
    so the eval can judge whether the answer is supported by it.
    """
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

    messages = build_messages(history, text, vocabulary)
    if redacting:
        messages[0]["content"] += _REDACTION_NOTE
    tools = make_tools(vocabulary)
    sources: list[str] = []

    # For data-intent questions, run SQL directly and pass the result as context in
    # the user message so Gemini can answer without touching search_documents.
    if sql_query is not None and _DATA_INTENT.search(text):
        _sql = "SELECT * FROM documents ORDER BY id DESC"
        _result = sql_query(_sql)
        if on_tool_result:
            on_tool_result("query_data_shortcut", red(_result))
        yield {"event": "tool_call", "data": {"tool": "query_data", "status": "searching"}}
        yield {"event": "tool_call", "data": {"tool": "query_data", "status": "completed"}}
        messages[-1]["content"] = (
            f"[Document library data from SQL query]\n{red(_result)}\n\n"
            f"Using only the data above, answer this question: {text}"
        )
        async for chunk in _complete(client, settings.llm_model, messages, None,
                                     langsmith_extra={"metadata": {"ls_provider": "openai-compatible",
                                                                   "ls_model_name": settings.llm_model}}):
            piece = emit(delta_text(chunk))
            if piece:
                yield {"event": "delta", "data": {"text": piece}}
        tail = flush()
        if tail:
            yield {"event": "delta", "data": {"text": tail}}
        yield {"event": "done", "data": {"sources": []}}
        return

    for round_no in range(MAX_TOOL_ROUNDS + 1):
        use_tools = search is not None and round_no < MAX_TOOL_ROUNDS
        calls: dict[int, dict] = {}
        content = ""
        async for chunk in _complete(
            client,
            settings.llm_model,
            messages,
            tools if use_tools else None,
            langsmith_extra={"metadata": {"ls_provider": "openai-compatible", "ls_model_name": settings.llm_model}},
        ):
            piece = delta_text(chunk)
            if piece:
                content += piece
                safe = emit(piece)
                if safe:
                    yield {"event": "delta", "data": {"text": safe}}
            _accumulate_tool_calls(chunk, calls)
        tail = flush()
        if tail:
            yield {"event": "delta", "data": {"text": tail}}
        if not calls:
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
                            "name": name, "status": "searching",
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
                            "name": name, "status": "completed",
                            "sub_query": red(sq), "count": len(results), "filters": shown_filters,
                        }}

                    if redacting:
                        results = [{**r, "content": red(r.get("content") or ""),
                                    "filename": red(r.get("filename") or "")} for r in results]
                    out = format_results(results)
                    if not results and active_filters:
                        out += f"\n\n[Filters applied: {active_filters}. Consider retrying without filters.]"
                    sources.extend(r["filename"] for r in results)
                except Exception as exc:
                    out = f"Search failed: {type(exc).__name__}"

            elif name == "query_data" and sql_query:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    sql = args.get("sql", "")
                    yield {"event": "tool_call", "data": {"name": name, "status": "searching", "filters": {}}}
                    out = await asyncio.to_thread(sql_query, sql)
                    yield {"event": "tool_call", "data": {"name": name, "status": "completed", "count": 0, "filters": {}}}
                except Exception as exc:
                    out = f"Query failed: {type(exc).__name__}"

            elif name == "web_search" and web_search:
                try:
                    args = json.loads(tc["function"]["arguments"])
                    query = args.get("query", "")
                    yield {"event": "tool_call", "data": {"name": name, "status": "searching", "filters": {}}}
                    web_results = await asyncio.to_thread(web_search, query)
                    results = web_results
                    out = web_search_svc.format_results(web_results)
                    yield {"event": "tool_call", "data": {"name": name, "status": "completed", "count": len(results), "filters": {}}}
                except Exception as exc:
                    out = f"Web search failed: {type(exc).__name__}"

            else:
                out = f"Unknown tool: {name}"
                yield {"event": "tool_call", "data": {"name": name, "status": "searching", "filters": {}}}

            # SQL and web results are plain strings; search results were redacted above
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": red(out)})
            if on_tool_result:
                on_tool_result(name, red(out))

    yield {"event": "done", "data": {"sources": list(dict.fromkeys(red(s) for s in sources))}}
