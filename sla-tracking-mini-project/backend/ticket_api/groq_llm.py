import os
from typing import Any

from openai import (
    APIConnectionError,
    APIError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    RateLimitError,
)
from pydantic import BaseModel


DEFAULT_BASE_URL = "https://api.groq.com/openai/v1"
DEFAULT_MODEL = "openai/gpt-oss-120b"
DEFAULT_TIMEOUT_SECONDS = 30.0
DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a concise support assistant for an employee ticket management system."
)


class LLMError(Exception):
    """Base class for user-facing Groq failures."""


class LLMConfigError(LLMError):
    """Raised when Groq configuration is missing or invalid."""


class LLMTimeoutError(LLMError):
    """Raised when a Groq request exceeds the configured timeout."""


class LLMRateLimitError(LLMError):
    """Raised when Groq rejects a request with HTTP 429."""


class LLMAPIError(LLMError):
    """Raised for other Groq or network API failures."""


class LLMResult(BaseModel):
    text: str
    prompt_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None


def _require_api_key() -> str:
    api_key = os.getenv("GROQ_API_KEY", "").strip()

    if not api_key:
        raise LLMConfigError(
            "GROQ_API_KEY is not set. Set it in the environment before running."
        )

    return api_key


def _model_name() -> str:
    return os.getenv("GROQ_MODEL", "").strip() or DEFAULT_MODEL


def _base_url() -> str:
    return os.getenv("GROQ_BASE_URL", "").strip() or DEFAULT_BASE_URL


def _timeout_seconds() -> float:
    raw_value = os.getenv("GROQ_TIMEOUT_SECONDS", "").strip()

    if not raw_value:
        return DEFAULT_TIMEOUT_SECONDS

    try:
        timeout_seconds = float(raw_value)
    except ValueError as exc:
        raise LLMConfigError("GROQ_TIMEOUT_SECONDS must be a positive number.") from exc

    if timeout_seconds <= 0:
        raise LLMConfigError("GROQ_TIMEOUT_SECONDS must be a positive number.")

    return timeout_seconds


def _create_client(api_key: str, base_url: str, timeout_seconds: float) -> OpenAI:
    return OpenAI(api_key=api_key, base_url=base_url, timeout=timeout_seconds)


def _response_text(response: Any) -> str:
    text = getattr(response, "output_text", None)
    return text if isinstance(text, str) else ""


def _token_count(usage: Any, field: str) -> int | None:
    value = getattr(usage, field, None)
    return value if isinstance(value, int) else None


def generate_text(
    user_prompt: str,
    system_instruction: str | None = None,
) -> LLMResult:
    """Generate text with Groq via its OpenAI-compatible Responses API."""
    if not user_prompt or not user_prompt.strip():
        raise ValueError("user_prompt must not be empty")

    api_key = _require_api_key()
    model = _model_name()
    base_url = _base_url()
    timeout_seconds = _timeout_seconds()

    try:
        with _create_client(api_key, base_url, timeout_seconds) as client:
            response = client.responses.create(
                model=model,
                instructions=system_instruction or DEFAULT_SYSTEM_INSTRUCTION,
                input=user_prompt,
            )
    except RateLimitError as exc:
        raise LLMRateLimitError(
            "Groq rate limit reached. Please wait and try again later."
        ) from exc
    except APITimeoutError as exc:
        raise LLMTimeoutError(
            f"Groq request timed out after {timeout_seconds:g} seconds."
        ) from exc
    except APIConnectionError as exc:
        raise LLMAPIError(
            "Could not reach the Groq API. Check your network connection."
        ) from exc
    except APIStatusError as exc:
        status_code = getattr(exc, "status_code", "unknown")
        detail = exc.message or "request failed"
        raise LLMAPIError(
            f"Groq API request failed ({status_code}): {detail}"
        ) from exc
    except APIError as exc:
        raise LLMAPIError("Groq API request failed.") from exc

    usage = getattr(response, "usage", None)

    return LLMResult(
        text=_response_text(response),
        prompt_tokens=_token_count(usage, "input_tokens"),
        output_tokens=_token_count(usage, "output_tokens"),
        total_tokens=_token_count(usage, "total_tokens"),
    )
