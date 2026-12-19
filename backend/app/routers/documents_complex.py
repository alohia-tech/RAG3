import re
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Response, UploadFile
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.deps import get_db
from app.schemas import DocumentOut, MetadataVocabulary, UploadResult
from app.services import ingestion, records, storage
from app.services import metadata as metadata_svc
from app.services.extract import extract_text

router = APIRouter(prefix="/api/documents", tags=["documents"])

ALLOWED = {
    ".txt": "text/plain",
    ".md": "text/markdown",
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".html": "text/html",
    ".htm": "text/html",
}
MAX_BYTES = 5 * 1024 * 1024
# Basic columns (Module 2); metadata columns added in Module 4 (migration 0005)
COLS = "id,filename,status,error,chunk_count,size_bytes,created_at,updated_at"
COLS_WITH_METADATA = (COLS + ","
        "document_type,topics,doc_date,language,metadata,metadata_status")
# RECORD_COLS includes Module 3 columns (content_hash, revision); for now just use basic columns
RECORD_COLS = COLS + ",storage_path"


def _ensure_hash(db: Client, settings: Settings, token: str, rec: dict) -> str | None:
    """Records ingested before Module 3 have no content_hash, which would blind duplicate
    detection. Compute it from the stored file the first time it's needed, and persist it."""
    if rec.get("content_hash"):
        return rec["content_hash"]
    try:
        digest = records.sha256_hex(storage.download(settings, token, rec["storage_path"]))
    except Exception:
        return None  # file unreadable: we simply can't compare against this record
    db.table("documents").update({"content_hash": digest}).eq("id", rec["id"]).execute()
    rec["content_hash"] = digest
    return digest


def _find_by_hash(db: Client, settings: Settings, token: str, content_hash: str) -> dict | None:
    rows = db.table("documents").select(RECORD_COLS).eq("content_hash", content_hash).limit(1).execute().data
    if rows:
        return rows[0]
    for legacy in db.table("documents").select(RECORD_COLS).is_("content_hash", "null").execute().data:
        if _ensure_hash(db, settings, token, legacy) == content_hash:
            return legacy
    return None


def _find(db: Client, **eq) -> dict | None:
    q = db.table("documents").select(RECORD_COLS)
    for k, v in eq.items():
        q = q.eq(k, v)
    rows = q.limit(1).execute().data
    return rows[0] if rows else None


@router.post("", response_model=UploadResult, status_code=202)
async def upload_document(
    file: UploadFile,
    background: BackgroundTasks,
    response: Response,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    name = Path(file.filename or "").name
    ext = Path(name).suffix.lower()
    if ext not in ALLOWED:
        raise HTTPException(415, f"Unsupported file type. Allowed: {', '.join(ALLOWED)}")
    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise HTTPException(413, "File too large (max 5 MB)")
    if not data:
        raise HTTPException(422, "File is empty")

    content_hash = records.sha256_hex(data)
    by_name = _find(db, filename=name)
    by_hash = None
    if by_name:
        _ensure_hash(db, settings, user.token, by_name)
    else:
        by_hash = _find_by_hash(db, settings, user.token, content_hash)
    decision = records.decide(by_name, by_hash, content_hash)

    def result(action: str, doc: dict, status: int) -> UploadResult:
        response.status_code = status
        msg = records.MESSAGES[action].format(name=(decision.record or {}).get("filename", name))
        return UploadResult(document=doc, action=action, message=msg)

    if decision.action in (records.UNCHANGED, records.DUPLICATE):
        return result(decision.action, decision.record, 200)

    safe = re.sub(r"[^\w.\- ]", "_", name)
    new_path = f"{user.id}/{uuid4()}-{safe}"

    if decision.action == records.RETRY:
        doc = (
            db.table("documents")
            .update({"status": "pending", "error": None})
            .eq("id", decision.record["id"])
            .execute()
            .data[0]
        )
        background.add_task(ingestion.process_document, db, settings, doc["id"], user.id, data, name)
        return result(records.RETRY, doc, 202)

    try:
        storage.upload(settings, user.token, new_path, data, ALLOWED[ext])
    except Exception:
        raise HTTPException(502, "Could not store the file")

    fields = {
        "storage_path": new_path,
        "mime_type": ALLOWED[ext],
        "size_bytes": len(data),
        "content_hash": content_hash,
        "status": "pending",
        "error": None,
    }
    try:
        if decision.action == records.UPDATE:
            old_path = decision.record["storage_path"]
            doc = db.table("documents").update(fields).eq("id", decision.record["id"]).execute().data[0]

            def drop_old():
                storage.delete(settings, user.token, old_path)

            background.add_task(
                ingestion.process_document, db, settings, doc["id"], user.id, data, name, drop_old
            )
            return result(records.UPDATE, doc, 202)

        doc = db.table("documents").insert({"user_id": user.id, "filename": name, **fields}).execute().data[0]
        background.add_task(ingestion.process_document, db, settings, doc["id"], user.id, data, name)
        return result(records.CREATE, doc, 202)
    except Exception:
        storage.delete(settings, user.token, new_path)
        # Lost a race with a concurrent upload of the same file? Then it's simply unchanged.
        existing = _find(db, filename=name)
        if existing and existing.get("content_hash") == content_hash:
            decision.record = existing
            return result(records.UNCHANGED, existing, 200)
        raise HTTPException(500, "Could not create the document record")


@router.get("", response_model=list[DocumentOut])
def list_documents(db: Client = Depends(get_db)):
    # Fetch all columns; optional metadata columns default to null if not present
    try:
        return db.table("documents").select("*").order("created_at", desc=True).execute().data
    except Exception as e:
        import logging
        logging.error(f"Error listing documents: {e}")
        raise HTTPException(500, str(e))


@router.delete("/{document_id}", status_code=204)
def delete_document(
    document_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    rows = db.table("documents").select("id,storage_path").eq("id", str(document_id)).execute().data
    if not rows:
        raise HTTPException(404, "Document not found")
    storage.delete(settings, user.token, rows[0]["storage_path"])
    db.table("documents").delete().eq("id", str(document_id)).execute()  # chunks cascade
    return Response(status_code=204)


@router.post("/{document_id}/metadata", response_model=DocumentOut)
def reextract_metadata(
    document_id: UUID,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
):
    """Re-run metadata extraction for one document (backfill or retry)."""
    rows = db.table("documents").select(COLS + ",storage_path").eq("id", str(document_id)).execute().data
    if not rows:
        raise HTTPException(404, "Document not found")
    doc = rows[0]
    try:
        data = storage.download(settings, user.token, doc["storage_path"])
        text = extract_text(doc["filename"], data)
        meta = metadata_svc.extract_metadata(settings, doc["filename"], text)
        fields = meta.to_db_fields()
    except Exception as exc:
        fields = {
            "metadata_status": "failed",
            "metadata": {"error": str(exc)[:200]},
        }
    updated = db.table("documents").update(fields).eq("id", str(document_id)).execute().data[0]
    return updated


@router.get("/vocabulary", response_model=MetadataVocabulary)
def get_vocabulary(db: Client = Depends(get_db)):
    """Return distinct document types and top topics for the current user (via RLS)."""
    from app.services.metadata_schema import DOCUMENT_TYPES
    rows = db.table("documents").select("document_type,topics").execute().data
    types_found = {r["document_type"] for r in rows if r.get("document_type")}
    all_topics: list[str] = []
    for r in rows:
        all_topics.extend(r.get("topics") or [])
    from collections import Counter
    top_topics = [t for t, _ in Counter(all_topics).most_common(20)]
    return MetadataVocabulary(
        document_types=sorted(DOCUMENT_TYPES),
        topics=top_topics,
    )
