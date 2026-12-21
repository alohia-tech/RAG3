"""Document upload, listing, deletion for Module 2+3 (ingestion + deduplication).

Every route is scoped to the logged-in user (verified Supabase JWT). The DB client
acts as that user, so RLS applies; queries also filter on user_id explicitly.
"""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.config import get_settings
from app.deps import get_db
from app.services.record_manager import hash_file, check_record, record_upload
from app.services import ingestion

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx", ".html", ".htm"}
MAX_FILE_SIZE = 5 * 1024 * 1024
LIST_COLS = (
    "id, filename, status, error, size_bytes, created_at, chunk_count, "
    "document_type, topics, doc_date, language, metadata, metadata_status"
)


def _get_doc(db: Client, user_id: str, document_id: str) -> dict | None:
    rows = db.table("documents").select("*").eq("id", document_id).eq("user_id", user_id).execute().data
    return rows[0] if rows else None


@router.post("")
async def upload_document(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
) -> dict:
    """Upload a document for ingestion with deduplication (Module 2+3)."""
    if not file.filename:
        raise HTTPException(400, "No filename provided")
    if Path(file.filename).suffix.lower() not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, "File type not supported")

    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(413, "File too large. Max 5 MB")

    content_hash = hash_file(contents)
    settings = get_settings()

    try:
        action, existing_id = await check_record(db, user.id, file.filename, content_hash)

        if action == "unchanged":
            doc = _get_doc(db, user.id, existing_id)
            if doc and doc.get("status") != "failed":
                return {"document": doc, "action": "unchanged",
                        "message": "File unchanged - no duplicate chunks created"}
            action = "retry"  # same content but last ingestion failed: process it again

        if action in ("update", "retry"):
            # Same filename: re-ingest into the existing document (ingestion swaps revisions atomically)
            document_id = existing_id
            db.table("documents").update({
                "size_bytes": len(contents), "content_hash": content_hash, "status": "processing",
            }).eq("id", document_id).eq("user_id", user.id).execute()
        else:  # create
            document_id = str(uuid4())
            db.table("documents").insert({
                "id": document_id,
                "user_id": user.id,
                "filename": file.filename,
                "storage_path": f"{user.id}/{document_id}/{file.filename}",
                "mime_type": file.content_type or "application/octet-stream",
                "status": "processing",
                "size_bytes": len(contents),
                "content_hash": content_hash,
                "revision": 0,
            }).execute()

        await record_upload(db, user.id, file.filename, content_hash, document_id)

        # Run ingestion synchronously during the request; failures are recorded on the document
        ingestion.process_document(db, settings, document_id, user.id, contents, file.filename)

        doc = _get_doc(db, user.id, document_id)
        messages = {"create": "Document uploaded successfully",
                    "update": "File updated - new revision ingested",
                    "retry": "Previous ingestion failed - processed again"}
        return {"document": doc, "action": action, "message": messages[action]}

    except HTTPException:
        raise
    except Exception as e:
        log.exception("Upload error")
        raise HTTPException(500, f"Upload failed: {e}")


@router.get("")
async def list_documents(
    limit: int = 50,
    offset: int = 0,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
) -> list:
    """List the logged-in user's documents, newest first."""
    try:
        return (db.table("documents")
                .select(LIST_COLS)
                .eq("user_id", user.id)
                .order("created_at", desc=True)
                .range(offset, offset + limit - 1)
                .execute()
                .data)
    except Exception as e:
        log.error(f"List error: {e}")
        raise HTTPException(500, f"List failed: {e}")


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
) -> dict:
    """Delete one of the logged-in user's documents (chunks cascade)."""
    try:
        res = db.table("documents").delete().eq("id", document_id).eq("user_id", user.id).execute()
        db.table("record_manager").delete().eq("document_id", document_id).eq("user_id", user.id).execute()
    except Exception as e:
        log.error(f"Failed to delete document: {e}")
        raise HTTPException(500, "Failed to delete document")
    if not res.data:
        raise HTTPException(404, "Document not found")
    return {"message": "Document deleted"}
