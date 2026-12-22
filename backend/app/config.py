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
    retrieval_min_similarity: float = 0.5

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

    tavily_api_key: str = ""

    langsmith_tracing: bool = True
    langsmith_api_key: str = ""
    langsmith_project: str = "agentic-rag"

    frontend_origin: str = "http://localhost:5173"

    # Module 8: parallel sub-agent fan-out for search_documents
    subagent_count: int = 3   # number of sub-queries to generate and run in parallel
    subagent_model: str = ""  # LLM model for decomposition; defaults to llm_model when empty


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
