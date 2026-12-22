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

### ✅ Module 6: Hybrid Search + Reranking [COMPLETE]
- BM25 keyword search (tsvector + GIN)
- pgvector semantic search
- Reciprocal Rank Fusion (RRF)
- Optional Cohere reranking
- **Status:** Live verified ✓

### ✅ Module 8: Parallel Sub-Agents [COMPLETE]
- Query decomposition into N sub-queries
- Parallel batch embedding
- Concurrent Supabase RPC calls
- Result deduplication & merging
- SSE events for each sub-query
- **Status:** Live verified ✓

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
