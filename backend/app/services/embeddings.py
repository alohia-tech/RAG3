"""Embeddings via any OpenAI-compatible endpoint (Gemini here)."""
import logging
import time

from openai import APITimeoutError, OpenAI, RateLimitError

from app.config import Settings

log = logging.getLogger(__name__)

# Gemini free tier caps embedding input at 30k tokens/minute. Keep each request
# well under that (~4 chars/token => 40k chars ~= 10k tokens) and wait out the
# window on 429 instead of failing the whole document.
BATCH_SIZE = 50
BATCH_CHAR_BUDGET = 40_000
RATE_LIMIT_WAIT_S = 35
MAX_RATE_LIMIT_RETRIES = 6


def _client(settings: Settings) -> OpenAI:
    return OpenAI(
        api_key=settings.embedding_api_key,
        base_url=settings.embedding_base_url,
        max_retries=2,  # quick SDK retries for transient 5xx; 429s handled below
        timeout=120,
    )


def _batches(texts: list[str]) -> list[list[str]]:
    batches: list[list[str]] = []
    cur: list[str] = []
    cur_chars = 0
    for t in texts:
        if cur and (len(cur) >= BATCH_SIZE or cur_chars + len(t) > BATCH_CHAR_BUDGET):
            batches.append(cur)
            cur, cur_chars = [], 0
        cur.append(t)
        cur_chars += len(t)
    if cur:
        batches.append(cur)
    return batches


def _embed_batch(client: OpenAI, settings: Settings, batch: list[str]):
    for attempt in range(MAX_RATE_LIMIT_RETRIES + 1):
        try:
            return client.embeddings.create(
                model=settings.embedding_model, input=batch, dimensions=settings.embedding_dim
            )
        except (RateLimitError, APITimeoutError) as exc:
            if attempt == MAX_RATE_LIMIT_RETRIES:
                raise
            log.warning("embedding %s; waiting %ss (attempt %d)",
                        type(exc).__name__, RATE_LIMIT_WAIT_S, attempt + 1)
            time.sleep(RATE_LIMIT_WAIT_S)


def embed_texts(settings: Settings, texts: list[str]) -> list[list[float]]:
    """Embed texts in batches; raises if a vector doesn't match EMBEDDING_DIM."""
    if not settings.embedding_api_key:
        raise RuntimeError("EMBEDDING_API_KEY is not set")
    client = _client(settings)
    vectors: list[list[float]] = []
    for batch in _batches(texts):
        res = _embed_batch(client, settings, batch)
        data = res.data
        if all(getattr(d, "index", None) is not None for d in data):
            data = sorted(data, key=lambda d: d.index)  # some providers return index=None; then keep order
        batch_vecs = [d.embedding for d in data]
        if len(batch_vecs) != len(batch):
            raise RuntimeError("embedding count mismatch")
        for v in batch_vecs:
            if len(v) != settings.embedding_dim:
                raise RuntimeError(
                    f"embedding has {len(v)} dims, expected {settings.embedding_dim}"
                )
        vectors.extend(batch_vecs)
    return vectors
