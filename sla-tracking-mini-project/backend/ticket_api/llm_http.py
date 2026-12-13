"""Map Gemini failures to HTTP responses for the API layer."""

from fastapi import HTTPException

from ticket_api import llm


def llm_error_to_http(exc: llm.LLMError) -> HTTPException:
    """Convert a user-facing LLM error into an HTTPException."""
    if isinstance(exc, llm.LLMConfigError):
        return HTTPException(status_code=503, detail=str(exc))

    if isinstance(exc, llm.LLMRateLimitError):
        return HTTPException(status_code=429, detail=str(exc))

    if isinstance(exc, llm.LLMTimeoutError):
        return HTTPException(status_code=504, detail=str(exc))

    return HTTPException(status_code=502, detail=str(exc))
