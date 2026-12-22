"""Wiring the sub-agent into YOUR main agent's tool loop.

1. Add the tool:        tools = with_reasons(your_tools + [analyze_document_tool(filenames)])
2. Add the prompt line: system_prompt += SYSTEM_PROMPT_HINT
3. In your tool loop:

    elif name == "analyze_document":
        async for ev in handle_analyze_document(client, config, loader, user_id,
                                                call_id=tc_id, args=args, question=user_text):
            if ev["event"] == "result":
                tool_result = ev["data"]["tool_result"]      # -> {"role": "tool", ...} message
                if ev["data"]["found"]:
                    sources.append(ev["data"]["filename"])
            else:
                yield ev                                     # "subagent" events -> your SSE stream

Only ``tool_result`` (the report) goes into your main conversation: never the document itself.
"""
from __future__ import annotations

from typing import AsyncIterator, Callable, Optional

from .core import FAILED_PREFIX, NOT_FOUND_PREFIX, DocAgentConfig, DocumentLoader, SearchFn, run

REASON_PROP = {
    "type": "string",
    "description": "One short sentence shown to the user: why you are calling this tool.",
}
MAX_FILENAME_ENUM = 200

SYSTEM_PROMPT_HINT = (
    "\n\nUse `analyze_document` when the answer needs a WHOLE document (summary, outline, list of all X "
    "in it, timeline, comparison within one document); use your normal search for specific facts."
)


def analyze_document_tool(filenames: Optional[list[str]] = None) -> dict:
    """Tool schema for the main agent. Pass the user's ready filenames to give the model an enum."""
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
                "of one document, or counting things in it. Not for single facts (use search). "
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


def with_reasons(tools: list[dict]) -> list[dict]:
    """Add a required `reason` argument to every tool (in place, also returned) so the UI can show
    why each step runs. Works with any model; no provider "thinking" output needed."""
    for t in tools:
        params = t["function"].setdefault("parameters", {"type": "object", "properties": {}, "required": []})
        params.setdefault("properties", {}).setdefault("reason", REASON_PROP)
        req = params.setdefault("required", [])
        if "reason" not in req:
            req.append("reason")
    return tools


async def handle_analyze_document(
    client,
    config: DocAgentConfig,
    loader: DocumentLoader,
    user_id: str,
    *,
    call_id: str,
    args: dict,
    question: str = "",
    search: Optional[SearchFn] = None,
    red: Callable[[str], str] = lambda s: s,
    only_filename: Optional[str] = None,
) -> AsyncIterator[dict]:
    """Run the sub-agent for one `analyze_document` tool call.

    Yields ``{"event": "subagent", "data": {...,"parent_id": call_id}}`` events to relay to your UI
    (private "_" keys removed), then ONE ``{"event": "result", "data": {...}}`` for your loop:
    ``tool_result`` (text for the tool message), ``filename`` (the resolved real name), ``found``,
    ``parts_read``, ``rounds``, ``mode``. Don't relay the "result" event.
    """
    filename = only_filename or str(args.get("filename") or "")
    task = str(args.get("task") or question)
    report, info = "", {}
    async for ev in run(client, config, loader, user_id, filename=filename, task=task,
                        question=question, search=search, red=red):
        if ev["kind"] == "start" and ev.get("_filename"):
            filename = ev["_filename"]
        if ev["kind"] == "done":
            report, info = ev["report"], ev
        yield {"event": "subagent",
               "data": {"parent_id": call_id, **{k: v for k, v in ev.items() if not k.startswith("_")}}}
    found = not report.startswith((NOT_FOUND_PREFIX, FAILED_PREFIX))
    yield {"event": "result", "data": {
        "tool_result": f"Report from the document sub-agent on {filename}:\n{report}",
        "filename": filename, "found": found, "parts_read": info.get("parts_read", []),
        "rounds": info.get("rounds", 0), "mode": info.get("mode"),
    }}
