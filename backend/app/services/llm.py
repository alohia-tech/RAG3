"""LLM service for chat completions and streaming via OpenAI-compatible endpoint (Gemini)."""
import json
from typing import Optional, AsyncGenerator
from openai import AsyncOpenAI
from app.config import settings

client = AsyncOpenAI(
    api_key=settings.llm_api_key,
    base_url=settings.llm_api_base,
)

async def stream_chat(
    messages: list[dict],
    system_prompt: Optional[str] = None,
) -> AsyncGenerator[str, None]:
    """
    Stream chat completions. Yields token-by-token.

    Args:
        messages: List of {"role": "user"|"assistant", "content": str}
        system_prompt: Optional system message to prepend

    Yields:
        Token strings as they arrive from the LLM
    """
    system = []
    if system_prompt:
        system = [{"role": "system", "content": system_prompt}]

    full_messages = system + messages

    async with client.messages.stream(
        model=settings.llm_model,
        messages=full_messages,
        temperature=0.7,
        max_tokens=2000,
    ) as stream:
        async for text in stream.text_stream:
            yield text


async def call_chat(
    messages: list[dict],
    system_prompt: Optional[str] = None,
    temperature: float = 0.7,
) -> str:
    """
    Non-streaming chat call. Returns full response.

    Args:
        messages: List of {"role": "user"|"assistant", "content": str}
        system_prompt: Optional system message to prepend
        temperature: Sampling temperature

    Returns:
        Full response text
    """
    system = []
    if system_prompt:
        system = [{"role": "system", "content": system_prompt}]

    full_messages = system + messages

    response = await client.messages.create(
        model=settings.llm_model,
        messages=full_messages,
        temperature=temperature,
        max_tokens=2000,
    )

    return response.content[0].text
