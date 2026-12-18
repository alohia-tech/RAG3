"""Record manager: decide what an upload means given what we already have."""
import hashlib
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

# A 'processing' record older than this is assumed dead (server restarted mid-ingest)
STALE_AFTER = timedelta(minutes=10)

CREATE, UNCHANGED, RETRY, UPDATE, DUPLICATE = "create", "unchanged", "retry", "update", "duplicate"


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass
class Decision:
    action: str
    record: dict | None = None  # the existing document this decision refers to


def _is_stale(record: dict, now: datetime) -> bool:
    if record.get("status") not in ("pending", "processing"):
        return False
    updated = record.get("updated_at")
    if not updated:
        return False
    ts = datetime.fromisoformat(str(updated).replace("Z", "+00:00"))
    return now - ts > STALE_AFTER


def decide(
    by_name: dict | None,
    by_hash: dict | None,
    content_hash: str,
    now: datetime | None = None,
) -> Decision:
    """by_name: this user's document with the same filename; by_hash: any of their documents with
    the same content hash (other than by_name)."""
    now = now or datetime.now(timezone.utc)
    if by_name:
        if by_name.get("content_hash") != content_hash:
            return Decision(UPDATE, by_name)
        if by_name.get("status") == "failed" or _is_stale(by_name, now):
            return Decision(RETRY, by_name)
        return Decision(UNCHANGED, by_name)
    if by_hash:
        return Decision(DUPLICATE, by_hash)
    return Decision(CREATE)


MESSAGES = {
    CREATE: "Uploaded. Processing…",
    UNCHANGED: "Unchanged: this file is already ingested, so nothing was reprocessed.",
    RETRY: "Retrying: the previous attempt did not finish. Reprocessing…",
    UPDATE: "Updated: the file changed, so it is being re-processed. The old version stays searchable until the new one is ready.",
    DUPLICATE: "Duplicate: identical content already exists as '{name}', so this file was skipped.",
}
