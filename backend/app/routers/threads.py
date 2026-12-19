from datetime import datetime, timezone
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.deps import get_db, get_db_no_auth
from app.schemas import MessageOut, ThreadCreate, ThreadOut, ThreadUpdate

router = APIRouter(prefix="/api/threads", tags=["threads"])

THREAD_COLS = "id,title,created_at,updated_at"


@router.get("", response_model=list[ThreadOut])
def list_threads(db: Client = Depends(get_db_no_auth)):
    return db.table("threads").select(THREAD_COLS).order("updated_at", desc=True).execute().data


@router.post("", response_model=ThreadOut, status_code=201)
def create_thread(
    body: ThreadCreate,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
):
    res = db.table("threads").insert({"title": body.title, "user_id": user.id}).execute()
    return res.data[0]


@router.patch("/{thread_id}", response_model=ThreadOut)
def rename_thread(thread_id: UUID, body: ThreadUpdate, db: Client = Depends(get_db_no_auth)):
    res = (
        db.table("threads")
        .update({"title": body.title, "updated_at": datetime.now(timezone.utc).isoformat()})
        .eq("id", str(thread_id))
        .execute()
    )
    if not res.data:
        raise HTTPException(404, "Thread not found")
    return res.data[0]


@router.delete("/{thread_id}", status_code=204)
def delete_thread(thread_id: UUID, db: Client = Depends(get_db_no_auth)):
    res = db.table("threads").delete().eq("id", str(thread_id)).execute()
    if not res.data:
        raise HTTPException(404, "Thread not found")
    return Response(status_code=204)


@router.get("/{thread_id}/messages", response_model=list[MessageOut])
def list_messages(thread_id: UUID, db: Client = Depends(get_db_no_auth)):
    owned = db.table("threads").select("id").eq("id", str(thread_id)).execute().data
    if not owned:
        raise HTTPException(404, "Thread not found")
    return (
        db.table("messages")
        .select("id,thread_id,role,content,created_at")
        .eq("thread_id", str(thread_id))
        .order("created_at")
        .execute()
        .data
    )
