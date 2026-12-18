"""Embeddings via any OpenAI-compatible endpoint (Gemini here)."""
from openai import OpenAI

from app.config import Settings

BATCH_SIZE = 50


def _client(settings: Settings) -> OpenAI:
    return OpenAI(
        api_key=settings.embedding_api_key,
        base_url=settings.embedding_base_url,
        max_retries=5,  # SDK backs off on 429 / 5xx
    )


def embed_texts(settings: Settings, texts: list[str]) -> list[list[float]]:
    """Embed texts in batches; raises if a vector doesn't match EMBEDDING_DIM."""
    if not settings.embedding_api_key:
        raise RuntimeError("EMBEDDING_API_KEY is not set")
    client = _client(settings)
    vectors: list[list[float]] = []
    for i in range(0, len(texts), BATCH_SIZE):
        batch = texts[i : i + BATCH_SIZE]
        res = client.embeddings.create(
            model=settings.embedding_model, input=batch, dimensions=settings.embedding_dim
        )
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
