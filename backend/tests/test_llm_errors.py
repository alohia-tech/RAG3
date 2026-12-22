"""Friendly messages for model rate limits (429)."""
import httpx
from openai import RateLimitError

from app.services.llm_errors import friendly_error, rate_limit_message

# Shape of Gemini's real daily-quota 429 (OpenAI-compatible endpoint), trimmed
DAILY = [{"error": {"code": 429, "status": "RESOURCE_EXHAUSTED", "message": (
    "You exceeded your current quota. * Quota exceeded for metric: "
    "generativelanguage.googleapis.com/generate_content_free_tier_requests, limit: 500, "
    "description: Generate content requests per day limit exceeded on Free Tier. "
    "Please retry in 21h38m24.27s."),
    "details": [{"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": "77904s"}]}}]
MINUTE = {"error": {"code": 429, "message": "Quota exceeded: requests per minute. Please retry in 34.5s.",
                    "details": [{"retryDelay": "34s"}]}}


def _err(body):
    resp = httpx.Response(429, request=httpx.Request("POST", "https://example.test/chat"))
    return RateLimitError("Error code: 429", response=resp, body=body)


def test_daily_quota_message():
    msg = rate_limit_message(_err(DAILY), "gemini-3.5-flash-lite")
    assert "daily free limit is used up (gemini-3.5-flash-lite)" in msg
    assert "about 21 h 38 min" in msg and "LLM_MODEL" in msg
    assert "Error code" not in msg


def test_per_minute_message():
    msg = rate_limit_message(_err(MINUTE))
    assert msg.startswith("Too many requests") and "about 34 seconds" in msg


def test_overloaded_503_message():
    from openai import InternalServerError
    resp = httpx.Response(503, request=httpx.Request("POST", "https://example.test/chat"))
    exc = InternalServerError("Error code: 503", response=resp,
                              body={"error": {"message": "This model is currently experiencing high demand."}})
    msg = friendly_error(exc, "gemini-3.5-flash")
    assert "overloaded or unavailable" in msg and "gemini-3.5-flash" in msg and "Error code" not in msg


def test_timeout_and_connection_errors_are_friendly():
    from openai import APIConnectionError, APITimeoutError
    req = httpx.Request("POST", "https://example.test/chat")
    for exc in (APITimeoutError(request=req), APIConnectionError(request=req)):
        msg = friendly_error(exc, "gemini-3.1-flash-lite")
        assert "overloaded or unavailable" in msg and "gemini-3.1-flash-lite" in msg


def test_llm_client_has_short_timeout():
    from types import SimpleNamespace
    from app.services.llm import LLM_TIMEOUT_S, make_client
    client = make_client(SimpleNamespace(llm_api_key="k", llm_base_url="https://example.test/v1"))
    assert client.timeout == LLM_TIMEOUT_S == 60.0 and client.max_retries == 2


def test_unknown_429_and_other_errors():
    assert "wait a minute" in rate_limit_message(_err(None))
    assert friendly_error(ValueError("boom")) == "ValueError: boom"
    assert friendly_error(_err(DAILY)).startswith("The AI model's daily free limit")
