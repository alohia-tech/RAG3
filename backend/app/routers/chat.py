import json
from datetime import datetime, timezone
from functools import lru_cache

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from openai import AsyncOpenAI
from supabase import Client

from app.auth import CurrentUser, get_current_user
from app.config import Settings, get_settings
from app.deps import get_db
from app.schemas import ChatRequest
from app.services import llm as svc
from app.services import retrieval
from app.services import sql_tool
from app.services import web_search as web_search_svc

router = APIRouter(prefix="/api", tags=["chat"])


@lru_cache
def _client() -> AsyncOpenAI:
    settings = get_settings()
    svc.configure_tracing(settings)
    return svc.make_client(settings)


def get_openai() -> AsyncOpenAI:
    return _client()


def sse(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("/chat")
async def chat(
    body: ChatRequest,
    user: CurrentUser = Depends(get_current_user),
    db: Client = Depends(get_db),
    settings: Settings = Depends(get_settings),
    client: AsyncOpenAI = Depends(get_openai),
):
    # Resolve the thread (RLS hides other users' threads -> 404)
    new_thread = body.thread_id is None
    if new_thread:
        title = body.message.strip()[:50]
        thread = db.table("threads").insert({"title": title, "user_id": user.id}).execute().data[0]
    else:
        rows = (
            db.table("threads")
            .select("id")
            .eq("id", str(body.thread_id))
            .eq("user_id", user.id)
            .execute()
            .data
        )
        if not rows:
            raise HTTPException(404, "Thread not found")
        thread = rows[0]
    thread_id = thread["id"]

    async def events():
        try:
            # Stateless API: load prior turns from our own DB (before saving the new message)
            history = []
            if not new_thread:
                rows = (
                    db.table("messages")
                    .select("role,content")
                    .eq("thread_id", thread_id)
                    .order("created_at", desc=True)
                    .limit(settings.llm_history_limit)
                    .execute()
                    .data
                )
                history = list(reversed(rows))
            if new_thread:
                yield sse("thread", {"thread_id": thread_id})

            db.table("messages").insert(
                {"thread_id": thread_id, "user_id": user.id, "role": "user", "content": body.message}
            ).execute()

            parts: list[str] = []
            failed = False
            # Fetch vocabulary once per turn for filter hints in the system prompt and tool schema
            try:
                vocab_rows = db.table("documents").select("document_type,topics").eq("user_id", user.id).execute().data or []
                from collections import Counter
                from app.services.metadata_schema import DOCUMENT_TYPES
                all_topics: list[str] = []
                for r in vocab_rows:
                    all_topics.extend(r.get("topics") or [])
                vocabulary = {
                    "document_types": sorted(DOCUMENT_TYPES),
                    "topics": [t for t, _ in Counter(all_topics).most_common(20)],
                }
            except Exception:
                vocabulary = None

            async for ev in svc.stream_chat(
                client,
                settings,
                history,
                body.message,
                thread_id=thread_id,
                user_id=user.id,
                db=db,
                search=lambda q, f=None: retrieval.search(db, settings, q, f),
                vocabulary=vocabulary,
                sql_query=lambda s: sql_tool.run_query(db, s),
                web_search=lambda q: web_search_svc.search_web(q, settings),
            ):
                if ev["event"] == "delta":
                    parts.append(ev["data"]["text"])
                elif ev["event"] == "error":
                    failed = True
                if ev["event"] == "done" and not failed:
                    db.table("messages").insert(
                        {
                            "thread_id": thread_id,
                            "user_id": user.id,
                            "role": "assistant",
                            "content": "".join(parts),
                        }
                    ).execute()
                    db.table("threads").update(
                        {"updated_at": datetime.now(timezone.utc).isoformat()}
                    ).eq("id", thread_id).execute()
                yield sse(ev["event"], ev["data"])
                if failed:
                    return
        except Exception as exc:  # surface failures to the client instead of a dropped stream
            yield sse("error", {"message": f"{type(exc).__name__}: {exc}"})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
