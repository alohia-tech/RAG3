"""Document upload, listing, deletion for Module 2 (minimal version)."""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File
from supabase import Client

from app.config import get_settings
from app.deps import get_db_no_auth
from app.services.supabase_client import supabase
# Heavy services commented out to avoid import issues
# from app.services import ingestion, storage

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx", ".html", ".htm"}
MAX_FILE_SIZE = 5 * 1024 * 1024


@router.post("")
async def upload_document(
    file: UploadFile = File(...),
    db: Client = Depends(get_db_no_auth),
    background_tasks: BackgroundTasks = None,
) -> dict:
    """Upload a document for ingestion (no auth required for testing)."""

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
    test_user_id = str(uuid4())  # Test user UUID (since RLS is disabled, can be anything)

    try:
        result = db.table("documents").insert({
            "id": document_id,
            "user_id": test_user_id,
            "filename": file.filename,
            "storage_path": f"{test_user_id}/{document_id}/{file.filename}",
            "mime_type": "text/plain",
            "status": "pending",
            "size_bytes": len(contents),
        }).execute()

        if not result.data:
            raise HTTPException(500, "Database insert failed")

        doc = result.data[0]
        return {"document": doc, "action": "create", "message": "Document uploaded successfully"}
    except Exception as e:
        log.error(f"Upload error: {e}")
        raise HTTPException(500, f"Upload failed: {str(e)}")


@router.get("")
async def list_documents(
    db: Client = Depends(get_db_no_auth),
) -> list:
    """List all documents (testing mode - no auth required)."""
    try:
        result = db.table("documents").select("id, filename, status, size_bytes, created_at, chunk_count").execute()
        return result.data
    except Exception as e:
        log.error(f"List error: {e}")
        raise HTTPException(500, f"List failed: {str(e)}")


@router.delete("/{document_id}")
async def delete_document(
    document_id: str,
    db: Client = Depends(get_db_no_auth),
) -> dict:
    """Delete a document (testing mode - no auth required)."""
    try:
        db.table("documents").delete().eq("id", document_id).execute()
        return {"message": "Document deleted"}
    except Exception as e:
        log.error(f"Failed to delete document: {e}")
        raise HTTPException(500, "Failed to delete document")
