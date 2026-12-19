"""Document upload, listing, deletion for Module 2+3 (ingestion + deduplication)."""
import logging
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, UploadFile, File
from supabase import Client

from app.config import get_settings
from app.deps import get_db_no_auth, get_test_user
from app.services.supabase_client import supabase
from app.services.record_manager import hash_file, check_record, record_upload, increment_revision
from app.services import ingestion

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED_EXTENSIONS = {".txt", ".md", ".pdf", ".docx", ".html", ".htm"}
MAX_FILE_SIZE = 5 * 1024 * 1024


@router.post("")
async def upload_document(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    db: Client = Depends(get_db_no_auth),
) -> dict:
    """Upload a document for ingestion with deduplication (Module 2+3)."""

    if not file.filename:
        raise HTTPException(400, "No filename provided")

    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(400, f"File type not supported")

    # Read file
    contents = await file.read()
    if len(contents) > MAX_FILE_SIZE:
        raise HTTPException(413, "File too large. Max 5 MB")

    # Use consistent test user for development
    from app.deps import TEST_USER_ID
    test_user_id = TEST_USER_ID

    # Calculate content hash (Module 3)
    content_hash = hash_file(contents)

    # Check if file has been uploaded before (Module 3 deduplication)
    try:
        action, existing_document_id = await check_record(
            db, test_user_id, file.filename, content_hash
        )
    except Exception as e:
        log.error(f"Record check error: {e}")
        raise HTTPException(500, f"Record check failed: {str(e)}")

    try:
        # Handle different actions
        if action == "unchanged":
            # Same file uploaded again - return existing document, skip ingestion
            result = db.table("documents").select("*").eq("id", existing_document_id).execute()
            if result.data:
                doc = result.data[0]
                return {
                    "document": doc,
                    "action": "unchanged",
                    "message": "File unchanged - no duplicate chunks created"
                }

        elif action == "update":
            # File modified - increment revision and create new document record
            new_revision = await increment_revision(db, existing_document_id)
            document_id = str(uuid4())

            result = db.table("documents").insert({
                "id": document_id,
                "user_id": test_user_id,
                "filename": file.filename,
                "storage_path": f"{test_user_id}/{document_id}/{file.filename}",
                "mime_type": "text/plain",
                "status": "processing",
                "size_bytes": len(contents),
                "content_hash": content_hash,
                "revision": new_revision,
            }).execute()

            if not result.data:
                raise HTTPException(500, "Database insert failed")

            doc = result.data[0]
            await record_upload(db, test_user_id, file.filename, content_hash, document_id)

            # Start ingestion (synchronous for now)
            settings = get_settings()
            log.info(f"[UPDATE] Starting ingestion for document {document_id} with file {file.filename}")
            try:
                ingestion.process_document(db, settings, document_id, test_user_id, contents, file.filename)
                log.info(f"[UPDATE] Ingestion completed successfully")
            except Exception as e:
                log.error(f"[UPDATE] Ingestion error: {e}", exc_info=True)
                db.table("documents").update({"status": "failed", "error": str(e)}).eq("id", document_id).execute()

            return {
                "document": doc,
                "action": "update",
                "message": f"File updated - revision {new_revision}"
            }

        else:  # action == "create"
            # First time uploading this file
            document_id = str(uuid4())

            result = db.table("documents").insert({
                "id": document_id,
                "user_id": test_user_id,
                "filename": file.filename,
                "storage_path": f"{test_user_id}/{document_id}/{file.filename}",
                "mime_type": "text/plain",
                "status": "processing",
                "size_bytes": len(contents),
                "content_hash": content_hash,
                "revision": 1,
            }).execute()

            if not result.data:
                raise HTTPException(500, "Database insert failed")

            doc = result.data[0]
            await record_upload(db, test_user_id, file.filename, content_hash, document_id)

            # Start ingestion (synchronous for now)
            settings = get_settings()
            log.info(f"[CREATE] Starting ingestion for document {document_id} with file {file.filename}")
            try:
                ingestion.process_document(db, settings, document_id, test_user_id, contents, file.filename)
                log.info(f"[CREATE] Ingestion completed successfully")
            except Exception as e:
                log.error(f"[CREATE] Ingestion error: {e}", exc_info=True)
                db.table("documents").update({"status": "failed", "error": str(e)}).eq("id", document_id).execute()

            return {
                "document": doc,
                "action": "create",
                "message": "Document uploaded successfully"
            }

    except HTTPException:
        raise
    except Exception as e:
        log.error(f"Upload error: {e}")
        raise HTTPException(500, f"Upload failed: {str(e)}")


@router.get("")
async def list_documents(
    limit: int = 50,
    offset: int = 0,
    db: Client = Depends(get_db_no_auth),
) -> list:
    """List documents with pagination (testing mode - no auth required)."""
    try:
        # Order by created_at DESC and paginate
        result = (db.table("documents")
                  .select("id, filename, status, size_bytes, created_at, chunk_count")
                  .order("created_at", desc=True)
                  .range(offset, offset + limit - 1)
                  .execute())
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
