# doc_subagent: a full-document sub-agent for any chat app

Chunk retrieval (RAG) is good at finding specific facts. It is bad at tasks that need a whole
document: "summarize this", "list every deadline in it", "give me the timeline". `doc_subagent`
adds one tool for those tasks, `analyze_document`. When the main chat model calls it, a separate
sub-agent reads the document and returns a short report. The main model answers from that report.

- **Isolated context.** The sub-agent sees only the document and the task. It gets no chat history
  and no other tools. The main model never sees the document text, only the report (4,000 chars
  max), so the main conversation stays small.
- **Short documents** (≤ 60k chars by default): read whole, in one model call, with no tools.
- **Long documents**: split into parts. The sub-agent gets an outline, then reads what it needs with
  `read_part(part)` and `search_in_document(query)` (if you supply a search function). Each tool
  call carries a `reason` that you can show to the user. The last round has no tools, so it always
  ends with a report. Reads are capped.
- **Grounded.** The prompt tells the sub-agent to report only what it read, and to cite "Part n" on
  the long path.
- **Visible steps.** It streams events (start, each tool call with its reason, notes, done) that
  you can relay to the UI as nested steps.

Dependencies: `openai` (any OpenAI-compatible endpoint: OpenAI, Gemini, OpenRouter, a local server).
Optional: `langsmith` for tracing, `supabase` for `SupabaseChunksLoader`. No LangChain.

## Files

```
doc_subagent/
  core.py         run(): the sub-agent loop, config, prompts, splitting, stream helpers
  loaders.py      where document text comes from: InMemoryLoader, FolderLoader, SupabaseChunksLoader
  integration.py  wiring into your main loop: tool schema, reason field, handle_analyze_document()
examples/minimal_chat.py   a complete main agent in about 100 lines (CLI)
frontend/steps.ts          event → step-state reducer (framework-free TypeScript)
frontend/StepsPanel.tsx    React + Tailwind panel that shows the steps
tests/test_doc_subagent.py no network, no database
```

Copy the `doc_subagent/` folder into your project, or put this folder on `PYTHONPATH`.

## Quick start

```bash
pip install -r requirements.txt
export LLM_BASE_URL=https://api.openai.com/v1 LLM_API_KEY=... LLM_MODEL=gpt-4o-mini
# optional: DOC_AGENT_MODEL=<a cheaper or bigger model for the sub-agent>
python examples/minimal_chat.py --folder ./my_docs "Summarize handbook.md in 5 bullets"
```

Output:

```
📄 analyze_document(handbook.md) — Summarize the handbook into 5 bullet points.
   inline: 13,281 chars, 1 part(s)
   report ready · 0 parts read · 1 rounds
<answer>
```

## 1. Give it your documents (a loader)

A loader is any object with `load(user_id, filename) -> DocText | None`. `DocText` is
`(filename, text)`. Return `None` when the user has no such document, so one user can never load
another user's file.

| Loader | Use when |
|---|---|
| `InMemoryLoader({user_id: {filename: text}})` | tests, demos |
| `FolderLoader(path, patterns=("*.txt", "*.md"))` | local files (single user) |
| `SupabaseChunksLoader(db, documents_table="documents", chunks_table="chunks")` | the text is already chunked in Postgres. It filters by `user_id` and `status="completed"`, keeps only the latest `revision`, orders by `chunk_index`, and removes chunk overlap. |

Filenames are matched loosely with `pick_document()`, in this order: exact name, then name without
punctuation or extension, then a unique substring, then a unique match on all words. So
"Brightwater handbook" finds `brightwater_employee_handbook.pdf`. If the match is ambiguous, it
returns nothing rather than guessing.

## 2. Wire it into your main chat loop

```python
from doc_subagent import (DocAgentConfig, SYSTEM_PROMPT_HINT, analyze_document_tool,
                          with_reasons, handle_analyze_document)

config = DocAgentConfig(model="gpt-4o-mini")          # see Config below
tools = with_reasons(my_tools + [analyze_document_tool(user_filenames)])
system_prompt = MY_PROMPT + SYSTEM_PROMPT_HINT        # tells the model when to use it

# ... inside your tool-call loop, for each call `tc` the model made:
if tc.name == "analyze_document":
    async for ev in handle_analyze_document(
            client, config, loader, user_id,
            call_id=tc.id, args=json.loads(tc.arguments), question=user_message,
            search=my_search,       # optional: (query, filename) -> [{"content": ...}], sync or async
            red=my_redactor,        # optional: str -> str, applied to everything it emits
            only_filename=None):    # optional: force one document
        if ev["event"] == "subagent":
            send_sse("subagent", ev["data"])          # relay to the UI
        else:                                         # ev["event"] == "result", always last
            r = ev["data"]
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": r["tool_result"]})
            if r["found"]:
                sources.append(r["filename"])
```

- `analyze_document_tool(filenames)` puts the user's filenames into an `enum` (if there are 200 or
  fewer), so the model picks a real file.
- `with_reasons(tools)` adds a required `reason` string to every tool, so your UI can show why each
  step runs. It is optional.
- If you already run your own loop, you can call `run(...)` from `core` directly. It yields the
  same events, and the last one has `report`.

## 3. Events (for the UI)

Each `subagent` event's `data` carries `parent_id` (the main tool call's id) and one `kind`:

| kind | fields |
|---|---|
| `start` | `filename`, `mode` (`inline` or `parts`), `parts`, `chars` |
| `tool_call` | `id`, `name` (`read_part` or `search_in_document`), `status` (`searching` → `done`), `reason`, `args`, `summary` |
| `thinking` | `text`: the sub-agent's notes between tool calls |
| `done` | `report`, `parts_read`, `rounds` |

The frontend files turn these into a collapsible steps panel:

```ts
import { applyToolCall, applySubagent, type Step } from './steps'
import StepsPanel from './StepsPanel'
// on SSE "tool_call": steps = applyToolCall(steps, data)
// on SSE "subagent":  steps = applySubagent(steps, data)
<StepsPanel steps={steps} streaming={isStreaming} />
```

`steps.ts` needs your main `tool_call` events to carry `id`, `name`, `status`, and optionally
`reason`, `filename` and `task`. `StepsPanel.tsx` uses Tailwind class names; replace them if you
don't use Tailwind.

## Config (`DocAgentConfig`)

| field | default | meaning |
|---|---|---|
| `model` | (required) | sub-agent model (can differ from the main model) |
| `max_rounds` | 6 | model calls on the parts path; the last one has no tools |
| `inline_chars` | 60000 | at or below this size, read the document whole in one call |
| `part_chars` | 12000 | part size on the long path (splits on headings, then paragraphs) |
| `max_parts_read` | 14 | read cap per run |
| `report_chars` | 4000 | report length limit |

## Cost and limits

- A whole-document task on a long document reads most of it. Roughly: the document size plus a
  few rounds of overhead, sent to the sub-agent model. Use a cheaper `DOC_AGENT_MODEL` if needed.
- Free tiers with low per-minute limits can hit a 429 on long documents. Errors end the run with a
  `Document analysis failed: ...` report instead of an exception.
- Only plain text goes in. Parse PDFs and other formats first (your ingestion step).

## Tests

```bash
pip install pytest openai
python -m pytest tests -q
```

These tests fake the model, so they need no network or keys.

Origin: extracted from the RAG3 project, where it ships as "plan 15: full-document sub-agent".
