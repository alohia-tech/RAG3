# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

RAG app with chat (default) and document ingestion interfaces. Config via env vars, no admin UI.

## Stack
- Frontend: React + Vite + Tailwind + shadcn/ui
- Backend: Python + FastAPI
- Database: Supabase (Postgres, pgvector, Auth, Storage, Realtime)
- LLM: OpenAI (Module 1), OpenRouter (Module 2+)
- Observability: LangSmith

## Rules
- Python backend must use a `venv` virtual environment
- No LangChain, no LangGraph - raw SDK calls only
- Use Pydantic for structured LLM outputs
- All tables need Row-Level Security - users only see their own data
- Stream chat responses via SSE
- Use Supabase Realtime for ingestion status updates
- Module 2+ uses stateless completions - store and send chat history yourself
- Ingestion is manual file upload only - no connectors or automated pipelines

## Planning
- Save all plans to `.agent/plans/` folder
- Naming convention: `{sequence}.{plan-name}.md` (e.g., `1.auth-setup.md`, `2.document-ingestion.md`)
- Plans should be detailed enough to execute without ambiguity
- Each task in the plan must include at least one validation test to verify it works
- Assess complexity and single-pass feasibility - can an agent realistically complete this in one go?
- Include a complexity indicator at the top of each plan:
  - ✅ **Simple** - Single-pass executable, low risk
  - ⚠️ **Medium** - May need iteration, some complexity
  - 🔴 **Complex** - Break into sub-plans before executing

## Development Flow
1. **Plan** - Create a detailed plan and save it to `.agent/plans/`
2. **Build** - Execute the plan to implement the feature
3. **Validate** - Test and verify the implementation works correctly. Use browser testing where applicable via an appropriate MCP
4. **Iterate** - Fix any issues found during validation

## Development

### Backend
```bash
# Setup
cd backend
python -m venv venv
venv\Scripts\activate          # Windows
# source venv/bin/activate    # macOS/Linux
pip install -r requirements.txt

# Run
uvicorn app.main:app --reload

# Test
pytest                         # Run all tests
pytest -k test_name           # Run single test
pytest -v                     # Verbose output

# Answer-quality eval (plan 12): needs EVAL_EMAIL/EVAL_PASSWORD in .env or EVAL_ACCESS_TOKEN
python -m evals.run_eval                  # all 29 sample cases, rules + AI judge
python -m evals.run_eval --no-judge --limit 5
```

### Frontend
```bash
# Setup
cd frontend
npm install

# Run
npm run dev                   # Start dev server (usually http://localhost:5173)

# Test
npm test                      # Run tests
npm run build                 # Production build
```

### Database
- Migrations live in `supabase/migrations/`
- Run migrations in Supabase SQL editor or via `supabase migrations up`
- All tables must have RLS enabled with user_id isolation

## Project Structure

```
backend/
├── app/
│   ├── main.py              # FastAPI app, auth, SSE endpoints
│   ├── config.py            # Settings from env vars
│   ├── routers/
│   │   ├── auth.py          # Auth endpoints
│   │   ├── chat.py          # Chat/threads endpoints
│   │   ├── documents.py     # Ingestion/retrieval endpoints
│   │   └── evals.py         # Eval page API (sets, runs, one question per request)
│   └── services/
│       ├── llm.py           # LLM calls, tool definitions, streaming
│       ├── retrieval.py     # Vector search, hybrid search, reranking
│       ├── ingestion.py     # Upload, chunking, embedding
│       ├── metadata.py      # Metadata extraction
│       ├── record_manager.py # Deduplication, content hashing
│       ├── subagents.py     # Query decomposition, parallel search
│       ├── doc_agent.py     # Full-document sub-agent behind analyze_document (plan 15)
│       └── supabase_client.py # DB client init
├── evals/                   # Answer-quality eval: cases, rule checks, judge, runner (plan 12/13)
├── tests/                   # Unit tests (no DB calls; use fixtures)
├── requirements.txt
└── .env

frontend/
├── src/
│   ├── components/
│   │   ├── Chat.tsx         # Chat UI, message list
│   │   ├── Documents.tsx    # Upload, document list, filters
│   │   └── ...
│   ├── pages/
│   │   ├── ChatPage.tsx
│   │   ├── LoginPage.tsx
│   │   └── DocumentsPage.tsx
│   ├── lib/
│   │   ├── auth.ts          # Supabase auth client
│   │   └── api.ts           # API client for backend
│   ├── App.tsx
│   └── main.tsx
├── index.html
├── vite.config.ts
├── tailwind.config.ts
└── .env

supabase/
├── migrations/
│   ├── 0001_threads_messages.sql
│   ├── 0002_documents_chunks_embeddings.sql
│   ├── 0003_record_manager.sql
│   ├── 0005_document_metadata.sql
│   ├── 0006_hybrid_search.sql
│   ├── 0007_text_to_sql.sql
│   ├── 0008_evals.sql
│   ├── 0009_hybrid_search_v2.sql
│   └── 0010_restore_rls.sql
└── schema.sql

.agent/
└── plans/
    ├── 1.app-shell-observability.md
    ├── 2.byo-retrieval-pgvector.md
    ├── 3.record-manager.md
    ├── 4.metadata-extraction.md
    ├── 5.multi-format-docling.md
    ├── 6.hybrid-search-reranking.md
    ├── 7.additional-tools.md
    └── 8.parallel-subagents.md
```

## Architecture Highlights

**8-module progression** (each module builds on the last):
1. **App Shell** — Auth, chat UI, LLM integration
2. **BYO Retrieval** — Document upload, chunking, embedding, pgvector search
3. **Record Manager** — Content hashing, deduplication, versioning
4. **Metadata Extraction** — LLM-extracted metadata, filtered retrieval
5. **Multi-Format** — PDF/DOCX/HTML/Markdown parsing via Docling
6. **Hybrid Search** — BM25 keyword + vector search via RRF + reranking
7. **Additional Tools** — Text-to-SQL, web search fallbacks
8. **Parallel Sub-Agents** — Query decomposition, concurrent search, merged results

**Key patterns:**
- **Stateless chat** (Module 2+): Frontend sends full history with each request; backend stores it in Supabase
- **Tool calling**: LLM requests tools (search_documents, text_to_sql, web_search), agent runs them, returns results
- **SSE streaming**: Chat responses stream via Server-Sent Events; tool calls emit events as they complete
- **Supabase Realtime**: Ingestion status (queued → uploading → embedding → ready) pushed to frontend in real-time
- **RLS everywhere**: Every table has `(auth.uid() = user_id)` check; users only see their own data
- **Pydantic models**: Structured LLM outputs (metadata extraction, tool params, etc.)

## For Future Claude Instances

- Check **PROGRESS.md** to see which modules are complete
- Each module has a **detailed plan** in `.agent/plans/` — read it before building
- **Validation is live**: After building, test in the browser (chat, upload, search, filters). Don't rely on unit tests alone.
- **Scope questions?** Check **PRD.md** for what's in/out of scope
- **Environment variables**: Copy `.env.example` to `.env` in both `backend/` and `frontend/`, fill with real credentials
- **Database**: Supabase SQL editor runs migrations; `supabase/migrations/` is source of truth

## Progress
Check PROGRESS.md for current module status. Update it as you complete tasks.