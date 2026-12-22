"""Background ingestion: extract -> chunk -> embed -> store vectors, tracking status.

New chunks are written at `revision + 1`, which search ignores. One UPDATE of the document then
switches `documents.revision`, making the new chunks live and the old ones stale in a single step.
A failure at any point therefore leaves the previously ingested content untouched and searchable.
"""
import logging
from collections.abc import Callable
from datetime import datetime, timezone

from supabase import Client

from app.config import Settings
from app.services.chunking import chunk_text
from app.services.embeddings import embed_texts
from app.services.extract import extract_text
from app.services import metadata as metadata_svc

log = logging.getLogger(__name__)
INSERT_BATCH = 50


def _set(db: Client, document_id: str, **fields) -> None:
    fields["updated_at"] = datetime.now(timezone.utc).isoformat()
    db.table("documents").update(fields).eq("id", document_id).execute()


def process_document(
    db: Client,
    settings: Settings,
    document_id: str,
    user_id: str,
    data: bytes,
    filename: str = "file.txt",
    on_success: Callable[[], None] | None = None,
) -> None:
    new_rev: int | None = None
    try:
        print(f"[INGESTION-START] Document {document_id}: {filename}", flush=True)
        log.info(f"[INGESTION] Starting ingestion for {filename} (doc_id: {document_id})")
        current = db.table("documents").select("revision").eq("id", document_id).execute().data
        new_rev = ((current[0].get("revision") or 0) if current else 0) + 1
        print(f"[INGESTION-UPDATE] Setting to processing (rev={new_rev})", flush=True)
        _set(db, document_id, status="processing", error=None)
        print(f"[INGESTION-PROCESSING] Status updated", flush=True)

        text = extract_text(
            filename, data,
            use_docling=settings.use_docling,
            ocr=settings.ocr_enabled,
            ocr_max_pages=settings.ocr_max_pages,
        )
        chunks = chunk_text(text)
        if not chunks:
            raise ValueError("File contains no text")
        vectors = embed_texts(settings, chunks)
        rows = [
            {
                "document_id": document_id,
                "user_id": user_id,
                "chunk_index": i,
                "content": c,
                "embedding": v,
                "revision": new_rev,
            }
            for i, (c, v) in enumerate(zip(chunks, vectors))
        ]
        for i in range(0, len(rows), INSERT_BATCH):
            db.table("chunks").insert(rows[i : i + INSERT_BATCH]).execute()

        # Extract metadata (non-fatal: failure leaves document searchable)
        meta_fields: dict = {"metadata_status": "failed"}
        try:
            meta = metadata_svc.extract_metadata(settings, filename, text)
            meta_fields = meta.to_db_fields()
        except Exception as meta_exc:
            log.warning("metadata extraction failed for %s: %s", document_id, meta_exc)
            meta_fields = {
                "metadata_status": "failed",
                "metadata": {"error": str(meta_exc)[:200]},
            }

        # Atomic switch: from here on, search sees only the new revision
        _set(db, document_id, status="completed", chunk_count=len(rows), revision=new_rev,
             error=None, **meta_fields)
        print(f"[INGESTION-SUCCESS] Completed with {len(rows)} chunks", flush=True)
    except Exception as exc:
        print(f"[INGESTION-ERROR] Failed: {exc}", flush=True)
        log.exception("ingestion failed for %s", document_id)
        try:
            if new_rev is not None:  # drop the half-written new revision; the live one is untouched
                db.table("chunks").delete().eq("document_id", document_id).eq("revision", new_rev).execute()
            _set(db, document_id, status="failed", error=f"{type(exc).__name__}: {exc}"[:300])
        except Exception:
            print(f"[INGESTION-ERROR] Could not record failure", flush=True)
            log.exception("could not record failure for %s", document_id)
        return

    # Best-effort cleanup of the superseded version (already invisible to search)
    try:
        db.table("chunks").delete().eq("document_id", document_id).neq("revision", new_rev).execute()
        if on_success:
            on_success()
    except Exception:
        log.exception("cleanup after ingestion failed for %s", document_id)
