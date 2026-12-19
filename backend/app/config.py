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
    llm_api_key: str
    llm_model: str = "gemini-3.5-flash-lite"
    llm_history_limit: int = 40  # past messages sent with each request
    # Optional separate model for metadata extraction (defaults to llm_model)
    metadata_model: str = ""

    # Embeddings: any OpenAI-compatible endpoint (Gemini here)
    embedding_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai/"
    embedding_api_key: str = ""
    embedding_model: str = "gemini-embedding-001"
    embedding_dim: int = 768
    retrieval_top_k: int = 5
    retrieval_min_similarity: float = 0.5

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
    return settings
