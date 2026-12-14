"""Gemini structured-output helper for ticket triage suggestions."""

import os
import time
from dataclasses import dataclass
from pathlib import Path
from typing import NoReturn

from google import genai
from google.genai import errors, types
from opentelemetry import trace
from opentelemetry.trace import Status, StatusCode
from pydantic import ValidationError

from ticket_api import llm, pii
from ticket_api.schemas import TicketSuggestion


# Activity 1's default (gemini-2.5-flash) is no longer available to new API
# keys, so suggestions use the same fallback as Activities 3 and 4 while
# honoring GEMINI_MODEL.
DEFAULT_MODEL = "gemini-3.5-flash-lite"
PROMPTS_DIR = Path(__file__).resolve().parent / "prompts"
TRIAGE_PROMPT_VERSION = "triage_v1"
MAX_ATTEMPTS = 2
DEFAULT_MAX_ATTEMPTS = MAX_ATTEMPTS
RETRY_DELAY_SECONDS = 0.5
GEMINI_SPAN_NAME = "llm.gemini.generate_content"

_TRANSIENT_EXCEPTIONS = (*llm._TIMEOUT_EXCEPTIONS, *llm._HTTP_EXCEPTIONS)
_tracer = trace.get_tracer("ticket_api.suggestions")


class SuggestionError(llm.LLMError):
    """Raised when Gemini output cannot be validated after retrying."""


@dataclass(frozen=True)
class TriageResult:
    """Validated triage suggestion plus provider usage and latency."""

    suggestion: TicketSuggestion
    prompt_tokens: int | None
    completion_tokens: int | None
    total_tokens: int | None
    latency_ms: int


def _create_client(api_key: str, timeout_ms: int) -> genai.Client:
    return llm._create_client(api_key, timeout_ms)


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def model_name() -> str:
    """Return the Gemini model name used for suggestions."""
    return _model_name()


def prompt_version() -> str:
    """Return the version identifier of the triage prompt."""
    return TRIAGE_PROMPT_VERSION


def load_triage_prompt(version: str = TRIAGE_PROMPT_VERSION) -> str:
    """Load the triage system prompt from the versioned prompts directory."""
    path = PROMPTS_DIR / f"{version}.txt"

    try:
        prompt = path.read_text(encoding="utf-8").strip()
    except OSError as exc:
        raise RuntimeError(
            f"Could not load triage prompt {version!r} from {path}."
        ) from exc

    if not prompt:
        raise RuntimeError(f"Triage prompt {version!r} is empty: {path}.")

    return prompt


def _build_config() -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=load_triage_prompt(),
        response_mime_type="application/json",
        response_schema=TicketSuggestion,
        temperature=0.1,
        max_output_tokens=512,
    )


def _parse_response(
    response: types.GenerateContentResponse,
) -> TicketSuggestion:
    """Validate the SDK-parsed result, falling back to the raw JSON text."""
    parsed = response.parsed

    if isinstance(parsed, TicketSuggestion):
        return TicketSuggestion.model_validate(parsed)

    if isinstance(parsed, dict):
        return TicketSuggestion.model_validate(parsed)

    text = llm._response_text(response)

    if not text.strip():
        raise ValueError("Gemini returned an empty response.")

    return TicketSuggestion.model_validate_json(text)


def _is_retryable_provider_error(exc: BaseException) -> bool:
    """Return True only for transient Gemini/network failures."""
    if isinstance(exc, errors.APIError):
        code = exc.code
        return code in {408, 429} or (
            isinstance(code, int) and 500 <= code < 600
        )

    return isinstance(exc, _TRANSIENT_EXCEPTIONS)


def _retry_delay() -> None:
    """Pause briefly before retrying a transient failure."""
    time.sleep(RETRY_DELAY_SECONDS)


def _raise_provider_error(exc: BaseException, timeout_ms: int) -> NoReturn:
    """Convert a provider failure into the matching user-facing LLM error."""
    if isinstance(exc, errors.APIError):
        if exc.code == 429:
            raise llm.LLMRateLimitError(
                "Gemini rate limit reached. Please wait and try again later."
            ) from exc

        detail = exc.message or "request failed"
        raise llm.LLMAPIError(
            f"Gemini API request failed ({exc.code}): {detail}"
        ) from exc

    if isinstance(exc, llm._TIMEOUT_EXCEPTIONS):
        raise llm.LLMTimeoutError(
            f"Gemini request timed out after {timeout_ms} ms."
        ) from exc

    if isinstance(exc, llm._HTTP_EXCEPTIONS):
        raise llm.LLMAPIError(
            "Could not reach the Gemini API. Check your network connection."
        ) from exc

    raise exc


def _build_triage_result(
    response: types.GenerateContentResponse,
    suggestion: TicketSuggestion,
    started_at: float,
) -> TriageResult:
    """Build a triage result with latency and token usage metrics."""
    latency_ms = max(
        0,
        int(round((time.perf_counter() - started_at) * 1000)),
    )
    return TriageResult(
        suggestion=suggestion,
        prompt_tokens=llm._token_count(response, "prompt_token_count"),
        completion_tokens=llm._token_count(
            response, "candidates_token_count"
        ),
        total_tokens=llm._token_count(response, "total_token_count"),
        latency_ms=latency_ms,
    )


def _record_usage_attributes(
    span: trace.Span,
    result: TriageResult,
) -> None:
    """Attach the measured usage metrics to the Gemini span."""
    span.set_attribute("llm.latency_ms", result.latency_ms)

    token_attributes = {
        "llm.prompt_tokens": result.prompt_tokens,
        "llm.completion_tokens": result.completion_tokens,
        "llm.total_tokens": result.total_tokens,
    }
    for key, value in token_attributes.items():
        if value is not None:
            span.set_attribute(key, value)


def suggest_ticket_with_metrics(
    title: str,
    description: str,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> TriageResult:
    """Suggest triage fields and capture provider usage plus latency."""
    if not title or not title.strip():
        raise ValueError("title must not be empty")

    if not description or not description.strip():
        raise ValueError("description must not be empty")

    if max_attempts < 1:
        raise ValueError("max_attempts must be at least 1")

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config()
    masked_title = pii.mask_pii(title.strip())
    masked_description = pii.mask_pii(description.strip())
    prompt = f"Title: {masked_title}\n\nDescription: {masked_description}"
    last_error: ValidationError | ValueError | None = None
    started_at = time.perf_counter()

    with _tracer.start_as_current_span(GEMINI_SPAN_NAME) as span:
        span.set_attribute("llm.provider", "google")
        span.set_attribute("llm.model", model)
        span.set_attribute("llm.prompt_version", TRIAGE_PROMPT_VERSION)

        try:
            with _create_client(api_key, timeout_ms) as client:
                for attempt in range(1, max_attempts + 1):
                    span.set_attribute("llm.attempts", attempt)

                    try:
                        response = client.models.generate_content(
                            model=model,
                            contents=prompt,
                            config=config,
                        )
                    except (errors.APIError, *_TRANSIENT_EXCEPTIONS) as exc:
                        if (
                            _is_retryable_provider_error(exc)
                            and attempt < max_attempts
                        ):
                            _retry_delay()
                            continue
                        _raise_provider_error(exc, timeout_ms)

                    try:
                        suggestion = _parse_response(response)
                    except (ValidationError, ValueError) as exc:
                        last_error = exc
                        if attempt < max_attempts:
                            _retry_delay()
                        continue

                    result = _build_triage_result(
                        response,
                        suggestion,
                        started_at,
                    )
                    _record_usage_attributes(span, result)
                    return result

                raise SuggestionError(
                    "Gemini returned invalid structured output after "
                    f"{max_attempts} attempts. Expected a valid category, "
                    "priority, and suggested reply."
                ) from last_error
        except Exception as exc:
            span.record_exception(exc)
            span.set_status(Status(StatusCode.ERROR, str(exc)))
            raise


def suggest_ticket_fields(
    title: str,
    description: str,
    *,
    max_attempts: int = DEFAULT_MAX_ATTEMPTS,
) -> TicketSuggestion:
    """Return only the validated suggestion for backward compatibility."""
    result = suggest_ticket_with_metrics(
        title,
        description,
        max_attempts=max_attempts,
    )
    return result.suggestion
