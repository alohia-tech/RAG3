"""Record Manager: Content hashing and deduplication."""
import hashlib
from typing import Literal

from supabase import Client


def hash_file(contents: bytes) -> str:
    """Calculate SHA-256 hash of file content."""
    return hashlib.sha256(contents).hexdigest()


async def check_record(
    db: Client,
    user_id: str,
    filename: str,
    content_hash: str,
) -> tuple[Literal["create", "unchanged", "update", "duplicate"], str | None]:
    """
    Check if file has been uploaded before.

    Returns:
        (action, document_id)
        - create: new file, never seen
        - unchanged: same file, same hash → skip ingestion
        - update: same filename, different hash → new revision
        - duplicate: file deleted, uploading old version again
    """
    # Check if record exists for this user+filename
    result = db.table("record_manager").select("document_id, content_hash").eq(
        "user_id", user_id
    ).eq("filename", filename).execute()

    if not result.data:
        # First time uploading this file
        return "create", None

    record = result.data[0]
    existing_hash = record["content_hash"]
    document_id = record["document_id"]

    # Stale record: the document it points to was deleted (or never finished
    # inserting). Treat as a brand-new upload; record_upload will overwrite it.
    doc = db.table("documents").select("id").eq("id", document_id).execute()
    if not doc.data:
        return "create", None

    if existing_hash == content_hash:
        # Same file, same content
        return "unchanged", document_id
    else:
        # Same filename, different content → update
        return "update", document_id


async def record_upload(
    db: Client,
    user_id: str,
    filename: str,
    content_hash: str,
    document_id: str,
) -> None:
    """Record a new upload in the record manager."""
    # Replace any existing record for this user+filename (one row per file)
    db.table("record_manager").delete().eq("user_id", user_id).eq("filename", filename).execute()
    db.table("record_manager").insert({
        "user_id": user_id,
        "filename": filename,
        "content_hash": content_hash,
        "document_id": document_id,
        "revision": 1,
    }).execute()


async def increment_revision(
    db: Client,
    document_id: str,
) -> int:
    """Increment revision number for a document."""
    # Get current revision
    result = db.table("documents").select("revision").eq("id", document_id).execute()

    if not result.data:
        raise ValueError(f"Document {document_id} not found")

    current_revision = result.data[0].get("revision", 1) or 1
    new_revision = current_revision + 1

    # Update revision
    db.table("documents").update({"revision": new_revision}).eq("id", document_id).execute()

    return new_revision
