"""User-facing messages for model API errors (no quota is spent producing them)."""
from __future__ import annotations

import json
import re

from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError


def _body_text(exc: RateLimitError) -> str:
    body = getattr(exc, "body", None)
    if body is None:
        try:
            return exc.response.text
        except Exception:
            return str(exc)
    return body if isinstance(body, str) else json.dumps(body)


def _retry_seconds(text: str) -> int | None:
    m = re.search(r'"retryDelay":\s*"(\d+(?:\.\d+)?)s"', text)
    if m:
        return int(float(m.group(1)))
    m = re.search(r"retry in (?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?", text, re.IGNORECASE)
    if m and any(m.groups()):
        h, mi, s = (float(g) if g else 0.0 for g in m.groups())
        return int(h * 3600 + mi * 60 + s)
    return None


def _duration(seconds: int) -> str:
    if seconds >= 3600:
        h, m = divmod(seconds // 60, 60)
        return f"about {h} h {m} min" if m else f"about {h} h"
    if seconds >= 90:
        return f"about {round(seconds / 60)} min"
    return f"about {max(seconds, 1)} seconds"


def rate_limit_message(exc: RateLimitError, model: str = "") -> str:
    """Plain-language explanation of a 429: daily quota used up, or too many requests per minute."""
    text = _body_text(exc)
    wait = _retry_seconds(text)
    when = f" It resets in {_duration(wait)}." if wait else ""
    name = f" ({model})" if model else ""
    if re.search(r"per ?day|PerDay|daily", text, re.IGNORECASE):
        return (f"The AI model's daily free limit is used up{name}.{when} To keep chatting now, set LLM_MODEL "
                "in backend/.env to another model and restart the backend, or enable billing for the API key.")
    if wait:
        return f"Too many requests to the AI model right now{name}. Please wait {_duration(wait)} and try again."
    return f"The AI model is rate-limiting requests right now{name}. Please wait a minute and try again."


def friendly_error(exc: Exception, model: str = "") -> str:
    """Message for the chat UI: a clear sentence for known API errors, else the exception text."""
    if isinstance(exc, RateLimitError):
        return rate_limit_message(exc, model)
    if isinstance(exc, (APITimeoutError, APIConnectionError)) or (
            isinstance(exc, APIStatusError) and exc.status_code in (500, 502, 503, 504)):
        name = f" ({model})" if model else ""
        return (f"The AI model{name} is overloaded or unavailable on the provider's side right now. "
                "This is usually temporary: please try again in a minute or two.")
    return f"{type(exc).__name__}: {exc}"
