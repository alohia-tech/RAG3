"""doc_subagent: a full-document sub-agent for any OpenAI-compatible chat app.

The main agent calls the `analyze_document` tool; an isolated sub-agent reads ONE whole document
(in one pass if short, part by part if long) and returns only a report.
"""
from .core import (
    DocAgentConfig,
    DocText,
    DocumentLoader,
    EMPTY_REPORT,
    FAILED_PREFIX,
    NOT_FOUND_PREFIX,
    SUB_TOOLS,
    accumulate_tool_calls,
    complete,
    delta_text,
    join_chunks,
    outline,
    part_of,
    run,
    split_parts,
)
from .integration import (
    REASON_PROP,
    SYSTEM_PROMPT_HINT,
    analyze_document_tool,
    handle_analyze_document,
    with_reasons,
)
from .loaders import FolderLoader, InMemoryLoader, SupabaseChunksLoader, pick_document

__all__ = [
    "DocAgentConfig", "DocText", "DocumentLoader", "EMPTY_REPORT", "FAILED_PREFIX", "NOT_FOUND_PREFIX",
    "SUB_TOOLS", "accumulate_tool_calls", "complete", "delta_text", "join_chunks", "outline", "part_of",
    "run", "split_parts", "REASON_PROP", "SYSTEM_PROMPT_HINT", "analyze_document_tool",
    "handle_analyze_document", "with_reasons", "FolderLoader", "InMemoryLoader", "SupabaseChunksLoader",
    "pick_document",
]
__version__ = "0.1.0"
