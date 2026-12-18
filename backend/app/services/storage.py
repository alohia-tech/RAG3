"""Supabase Storage via REST, acting as the user so storage RLS applies."""
import httpx

from app.config import Settings

BUCKET = "documents"


def _headers(settings: Settings, token: str) -> dict:
    return {"apikey": settings.supabase_anon_key, "Authorization": f"Bearer {token}"}


def _url(settings: Settings, path: str) -> str:
    return f"{settings.supabase_url}/storage/v1/object/{BUCKET}/{path}"


def upload(settings: Settings, token: str, path: str, data: bytes, content_type: str) -> None:
    r = httpx.post(
        _url(settings, path),
        headers={**_headers(settings, token), "Content-Type": content_type},
        content=data,
        timeout=60,
    )
    r.raise_for_status()


def download(settings: Settings, token: str, path: str) -> bytes:
    r = httpx.get(_url(settings, path), headers=_headers(settings, token), timeout=60)
    r.raise_for_status()
    return r.content


def delete(settings: Settings, token: str, path: str) -> None:
    r = httpx.delete(_url(settings, path), headers=_headers(settings, token), timeout=30)
    if r.status_code not in (200, 204, 404):
        r.raise_for_status()
