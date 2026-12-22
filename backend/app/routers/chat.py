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
from app.services.chat_context import build_turn_tools
from app.services.llm_errors import friendly_error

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

    # Module 7: "search this document" must name one of the user's own documents
    if body.only_filename:
        own = (db.table("documents").select("id").eq("user_id", user.id)
               .eq("filename", body.only_filename).limit(1).execute().data)
        if not own:
            raise HTTPException(400, "Unknown document")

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
            # Vocabulary + tool callbacks (shared with the eval runner, plan 12)
            tools = build_turn_tools(db, settings, user.id)

            # Plan 10: names to redact come from the user's documents' extracted entities
            redact_names = None
            if body.redact:
                from app.services.redaction import build_name_set
                meta_rows = (db.table("documents").select("metadata")
                             .eq("user_id", user.id).execute().data or [])
                redact_names = build_name_set(
                    e for r in meta_rows for e in ((r.get("metadata") or {}).get("entities") or [])
                )

            async for ev in svc.stream_chat(
                client,
                settings,
                history,
                body.message,
                thread_id=thread_id,
                user_id=user.id,
                db=db,
                search=tools.search,
                vocabulary=tools.vocabulary,
                filenames=tools.filenames,
                sql_query=tools.sql_query,
                web_search=tools.web_search,
                redact_names=redact_names,
                only_filename=body.only_filename,
                # the Web button, or a typed "yes" to the web offer in the previous answer
                allow_web=body.allow_web or svc.web_consent(history, body.message),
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
            yield sse("error", {"message": friendly_error(exc, settings.llm_model)})

    return StreamingResponse(
        events(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
