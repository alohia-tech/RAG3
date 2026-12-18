from __future__ import annotations

import re
from datetime import date
from typing import List, Optional

from pydantic import BaseModel, field_validator, model_validator

DOCUMENT_TYPES = {
    "resume", "policy", "report", "contract", "article",
    "manual", "notes", "other",
}

_MAX_TOPICS = 8
_MAX_ENTITIES = 10
_MAX_SUMMARY = 500   # characters
_MAX_TITLE = 200


class DocumentMetadata(BaseModel):
    title: Optional[str] = None
    summary: Optional[str] = None
    document_type: str = "other"
    topics: List[str] = []
    entities: List[str] = []
    language: Optional[str] = None
    doc_date: Optional[date] = None

    @field_validator("document_type", mode="before")
    @classmethod
    def normalise_type(cls, v):
        if not v:
            return "other"
        s = str(v).strip().lower()
        return s if s in DOCUMENT_TYPES else "other"

    @field_validator("topics", mode="before")
    @classmethod
    def normalise_topics(cls, v):
        if not v:
            return []
        seen, out = set(), []
        for t in v:
            t = re.sub(r"\s+", " ", str(t).strip().lower())
            if t and t not in seen:
                seen.add(t)
                out.append(t)
        return out[:_MAX_TOPICS]

    @field_validator("entities", mode="before")
    @classmethod
    def cap_entities(cls, v):
        if not v:
            return []
        return [str(e).strip() for e in v if str(e).strip()][:_MAX_ENTITIES]

    @field_validator("summary", mode="before")
    @classmethod
    def trim_summary(cls, v):
        if not v:
            return None
        return str(v).strip()[:_MAX_SUMMARY] or None

    @field_validator("title", mode="before")
    @classmethod
    def trim_title(cls, v):
        if not v:
            return None
        return str(v).strip()[:_MAX_TITLE] or None

    @field_validator("language", mode="before")
    @classmethod
    def normalise_language(cls, v):
        if not v:
            return None
        s = re.sub(r"[^a-zA-Z]", "", str(v).strip().lower())[:2]
        return s if s else None

    @field_validator("doc_date", mode="before")
    @classmethod
    def coerce_date(cls, v):
        if v is None:
            return None
        if isinstance(v, date):
            return v
        try:
            s = str(v).strip()
            # accept YYYY, YYYY-MM, YYYY-MM-DD
            if re.fullmatch(r"\d{4}", s):
                return date(int(s), 1, 1)
            if re.fullmatch(r"\d{4}-\d{2}", s):
                y, m = s.split("-")
                return date(int(y), int(m), 1)
            return date.fromisoformat(s)
        except Exception:
            return None

    def to_db_fields(self) -> dict:
        return {
            "document_type":  self.document_type,
            "topics":         self.topics,
            "doc_date":       self.doc_date.isoformat() if self.doc_date else None,
            "language":       self.language,
            "metadata": {
                "title":    self.title,
                "summary":  self.summary,
                "entities": self.entities,
            },
            "metadata_status": "extracted",
        }
