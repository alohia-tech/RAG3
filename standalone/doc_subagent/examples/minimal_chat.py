"""Smallest working main agent that delegates whole-document work to the sub-agent.

    pip install openai
    set LLM_BASE_URL / LLM_API_KEY / LLM_MODEL   (any OpenAI-compatible endpoint)
    python examples/minimal_chat.py --folder ./my_docs "Summarize handbook.md section by section"

It prints each step (with the model's reason), the sub-agent's nested steps, and the answer.
The main agent here has only one tool (analyze_document); in a real app it sits next to your
search tool. Run from the standalone/doc_subagent folder (or pip install -e it).
"""
from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # allow running without installing

from openai import AsyncOpenAI  # noqa: E402

from doc_subagent import (  # noqa: E402
    SYSTEM_PROMPT_HINT, DocAgentConfig, FolderLoader, accumulate_tool_calls, analyze_document_tool,
    complete, delta_text, handle_analyze_document, with_reasons,
)

SYSTEM = ("You answer questions about the user's documents. Use only tool results; if they don't "
          "contain the answer, say so. Cite the filename." + SYSTEM_PROMPT_HINT)


async def chat(question: str, folder: str) -> None:
    client = AsyncOpenAI(base_url=os.environ.get("LLM_BASE_URL"), api_key=os.environ.get("LLM_API_KEY"),
                         timeout=60, max_retries=2)
    model = os.environ.get("LLM_MODEL", "gpt-4o-mini")
    loader = FolderLoader(folder)
    files = sorted(p.name for p in Path(folder).iterdir() if p.suffix in (".txt", ".md"))
    tools = with_reasons([analyze_document_tool(files)])
    config = DocAgentConfig(model=os.environ.get("DOC_AGENT_MODEL", model))
    messages = [{"role": "system", "content": SYSTEM}, {"role": "user", "content": question}]

    for round_no in range(4):
        calls: dict[int, dict] = {}
        text = ""
        async for chunk in complete(client, model, messages, tools if round_no < 3 else None):
            piece = delta_text(chunk)
            text += piece
            print(piece, end="", flush=True)
            accumulate_tool_calls(chunk, calls)
        if not calls:
            print()
            return
        tool_calls = [{"id": c["id"] or f"call_{i}", "type": "function",
                       "function": {"name": c["name"], "arguments": c["arguments"] or "{}"},
                       **({"extra_content": c["extra"]} if c["extra"] else {})}
                      for i, c in sorted(calls.items())]
        messages.append({"role": "assistant", "content": text or None, "tool_calls": tool_calls})
        for tc in tool_calls:
            args = json.loads(tc["function"]["arguments"] or "{}")
            print(f"\n📄 {tc['function']['name']}({args.get('filename')}) — {args.get('reason', '')}")
            result = "Unknown tool"
            if tc["function"]["name"] == "analyze_document":
                async for ev in handle_analyze_document(client, config, loader, "local-user",
                                                        call_id=tc["id"], args=args, question=question):
                    d = ev["data"]
                    if ev["event"] == "result":
                        result = d["tool_result"]
                        print(f"   report ready · {len(d['parts_read'])} parts read · {d['rounds']} rounds")
                    elif d["kind"] == "start":
                        print(f"   {d['mode']}: {d['chars']:,} chars, {d['parts']} part(s)")
                    elif d["kind"] == "tool_call" and d["status"] == "done":
                        what = f"Part {d['args'].get('part')}" if d["name"] == "read_part" else f"\"{d['args'].get('query')}\""
                        print(f"   ✓ {d['name']} {what} — {d['reason']} · {d['summary']}")
            messages.append({"role": "tool", "tool_call_id": tc["id"], "content": result})
    print()


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("question")
    ap.add_argument("--folder", default=".")
    a = ap.parse_args()
    asyncio.run(chat(a.question, a.folder))
