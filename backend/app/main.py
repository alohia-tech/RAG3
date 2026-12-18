"""
FastAPI application for RAG system.
Modules will be built incrementally per CLAUDE.md development flow.
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager

# Placeholder for startup/shutdown lifecycle
@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    print("Starting up RAG application...")
    yield
    # Shutdown
    print("Shutting down...")

app = FastAPI(
    title="RAG Masterclass API",
    description="Retrieval-Augmented Generation system built incrementally",
    version="0.1.0",
    lifespan=lifespan
)

# CORS
from app.config import settings
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# Health check
@app.get("/health")
async def health():
    return {"status": "ok"}

# Routers will be imported and included as modules are built
# - auth.py (Module 1)
# - chat.py (Module 1)
# - documents.py (Module 2+)
