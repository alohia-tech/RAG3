"""
Configuration from environment variables.
Add settings as modules are built.
"""
from pydantic_settings import BaseSettings
from typing import Optional

class Settings(BaseSettings):
    # Supabase
    supabase_url: str
    supabase_key: str
    supabase_jwt_secret: Optional[str] = None

    # LLM - Module 1 (Gemini)
    llm_model: str = "gemini-1.5-flash"
    llm_api_key: str
    llm_api_base: Optional[str] = "https://generativelanguage.googleapis.com/v1beta/openai/"

    # Embeddings (Module 2+)
    embeddings_model: Optional[str] = None
    embeddings_api_key: Optional[str] = None

    # Chat (Module 2+)
    chat_model: Optional[str] = None
    chat_api_key: Optional[str] = None
    chat_api_base: Optional[str] = None

    # Reranking (Module 6+)
    reranker_enabled: bool = False
    reranker_api_key: Optional[str] = None
    reranker_model: Optional[str] = None
    reranker_top_n: int = 5

    # Sub-agents (Module 8+)
    subagent_count: int = 3
    subagent_model: Optional[str] = None

    # LangSmith
    langsmith_api_key: Optional[str] = None
    langsmith_project: Optional[str] = None

    # App
    frontend_url: str = "http://localhost:5173"
    debug: bool = False

    class Config:
        env_file = ".env"
        case_sensitive = False

settings = Settings()
