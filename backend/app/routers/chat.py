"""Chat endpoints: threads and messages (in-memory for now)."""
from fastapi import APIRouter
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from typing import Optional
import uuid
import json
from app.services.llm import stream_chat

router = APIRouter(prefix="/api", tags=["chat"])

# In-memory storage (temporary - will use Supabase later)
threads_db = {}
messages_db = {}

class ThreadCreate(BaseModel):
    title: Optional[str] = None

class MessageCreate(BaseModel):
    content: str

@router.get("/threads")
async def list_threads():
    """List all threads."""
    return list(threads_db.values())

@router.post("/threads")
async def create_thread(req: ThreadCreate):
    """Create a new thread."""
    thread_id = str(uuid.uuid4())
    threads_db[thread_id] = {
        "id": thread_id,
        "title": req.title or "New Thread",
        "created_at": str(uuid.uuid4()),
    }
    return threads_db[thread_id]

@router.get("/threads/{thread_id}/messages")
async def get_messages(thread_id: str):
    """Get all messages in a thread."""
    return messages_db.get(thread_id, [])

@router.post("/threads/{thread_id}/messages")
async def send_message(thread_id: str, req: MessageCreate):
    """Send a message and stream LLM response."""
    if thread_id not in threads_db:
        return {"error": "Thread not found"}

    if thread_id not in messages_db:
        messages_db[thread_id] = []

    # Store user message
    user_msg_id = str(uuid.uuid4())
    messages_db[thread_id].append({
        "id": user_msg_id,
        "role": "user",
        "content": req.content,
        "created_at": str(uuid.uuid4()),
    })

    async def stream_response():
        # Build conversation history
        messages = [
            {"role": m["role"], "content": m["content"]}
            for m in messages_db[thread_id]
        ]

        assistant_response = ""
        assistant_id = str(uuid.uuid4())

        # Stream from LLM
        async for token in stream_chat(messages):
            assistant_response += token
            yield f"data: {json.dumps({'token': token, 'type': 'token'})}\n\n"

        # Store assistant message
        messages_db[thread_id].append({
            "id": assistant_id,
            "role": "assistant",
            "content": assistant_response,
            "created_at": str(uuid.uuid4()),
        })

        yield f"data: {json.dumps({'type': 'done', 'message_id': assistant_id})}\n\n"

    return StreamingResponse(stream_response(), media_type="text/event-stream")
