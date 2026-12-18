"""Chat endpoints: threads and messages."""
from fastapi import APIRouter, HTTPException, Depends
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
import uuid
import json
from app.services.supabase_client import supabase
from app.services.llm import stream_chat, call_chat

router = APIRouter(prefix="/api", tags=["chat"])


def get_user_id(authorization: str = None) -> str:
    """Extract and verify user ID from Bearer token."""
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")

    token = authorization.split(" ")[1]
    try:
        user = supabase.auth.get_user(token)
        if user is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        return user.id
    except Exception as e:
        raise HTTPException(status_code=401, detail="Invalid token")


class ThreadCreate(BaseModel):
    title: Optional[str] = None


class ThreadUpdate(BaseModel):
    title: str


class MessageCreate(BaseModel):
    content: str


@router.get("/threads")
async def list_threads(authorization: str = None):
    """List all threads for the current user."""
    user_id = get_user_id(authorization)

    try:
        response = supabase.table("threads").select("*").eq("user_id", user_id).order("updated_at", desc=True).execute()
        return response.data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/threads")
async def create_thread(req: ThreadCreate, authorization: str = None):
    """Create a new thread."""
    user_id = get_user_id(authorization)

    try:
        thread_id = str(uuid.uuid4())
        response = supabase.table("threads").insert({
            "id": thread_id,
            "user_id": user_id,
            "title": req.title or "New Thread",
        }).execute()

        return response.data[0]
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/threads/{thread_id}")
async def get_thread(thread_id: str, authorization: str = None):
    """Get a specific thread."""
    user_id = get_user_id(authorization)

    try:
        response = supabase.table("threads").select("*").eq("id", thread_id).eq("user_id", user_id).execute()

        if not response.data:
            raise HTTPException(status_code=404, detail="Thread not found")

        return response.data[0]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.put("/threads/{thread_id}")
async def update_thread(thread_id: str, req: ThreadUpdate, authorization: str = None):
    """Update thread title."""
    user_id = get_user_id(authorization)

    try:
        response = supabase.table("threads").update({
            "title": req.title,
            "updated_at": "now()",
        }).eq("id", thread_id).eq("user_id", user_id).execute()

        if not response.data:
            raise HTTPException(status_code=404, detail="Thread not found")

        return response.data[0]
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/threads/{thread_id}")
async def delete_thread(thread_id: str, authorization: str = None):
    """Delete a thread (cascade deletes messages)."""
    user_id = get_user_id(authorization)

    try:
        response = supabase.table("threads").delete().eq("id", thread_id).eq("user_id", user_id).execute()
        return {"status": "deleted"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/threads/{thread_id}/messages")
async def get_messages(thread_id: str, authorization: str = None):
    """Get all messages in a thread."""
    user_id = get_user_id(authorization)

    try:
        response = supabase.table("messages").select("*").eq("thread_id", thread_id).eq("user_id", user_id).order("created_at", desc=False).execute()
        return response.data
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


async def generate_sse_response(messages: list[dict]):
    """Generate SSE response with streaming tokens."""
    system_prompt = "You are a helpful AI assistant."

    buffer = ""
    async for token in stream_chat(messages, system_prompt):
        buffer += token
        yield f"data: {json.dumps({'token': token})}\n\n"

    return buffer


@router.post("/threads/{thread_id}/messages")
async def send_message(thread_id: str, req: MessageCreate, authorization: str = None):
    """Send a message and stream LLM response."""
    user_id = get_user_id(authorization)

    try:
        message_id = str(uuid.uuid4())

        supabase.table("messages").insert({
            "id": message_id,
            "thread_id": thread_id,
            "user_id": user_id,
            "role": "user",
            "content": req.content,
        }).execute()

        response = supabase.table("messages").select("*").eq("thread_id", thread_id).eq("user_id", user_id).order("created_at", desc=False).execute()
        messages_data = response.data

        messages = [
            {"role": m["role"], "content": m["content"]}
            for m in messages_data
        ]

        async def stream_response():
            assistant_id = str(uuid.uuid4())
            response_content = ""

            system_prompt = "You are a helpful AI assistant."

            async for token in stream_chat(messages, system_prompt):
                response_content += token
                yield f"data: {json.dumps({'token': token, 'type': 'token'})}\n\n"

            supabase.table("messages").insert({
                "id": assistant_id,
                "thread_id": thread_id,
                "user_id": user_id,
                "role": "assistant",
                "content": response_content,
            }).execute()

            yield f"data: {json.dumps({'type': 'done', 'message_id': assistant_id})}\n\n"

        return StreamingResponse(stream_response(), media_type="text/event-stream")

    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
