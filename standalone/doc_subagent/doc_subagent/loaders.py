"""Ready-made DocumentLoaders. Write your own by implementing ``load(user_id, filename)``.

- ``InMemoryLoader``: {user_id: {filename: text}}; tests, demos, small apps.
- ``FolderLoader``: .txt / .md files in one folder (single-user tools, CLIs).
- ``SupabaseChunksLoader``: documents + chunks tables (the RAG3 schema, column names configurable).

All of them use ``pick_document`` so the model may name a file loosely
("Alice in Wonderland", "Brightwater handbook").
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Iterable, Optional

from .core import DocText, join_chunks


def _norm(name: str) -> str:
    return re.sub(r"[^a-z0-9]", "", (name or "").lower())


def _stem(name: str) -> str:
    return re.sub(r"\.[A-Za-z0-9]{1,5}$", "", name or "")


def pick_document(names: Iterable[str], wanted: str) -> Optional[str]:
    """Resolve a loosely written filename to one of ``names``; None when nothing or several match.

    Order: exact → same letters/digits ignoring extension → unique substring → unique all-words match.
    """
    names = list(names)
    if wanted in names:
        return wanted
    want = _norm(_stem(wanted))
    if not want:
        return None
    same = [n for n in names if _norm(_stem(n)) == want]
    if same:
        return same[0]
    partial = [n for n in names if want in _norm(n)]
    if len(partial) == 1:
        return partial[0]
    words = [_norm(w) for w in re.split(r"[\s_\-.]+", _stem(wanted)) if _norm(w)]
    by_words = [n for n in names if words and all(w in _norm(n) for w in words)]
    return by_words[0] if len(by_words) == 1 else None


class InMemoryLoader:
    def __init__(self, docs: dict[str, dict[str, str]]):
        self.docs = docs  # {user_id: {filename: text}}

    def load(self, user_id: str, filename: str) -> Optional[DocText]:
        mine = self.docs.get(user_id) or {}
        name = pick_document(mine, filename)
        return DocText(document_id=name, filename=name, text=mine[name]) if name else None


class FolderLoader:
    """Every user sees the same folder: meant for single-user tools."""

    def __init__(self, folder: str | Path, patterns: tuple[str, ...] = ("*.txt", "*.md")):
        self.folder = Path(folder)
        self.patterns = patterns

    def load(self, user_id: str, filename: str) -> Optional[DocText]:
        files = {p.name: p for pat in self.patterns for p in self.folder.glob(pat) if p.is_file()}
        name = pick_document(files, filename)
        if not name:
            return None
        return DocText(document_id=name, filename=name, text=files[name].read_text(encoding="utf-8", errors="replace"))


class SupabaseChunksLoader:
    """Documents stored as chunks (any supabase-py / postgrest client).

    Expects a documents table (id, user_id, filename, status[, revision]) and a chunks table
    (document_id, chunk_index, content[, revision]). Pass the client authenticated AS THE USER if
    you rely on Row-Level Security; the user_id filter is applied either way.
    """

    def __init__(self, db, *, documents_table: str = "documents", chunks_table: str = "chunks",
                 ready_status: str | None = "completed", use_revision: bool = True):
        self.db = db
        self.documents_table = documents_table
        self.chunks_table = chunks_table
        self.ready_status = ready_status
        self.use_revision = use_revision

    def load(self, user_id: str, filename: str) -> Optional[DocText]:
        cols = "id,filename" + (",revision" if self.use_revision else "")
        q = self.db.table(self.documents_table).select(cols).eq("user_id", user_id)
        if self.ready_status:
            q = q.eq("status", self.ready_status)
        docs = q.execute().data or []
        name = pick_document([d["filename"] for d in docs], filename)
        if not name:
            return None
        doc = next(d for d in docs if d["filename"] == name)
        cq = self.db.table(self.chunks_table).select("chunk_index,content").eq("document_id", doc["id"])
        if self.use_revision and doc.get("revision") is not None:
            cq = cq.eq("revision", doc["revision"])
        chunks = cq.order("chunk_index").execute().data or []
        return DocText(document_id=doc["id"], filename=doc["filename"], text=join_chunks(chunks))
