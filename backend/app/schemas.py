from datetime import date, datetime
from typing import Any, Dict, List, Optional
from uuid import UUID

from pydantic import BaseModel, Field


class ThreadOut(BaseModel):
    id: UUID
    title: str
    created_at: datetime
    updated_at: datetime


class ThreadCreate(BaseModel):
    title: str = Field(default="New chat", min_length=1, max_length=200)


class ThreadUpdate(BaseModel):
    title: str = Field(min_length=1, max_length=200)


class MessageOut(BaseModel):
    id: UUID
    thread_id: UUID
    role: str
    content: str
    created_at: datetime


class ChatRequest(BaseModel):
    thread_id: UUID | None = None
    message: str = Field(min_length=1, max_length=20000)
    redact: bool = False  # plan 10: redact identifiers and known names in the answer
    # Module 7 fallback steps: search only this one document / the user agreed to a web search
    only_filename: str | None = Field(default=None, max_length=500)
    allow_web: bool = False


class DocumentOut(BaseModel):
    id: UUID
    filename: str
    status: str
    error: Optional[str] = None
    chunk_count: int = 0
    size_bytes: Optional[int] = None
    created_at: datetime
    updated_at: datetime
    # metadata fields (null for documents without migration 0005 applied)
    document_type: Optional[str] = None
    topics: List[str] = []
    doc_date: Optional[date] = None
    language: Optional[str] = None
    metadata: Dict[str, Any] = {}
    metadata_status: str = "pending"


class UploadResult(BaseModel):
    document: DocumentOut
    action: str  # create | update | retry | unchanged | duplicate
    message: str


class MetadataVocabulary(BaseModel):
    document_types: List[str]
    topics: List[str]
