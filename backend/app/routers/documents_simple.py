"""Document upload, listing, deletion for Module 2 (minimal version)."""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.deps import get_db
from app.schemas import DocumentOut
from app.services import ingestion
# from app.services import storage  # TODO: implement storage for file uploads

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx", ".html", ".htm"}
MAX_FILE_SIZE = 5 * 1024 * 1024


@router.post("")
async def upload_document(
    file: UploadFile = File(...),
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
    background_tasks: BackgroundTasks = None,
) -> dict:
    """Upload a document for ingestion."""
    if not file.filename:
        raise HTTPException(400, "No filename provided")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"File type not supported")

    # Read file
    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(413, "File too large. Max 5 MB")

    # Create document record
    document_id = str(uuid4())
    try:
        doc = db.table("documents").insert({
            "id": document_id,
            "user_id": user.id,
            "filename": file.filename,
            "status": "queued",
            "size_bytes": len(contents),
        }).execute().data[0]
    except Exception as e:
        log.error(f"Failed to create document record: {e}")
        raise HTTPException(500, "Failed to create document")

    # Schedule background ingestion
    if background_tasks:
        background_tasks.add_task(
            ingestion.process_document,
            db, settings, document_id, user.id, contents, file.filename
        )

    return {"document": DocumentOut(**doc), "action": "create", "message": "Document uploaded"}


@router.get("")
async def list_documents(
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
) -> list:
    """List user's documents."""
    try:
        # For now, return empty list if no documents exist
        docs = []
        try:
            docs = db.table("documents").select("*").eq("user_id", user.id).order("created_at", desc=True).execute().data
        except Exception as query_err:
            log.warning(f"Query error (may be first time): {query_err}")
        return docs
    except Exception as e:
        log.error(f"Unexpected error in list_documents: {e}", exc_info=True)
        raise HTTPException(500, f"Error: {str(e)}")


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
) -> dict:
    """Delete a document."""
    try:
        db.table("documents").delete().eq("id", document_id).eq("user_id", user.id).execute()
        return {"message": "Document deleted"}
    except Exception as e:
        log.error(f"Failed to delete document: {e}")
        raise HTTPException(500, "Failed to delete document")
