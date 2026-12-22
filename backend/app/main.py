from fastapi import Depends, FastAPI, Request
from fastapi.responses import JSONResponse
from postgrest.exceptions import APIError
from fastapi.middleware.cors import CORSMiddleware

from app.auth import CurrentUser, get_current_user
from app.config import get_settings
from app.routers import auth, chat, documents, evals, threads

app = FastAPI(title="Agentic RAG")


def _origins() -> list[str]:
    try:
        return [o.strip() for o in get_settings().frontend_origin.split(",") if o.strip()]
    except Exception:
        # Allow all localhost ports for development
        return ["http://localhost:5173", "http://localhost:5174", "http://localhost:5175",
                "http://localhost:5176", "http://localhost:5177", "http://localhost:5178",
                "http://localhost:5179", "http://localhost:5180"]


app.add_middleware(
    CORSMiddleware,
    allow_origins=_origins(),
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["*"],
)


@app.exception_handler(APIError)
async def postgrest_error(request: Request, exc: APIError) -> JSONResponse:
    """Database errors as JSON (keeps CORS headers, so the browser sees the message, not 'Failed to fetch')."""
    if exc.code in ("PGRST205", "42P01"):  # table missing: a migration hasn't been run
        table = "eval tables" if "eval_" in str(exc.message) else "a table"
        hint = " Run supabase/migrations/0008_evals.sql in the Supabase SQL editor." if "eval_" in str(exc.message) else ""
        return JSONResponse({"detail": f"Database is missing {table}.{hint}"}, status_code=503)
    return JSONResponse({"detail": f"Database error: {exc.message}"}, status_code=500)


app.include_router(auth.router)
app.include_router(threads.router)
app.include_router(chat.router)
app.include_router(documents.router)
app.include_router(evals.router)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/api/ping")
def ping():
    return {"message": "pong"}


@app.get("/api/me")
def me(user: CurrentUser = Depends(get_current_user)):
    return {"id": user.id}
