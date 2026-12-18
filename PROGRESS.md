# Progress

Track your progress through the masterclass. Update this file as you complete modules - Claude Code reads this to understand where you are in the project.

## Convention
- `[ ]` = Not started
- `[-]` = In progress
- `[x]` = Completed

## Modules

### Module 1: App Shell + Observability [x]

Built per `.agent/plans/1.app-shell-observability.md`, with one deviation: the LLM is Groq (`openai/gpt-oss-120b`) via Chat Completions instead of the OpenAI Responses API, so there is no managed memory or `file_search`; history is stored in Supabase.

Verified live: Supabase auth (ES256/JWKS), streaming chat, multi-turn memory, RLS isolation between two users, LangSmith traces. Also verified in the browser: login, session persistence across reload, streaming reply with Markdown, thread switching, logout, and redirect to /login when logged out. Not exercised through the UI: rename and delete (API-tested only; the UI uses browser dialogs).


### Module 2: BYO Retrieval + Memory [x]

Plan: `.agent/plans/2.byo-retrieval-pgvector.md` (Gemini embeddings `gemini-embedding-001` @ 768 dims, Supabase pgvector, chat on Gemini).
- [x] 2A Database and storage (migration `0002`, RLS verified live)
- [x] 2B Ingestion pipeline (upload, chunk, embed, status, list, delete) verified live
- [x] 2C Retrieval tool in chat (`search_documents`), Documents page with Realtime status, search badge and sources in chat. Verified live in the browser.

Notes: chat model is `gemini-3.5-flash-lite` (the free tier of `gemini-3.5-flash` allows only 20 requests/day, and a tool-using chat turn costs 2). Gemini 3 needs its `thought_signature` echoed back with tool calls, and sends tool-call deltas with `index=None`, which breaks LangSmith's `wrap_openai`, so model calls are traced manually. Sources are shown live but not stored (the messages table has no column for them). The 0.5 similarity threshold lets weak matches into the sources list; tune it.

### Module 4: Metadata Extraction + Filtered Retrieval [x]

Plan: `.agent/plans/5.metadata-extraction.md`. Document-level metadata (type, topics, date, language, summary) extracted by an LLM at ingestion time. Retrieval filtered by those fields; chat tool schema includes filter arguments.
- [x] Migration `0005_document_metadata.sql` written (needs human to run in Supabase SQL editor)
- [x] `services/metadata_schema.py` — `DocumentMetadata` Pydantic model with normalisation
- [x] `services/metadata.py` — LLM extractor, JSON mode, retry, non-fatal
- [x] `services/ingestion.py` — metadata extracted and written at the atomic revision switch; extractor failure leaves document searchable with `metadata_status=failed`
- [x] `services/retrieval.py` — `SearchFilters` Pydantic model; `match_chunks` RPC extended with optional filter params
- [x] `services/llm.py` — filter-aware tool schema, vocabulary in system prompt, filters surfaced in SSE events
- [x] `routers/documents.py` — `POST /api/documents/{id}/metadata` re-extract endpoint; `GET /api/documents/vocabulary`
- [x] Frontend — Documents page shows type badge, topic chips, date, language, summary, metadata status, re-extract button, type filter bar; Chat searching badge shows active filters
- [x] 100 backend tests pass
- [x] Run migration `0005` in Supabase SQL editor
- [x] Live validation: new upload extracted `type=resume, language=en, date=2024-08-15, 6 topics, entities`; re-extract endpoint backfilled all 5 legacy docs; filtered RPC returns only resume chunks when `filter_document_type=resume`; Documents page shows type badges, topic chips, summaries, filter bar working (resume filter shows 2 of 6 docs); chat answers from resume correctly

### Module 3: Record Manager [-]

Plan: `.agent/plans/3.record-manager.md`. Records are identified by `(user, filename)` with a SHA-256 content hash; uploads resolve to create / unchanged / retry / update / duplicate; updates write new chunks at `revision + 1` and switch atomically so old content stays searchable until the new version is ready.
- [x] Code and unit tests (60 backend tests pass; fake DB only)
- [x] Migration `0003` applied; live validation passed against Supabase and Gemini (create, unchanged, update in place, duplicate, retry after failure, per-user isolation, existing documents still searchable)
- [ ] Browser check of the upload result messages on the Documents page (not yet run)

### Module 5: Multi-Format Support via Docling [x]

Plan: `.agent/plans/6.multi-format-docling.md`. Docling's `DocumentConverter` replaces the pypdf/python-docx parsers for PDF and DOCX, and adds HTML/HTM as accepted formats. `.txt` and `.md` keep the fast UTF-8 path.
- [x] `services/extract.py` rewritten on Docling (bytes written to a temp file, converted, exported as Markdown)
- [x] `routers/documents.py` accepts `.html` / `.htm`
- [x] Frontend upload `accept` list and hint text include HTML
- [x] `requirements.txt` regenerated (docling 2.159.0 and dependencies)
- [x] 106 backend tests pass (11 new extract tests, Docling mocked)
- [x] Live validation with real PDF, DOCX and HTML uploads
- [x] Browser check that HTML shows as an accepted type on the Documents page

### Module 6: Hybrid Search + Reranking [x]

Plan: `.agent/plans/` (inline). BM25 keyword search + vector search combined via Reciprocal Rank Fusion in a new `hybrid_search_chunks` Postgres function. Optional Cohere Rerank API as a second-stage reranker.
- [x] Migration `0006_hybrid_search.sql` — `content_ts` tsvector column + GIN index on chunks; `hybrid_search_chunks` RPC with RRF scoring and same filter params as `match_chunks`
- [x] `services/retrieval.py` — `search()` calls `hybrid_search_chunks`; `_rerank()` with Cohere `ClientV2` (graceful fallback on error)
- [x] `config.py` — `reranker_enabled`, `reranker_api_key`, `reranker_model`, `reranker_top_n`
- [x] `.env.example` — `RERANKER_*` vars documented
- [x] `requirements.txt` regenerated (cohere 7.4.0)
- [x] 113 backend tests pass (7 new hybrid/reranker tests)
- [x] Migration `0006` run in Supabase SQL editor
- [x] Live validation: chat returned detailed, accurate answer from multiple documents with source attribution; Cohere reranker active

### Module 8: Parallel Sub-Agents for Multi-Document Research [x]

Plan: `.agent/plans/8.parallel-subagents.md` (inline). When `search_documents` is called, the LLM decomposes the query into N sub-queries via a quick non-streaming call, batch-embeds all in one API call, runs all Supabase RPC calls concurrently via `asyncio.gather`, deduplicates on chunk id, and returns the merged top-k to the LLM.
- [x] `services/subagents.py` — `decompose_query` (LLM fan-out) and `parallel_search` (batch-embed + concurrent RPC + merge/dedup)
- [x] `services/llm.py` — `search_documents` branch calls decompose + parallel_search; emits one SSE `tool_call` event per sub-query (searching → completed); `db` param added to `stream_chat`; fallback to serial search when `db=None`
- [x] `config.py` — `subagent_count` (default 3) and `subagent_model` (defaults to `llm_model`)
- [x] 143 backend tests pass (13 new subagent tests); 1 pre-existing Tavily test failure unrelated to Module 8
- [x] Live browser validation: "What Python skills does the person in my documents have?" → 12 tool_call events across 3 parallel sub-queries, sources from 3 different documents (Abhimanyu_202608.pdf, Resume 7936 (2).docx, alice_resume_2024.md), rich answer covering both Alice Chen and Abhimanyu's Python skills
