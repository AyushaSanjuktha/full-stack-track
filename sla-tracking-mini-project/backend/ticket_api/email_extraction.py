import os

from google import genai
from google.genai import errors, types
from pydantic import BaseModel, Field, ValidationError

from ticket_api import llm


# Activity 1's default (gemini-2.5-flash) is no longer available to new API
# keys, so Activity 3 uses a current model while honoring GEMINI_MODEL.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
DEFAULT_SYSTEM_INSTRUCTION = (
    "Extract the sender's full name, company, and intent from the email. "
    "Use only information that appears in the email."
)
DEFAULT_MAX_ATTEMPTS = 2


class EmailExtraction(BaseModel):
    name: str = Field(min_length=1)
    company: str = Field(min_length=1)
    intent: str = Field(min_length=1)


class StructuredOutputError(llm.LLMError):
    """Raised when Gemini output cannot be validated after retrying."""


def _create_client(api_key: str, timeout_ms: int) -> genai.Client:
    return llm._create_client(api_key, timeout_ms)


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def _build_config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=DEFAULT_SYSTEM_INSTRUCTION,
        response_mime_type="application/json",
        response_schema=EmailExtraction,
        temperature=0.2,
        max_output_tokens=512,
    )


def _parse_response(
    response: types.GenerateContentResponse,
) -> EmailExtraction:
    """Validate the SDK-parsed result, falling back to the raw JSON text."""
    parsed = response.parsed

    if isinstance(parsed, EmailExtraction):
        return EmailExtraction.model_validate(parsed)

    if isinstance(parsed, dict):
        return EmailExtraction.model_validate(parsed)

    text = llm._response_text(response)

    if not text.strip():
        raise ValueError("Gemini returned an empty response.")

    return EmailExtraction.model_validate_json(text)


def extract_email_details(
    email_text: str,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> EmailExtraction:
    """Extract validated name, company, and intent from one email."""
    if not email_text or not email_text.strip():
        raise ValueError("email_text must not be empty")

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config()
    last_error: ValidationError | ValueError | None = None

    try:
        with _create_client(api_key, timeout_ms) as client:
            for _ in range(max_attempts):
                response = client.models.generate_content(
                    model=model,
                    contents=email_text,
                    config=config,
                )

                try:
                    return _parse_response(response)
                except (ValidationError, ValueError) as exc:
                    last_error = exc
    except errors.APIError as exc:
        if exc.code == 429:
            raise llm.LLMRateLimitError(
                "Gemini rate limit reached. Please wait and try again later."
            ) from exc

        detail = exc.message or "request failed"
        raise llm.LLMAPIError(
            f"Gemini API request failed ({exc.code}): {detail}"
        ) from exc
    except llm._TIMEOUT_EXCEPTIONS as exc:
        raise llm.LLMTimeoutError(
            f"Gemini request timed out after {timeout_ms} ms."
        ) from exc
    except llm._HTTP_EXCEPTIONS as exc:
        raise llm.LLMAPIError(
            "Could not reach the Gemini API. Check your network connection."
        ) from exc

    raise StructuredOutputError(
        "Gemini returned invalid structured output after "
        f"{max_attempts} attempts. Expected name, company, and intent."
    ) from last_error
