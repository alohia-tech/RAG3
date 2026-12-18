from dataclasses import dataclass

import httpx
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jose import JWTError, jwt

from app.config import Settings, get_settings

bearer = HTTPBearer(auto_error=False)
ASYMMETRIC_ALGS = {"ES256", "RS256"}
_jwks_cache: dict[str, dict] = {}  # kid -> JWK


@dataclass
class CurrentUser:
    id: str
    token: str


def _refresh_jwks(settings: Settings) -> None:
    res = httpx.get(
        f"{settings.supabase_url}/auth/v1/.well-known/jwks.json",
        headers={"apikey": settings.supabase_anon_key},
        timeout=10,
    )
    res.raise_for_status()
    _jwks_cache.clear()
    _jwks_cache.update({k["kid"]: k for k in res.json().get("keys", []) if "kid" in k})


def _verification_key(header: dict, settings: Settings):
    """Pick the key for this token; reject anything we aren't configured to trust."""
    alg = header.get("alg")
    if alg == "HS256" and settings.supabase_jwt_secret:
        return settings.supabase_jwt_secret, "HS256"
    if alg in ASYMMETRIC_ALGS and header.get("kid"):
        kid = header["kid"]
        if kid not in _jwks_cache:
            _refresh_jwks(settings)  # also picks up rotated keys
        if kid in _jwks_cache:
            return _jwks_cache[kid], alg
    raise JWTError("unsupported or unknown signing key")


def get_current_user(
    creds: HTTPAuthorizationCredentials | None = Depends(bearer),
    settings: Settings = Depends(get_settings),
) -> CurrentUser:
    unauthorized = HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid or missing token")
    if creds is None:
        raise unauthorized
    try:
        key, alg = _verification_key(jwt.get_unverified_header(creds.credentials), settings)
        claims = jwt.decode(creds.credentials, key, algorithms=[alg], audience="authenticated")
    except (JWTError, httpx.HTTPError):
        raise unauthorized
    sub = claims.get("sub")
    if not sub:
        raise unauthorized
    return CurrentUser(id=sub, token=creds.credentials)
