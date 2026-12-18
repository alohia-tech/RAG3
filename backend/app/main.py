"""
FastAPI application for RAG system.
Module 1: App Shell + Observability
"""
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from app.config import settings
from app.routers import auth, chat

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("Starting up RAG application...")
    yield
    print("Shutting down...")

app = FastAPI(
    title="RAG Masterclass API",
    description="Retrieval-Augmented Generation system",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # Allow all origins for development
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.get("/health")
async def health():
    return {"status": "ok"}

app.include_router(auth.router)
app.include_router(chat.router)
