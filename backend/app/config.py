from functools import lru_cache
import os

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    supabase_url: str
    supabase_anon_key: str = ""
    # Only needed for projects that still sign JWTs with the legacy HS256 secret.
    # Newer projects use asymmetric keys, verified via the JWKS endpoint.
    supabase_jwt_secret: str = ""

    # Any OpenAI-compatible endpoint (Groq here)
    llm_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    llm_api_key: str = ""  # Will be populated from GOOGLE_API_KEY if not set
    llm_model: str = "gemini-3.5-flash-lite"
    llm_history_limit: int = 10  # past messages sent with each request (optimized for speed)
    # Optional separate model for metadata extraction (defaults to llm_model)
    metadata_model: str = ""

    # Embeddings: any OpenAI-compatible endpoint (Gemini here)
    embedding_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    embedding_api_key: str = ""
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    retrieval_top_k: int = 5
    # Module 6: pool fetched from hybrid search when the reranker reorders it
    retrieval_candidates: int = 20
    # Module 6: vector-arm similarity floor (keyword hits are kept regardless).
    # Calibrated with `python -m evals.retrieval_check`; 0.0 = off.
    retrieval_min_similarity: float = 0.0

    # Module 5: Docling (PyTorch layout/OCR models) for PDF/DOCX/HTML. Off by default:
    # it can use several GB of RAM per document. Falls back to lightweight parsers on failure.
    use_docling: bool = False

    # Plan 9: OCR for scanned PDF pages (RapidOCR + onnxruntime, offline). ~3 s per page.
    ocr_enabled: bool = True
    ocr_max_pages: int = 50

    reranker_enabled: bool = False
    reranker_api_key: str = ""
    reranker_model: str = "rerank-v3.5"
    reranker_top_n: int = 5
    # Drop reranked hits below this (noise only). Was 0.3, but on the ~5,000-char handbook chunks the
    # real answer to "deadline for carried-over PTO?" scores 0.235 while the off-topic dental
    # question scores 0.317: no floor separates them. Relevance is left to the answer step; the
    # Module 7 not-found check still offers the next step. 0.0 = keep all.
    reranker_min_score: float = 0.1

    tavily_api_key: str = ""

    langsmith_tracing: bool = True
    langsmith_api_key: str = ""
    langsmith_project: str = "agentic-rag"

    frontend_origin: str = "http://localhost:5173"

    # Module 8: parallel sub-agent fan-out for search_documents
    subagent_count: int = 3   # number of sub-queries to generate and run in parallel
    subagent_model: str = ""  # LLM model for decomposition; defaults to llm_model when empty

    # Plan 15 (PRD Module 8): full-document sub-agent behind the analyze_document tool
    doc_agent_enabled: bool = True
    doc_agent_model: str = ""            # empty -> subagent_model -> llm_model
    doc_agent_max_rounds: int = 6        # tool rounds before it must write its report
    doc_agent_inline_chars: int = 60000  # documents up to this size are given whole (1 call, no tools)
    doc_agent_part_chars: int = 12000    # size of one part for read_part
    doc_agent_max_parts_read: int = 14   # read_part cap per run
    doc_agent_report_chars: int = 4000   # the report handed back to the main agent is cut to this

    # Plan 12: eval CLI (python -m evals.run_eval). Credentials are only read by the eval script.
    eval_judge_model: str = ""  # defaults to llm_model
    eval_email: str = ""
    eval_password: str = ""


@lru_cache
def get_settings() -> Settings:
    settings = Settings()
    # Fallback: use SUPABASE_KEY if SUPABASE_ANON_KEY not set
    if not settings.supabase_anon_key:
        settings.supabase_anon_key = os.getenv("SUPABASE_KEY", "")
    # Fallback: use GOOGLE_API_KEY for LLM if LLM_API_KEY not set
    if not settings.llm_api_key:
        settings.llm_api_key = os.getenv("GOOGLE_API_KEY", "")
    # Fallback: use GOOGLE_API_KEY for embeddings if not set
    if not settings.embedding_api_key:
        settings.embedding_api_key = os.getenv("GOOGLE_API_KEY", "")
    return settings
