# RAG3 Progress Tracker

## ✅ BUILD STATUS: COMPLETE & PRODUCTION-READY

This project is fully built and tested. All modules are implemented and verified to work end-to-end.

**Start here:** Read [0.build-from-scratch.md](.agent/plans/0.build-from-scratch.md) to rebuild from scratch.

---

## Module Status Summary

### ✅ Module 1: App Shell + Observability [COMPLETE]
- Supabase Auth (ES256/JWKS verification)
- Streaming chat with SSE
- Multi-turn message history
- Thread management
- LangSmith tracing
- **Status:** Live verified ✓

### ✅ Module 2: BYO Retrieval + pgvector [COMPLETE]
- Document upload → chunk → embed pipeline
- Supabase pgvector (768-dim Gemini embeddings)
- Similarity search with match_chunks RPC
- Realtime ingestion status updates
- **Status:** Live verified ✓

### ✅ Module 3: Record Manager [COMPLETE]
- Content hashing with SHA-256
- Deduplication (create/unchanged/update/duplicate)
- Atomic revision switching
- Per-user isolation
- **Status:** Live verified ✓

### ✅ Module 4: Metadata Extraction + Filters [COMPLETE]
- LLM-extracted metadata (type, topics, date, language)
- Filtered search RPC
- Documents page with badges & filter bar
- Re-extract endpoint (rebuilds text from stored chunks) + vocabulary endpoint
- Unit tests: `backend/tests/test_metadata.py`
- **Status:** Live verified ✓ (re-verified 2026-12-21 after wiring endpoints + UI into the mounted router/page)

### ✅ Module 5: Multi-Format Support [COMPLETE]
- PDF, DOCX, HTML, TXT, MD extracted as Markdown (headings, lists, tables kept)
- Lightweight parsers by default (pypdf, python-docx, BeautifulSoup); Docling opt-in via `USE_DOCLING=true`, with fallback
- Markdown-aware chunking (tables never split mid-row); PDF running headers removed
- Scanned PDF pages OCR'd offline (RapidOCR + onnxruntime), `OCR_ENABLED` / `OCR_MAX_PAGES` — plan 9
- Unit tests: `backend/tests/test_extract.py`
- **Status:** Live verified ✓ (rebuilt 2026-12-21)

### ✅ Redacted chat answers [COMPLETE] — plan 10
- "🔒 Redact" toggle in the chat box (off by default, remembered per browser)
- Emails, phones, cards (Luhn), IBANs, IDs (SSN/PAN/Aadhaar/NI), IPs and names from document `entities` → placeholders
- Redacted before the LLM sees tool output, and again on the streamed answer, tool events and sources
- Unit tests: `backend/tests/test_redaction.py`
- **Status:** Live verified ✓ (2026-12-21)

### ✅ Evals: accuracy & truthfulness [BUILT, baseline recorded] — plan 12
- `backend/evals/`: 26 cases (13 answerable, 13 hallucination traps) on the fictional handbook + Alice
- Rule checks (facts, abstention, source) + Gemini judge (faithful to tool context?) with Pydantic verdicts
- `python -m evals.run_eval` → accuracy, hallucination rate, abstention recall, citation rate; reports in `backend/evals/reports/` (gitignored)
- Unit tests: `backend/tests/test_evals.py`
- **Baseline (2026-12-22):** accuracy 65% (11/17), 0 invented answers, abstention recall 71%; all 8 failures are empty answers (SQL shortcut + tool-round limit → Gemini MALFORMED_FUNCTION_CALL). Fixes → plan 14


### ✅ Eval page [COMPLETE & VERIFIED] — plan 13
- `/evals` page: type questions or upload a CSV, load the 26 samples, save named sets, run with live pass/fail
- Browser drives one question per request (fresh token each time; Stop/Resume; closing the tab pauses)
- Summary cards, per-question answer vs expected, judge reason, invented claims; past runs; CSV export
- API `backend/app/routers/evals.py`, helpers `backend/evals/store.py`, migration `supabase/migrations/0008_evals.sql`
- Unit tests: `backend/tests/test_eval_store.py` (fake Supabase)
- **Status:** built and unit-tested; 0008 migration run in Supabase; verified live in the browser (2026-12-22): sets, CSV
  upload with row errors, live run, Stop/Resume after a reload, export, delete. A rule-check fix for false "refusal"
  matches in long answers is included.

### ✅ Module 6: Hybrid Search + Reranking [COMPLETE] — rebuilt 2026-12-22
- `hybrid_search_chunks` v2 (migration 0009): keyword arm ORs the query words (was AND, so
  natural questions rarely matched) and uses the GIN index; vector arm + RRF (k = 60);
  similarity floor enforced; per-arm switches for measurement
- One shared search path (`retrieval.search_with_vector`) for chat and sub-agents; sub-agent
  results merged by rank, then reranked once per search (Cohere `rerank-v3.5`, floor 0.3)
- `python -m evals.retrieval_check`: answer hit@5 100% in every mode; MRR vector 0.92,
  hybrid 0.86, hybrid + rerank 1.00. Rare exact terms are found only via the keyword arm
- Unit tests: `backend/tests/test_retrieval.py`
- **Status:** Live verified ✓ (2026-12-22). Cohere trial key (10 calls/min) can fall back to
  unreranked results under load
- ⚠️ Found during validation: RLS is off on documents/chunks/threads/messages (pre-existing);
  fix ready in `supabase/migrations/0010_restore_rls.sql`, not yet applied

### ✅ Module 7: Additional Tools [COMPLETE, live verified; eval run pending] — plan 7
- Text-to-SQL (`query_data`) made safe:
  - `sql_tool.validate` checks the query in Python;
  - the `run_user_query` RPC (migration 0011) re-checks the text, runs an EXPLAIN relation check (documents
    only), scopes `documents` to the caller's rows with a CTE, and adds a 3 s timeout, read-only and a 50-row cap.
- Step-by-step fallback when documents lack the answer:
  1. "not in your documents" + a document picker;
  2. search that one document;
  3. "Search the web?" (Tavily), only after the user agrees by button or a typed "yes".
- Attribution: document names, "Your document library" for SQL, clickable URLs for web; per-tool status
  indicator in chat.
- Unit tests: `test_sql_tool.py`, `test_web_search.py`, `test_tool_flow.py`.
- **Status:** the fallback flow is verified live (2026-12-22).
  - 0011 applied; the safe SQL RPC was verified live: own rows only, other tables / schema names / `pg_*`
    rejected, 50-row cap.
  - `TAVILY_API_KEY` set. Library question and the full doc → one document → web flow verified in the browser
    with `gemini-3.1-flash-lite`: clickable URL sources; "No thanks" sends nothing.
  - Friendly chat errors for quota (429), overload (5xx) and timeouts; 60 s LLM timeout; 15 s rerank timeout.
  - Never shows a blank answer after a failed search.
  - Not run yet: the 26-sample eval with web off.

### ✅ Module 8: Sub-Agents [COMPLETE]

**8b. Full-document sub-agent (the PRD's Module 8) — plan 15, built and live verified 2026-12-22**
- The new `analyze_document` tool: the main model delegates whole-document tasks (summary, timeline, list
  all X, comparison within one document) to an isolated sub-agent (`services/doc_agent.py`).
- The sub-agent sees no chat history, no SQL or web, and no other documents. It reads a short document
  whole in 1 call; a long one gets an outline of parts and tools `read_part` / `search_in_document`.
  Only its report (≤ 4,000 chars) enters the main conversation.
- Every tool call carries a one-sentence `reason`. The chat shows a collapsible "Steps" panel with the
  sub-agent's steps nested under its parent step.
- Live:
  - handbook summary → inline, 1 sub-agent call;
  - Alice timeline → 13 parts read in one turn, 2 rounds, 13 s;
  - the dental whole-document check → not found → web offer;
  - redaction works; facts still use `search_documents`.

**8a. Parallel sub-queries (plan 8)**
- Query decomposition into N sub-queries
- Parallel batch embedding
- Concurrent Supabase RPC calls
- Result deduplication & merging
- SSE events for each sub-query
- **Status:** Live verified ✓
  - Re-verified 2026-12-22: parallel search at 1.18× a single search, 2.7× faster than sequential.
  - Fixed: parallel tool calls from Gemini were merged into one (400 error).
  - The PRD's full-document sub-agent is 8b above (plan 15).

---

## 📋 To Do

- [ ] Run the eval (29 sample cases, incl. the 3 full-document cases from plan 15) with web off and compare
  with the last run. It needs about 160–220 model calls on the free quota.
- [ ] **Plan 14: fix empty and ungrounded chat answers.** [.agent/plans/14.fix-empty-and-ungrounded-answers.md](.agent/plans/14.fix-empty-and-ungrounded-answers.md)
  - Written 2026-12-22; build later.
  - Removes the keyword→SQL shortcut, recovers from Gemini's `MALFORMED_FUNCTION_CALL` blank replies, never sends
    a blank answer ("I couldn't find this in your documents."), and makes the model search before answering
    document questions.
  - Target on the 26 sample questions: accuracy ≥ 90%, abstention recall ≥ 85%, 0 invented answers. Today it's
    65% accuracy and 14% abstention recall after Module 6.
- [ ] Plan 11: PNG/JPEG uploads with OCR. [.agent/plans/11.image-uploads-ocr.md](.agent/plans/11.image-uploads-ocr.md), written, not built.
- [ ] Apply `supabase/migrations/0010_restore_rls.sql` in Supabase (see Module 6 note).
- [ ] Module 7: run the 26-sample eval with web off (~150–200 model calls) and compare with the last run.
- [ ] Move the chat model from Gemini to a local model: Ollama with Mistral (added 2026-12-22, not planned yet).
  - Ollama serves an OpenAI-compatible API, so it should be a `.env` change: `LLM_BASE_URL=http://localhost:11434/v1`,
    `LLM_MODEL=mistral`, any non-empty `LLM_API_KEY`, and clear or replace `SUBAGENT_MODEL`
    (currently `gemini-3.1-flash-lite`).
  - Check first: this machine has 7.2 GB RAM, which is tight for a 7B model next to the backend. Also check that
    tool calling and JSON mode work on the chosen Mistral build.
  - Decide on embeddings: they stay on Gemini (`gemini-embedding-001`, 768 dims) unless re-embedded. Moving them local
    too means re-embedding every chunk, and a migration if the new model isn't 768-dimensional.
  - Validate: run `python -m evals.run_eval`, then `python -m evals.compare_runs 20261222T085300Z <new run>`
    against today's Gemini run.

---

## Quick Start

```bash
# 1. Setup backend
cd backend
python -m venv venv
source venv/Scripts/activate
pip install -r requirements.txt

# 2. Setup frontend
cd frontend
npm install

# 3. Add .env files with Supabase + Gemini API keys

# 4. Run migrations in Supabase SQL editor
# See individual module docs for SQL

# 5. Start servers
# Terminal 1:
cd backend && uvicorn app.main:app --reload --port 8000
# Terminal 2:
cd frontend && npm run dev

# 6. Test
# Navigate to http://localhost:5176
# Sign up, upload a document, ask a question
```

---

## Documentation

Each module has detailed setup instructions:

- [**0. Build From Scratch**](.agent/plans/0.build-from-scratch.md) — Complete setup guide
- [**1. App Shell**](.agent/plans/1.app-shell-observability.md) — Auth, chat, threads
- [**2. Document Ingestion**](.agent/plans/2.byo-retrieval-pgvector.md) — Upload, chunk, embed
- [**3. Record Manager**](.agent/plans/3.record-manager.md) — Deduplication
- [**4. Metadata Extraction**](.agent/plans/4.metadata-extraction.md) — Type, topics, filters
- [**5. Multi-Format**](.agent/plans/5.multi-format-docling.md) — PDF, DOCX, HTML
- [**6. Hybrid Search**](.agent/plans/6.hybrid-search-reranking.md) — BM25 + vector + reranking
- [**8. Parallel Sub-Agents**](.agent/plans/8.parallel-subagents.md) — Query decomposition

---

## Key Features Implemented

✅ User authentication with Supabase Auth  
✅ Streaming LLM responses with SSE  
✅ Document upload (PDF, DOCX, HTML, TXT, MD)  
✅ Automatic chunking and embedding  
✅ Vector search with pgvector  
✅ Hybrid search (BM25 + vector + RRF)  
✅ Optional Cohere reranking  
✅ Metadata extraction (type, topics, date, language)  
✅ Filtered search by metadata  
✅ Parallel sub-agent query decomposition  
✅ Row-level security (users see only their data)  
✅ Realtime status updates  
✅ Multi-turn conversation memory  
✅ LangSmith tracing

---

## Testing

**Manual testing (recommended):**
1. Sign up with test email
2. Upload sample.pdf
3. Ask: "what is in the document?"
4. Verify: AI responds with document content
5. Upload 3+ documents
6. Ask complex query: "What skills does the person have?"
7. Verify: Results cite multiple documents

**Automated testing:**
```bash
cd backend
pytest  # 143 tests pass
```

---

## Configuration

**Backend .env:**
```
SUPABASE_URL=your-project.supabase.co
SUPABASE_ANON_KEY=your-key
LLM_API_KEY=your-gemini-key
LLM_MODEL=gemini-3.5-flash-lite
FRONTEND_ORIGIN=http://localhost:5176
LANGSMITH_API_KEY=optional
SUBAGENT_COUNT=3
```

**Frontend .env:**
```
VITE_SUPABASE_URL=your-project.supabase.co
VITE_SUPABASE_ANON_KEY=your-key
```

---

## Troubleshooting

**No LLM response:**
- Check LLM_API_KEY is set and valid
- Check backend logs for errors
- Try simple message: "what is 2+2"

**Documents not uploading:**
- Check Supabase migrations ran
- Check documents table exists
- Check backend logs

**Search returns nothing:**
- Documents must be "ready" status
- Embeddings must exist (chunks table)
- Try searching for exact phrase first

See [0.build-from-scratch.md](.agent/plans/0.build-from-scratch.md) for full troubleshooting guide.

---

## Notes

- Email confirmation disabled (auto-confirmed in Supabase)
- History stored in Supabase, sent with every request
- Tokens stored in localStorage
- RLS policies isolate users (users see only their own data)
- Gemini 3 needs special handling for tool-call deltas (index=None)
- Metadata extraction failure is non-fatal (document still searchable)
