"""Gemini function/tool-calling loop for the support ticket database.

The loop sends the user's question plus the ticket tool declarations to
Gemini, executes any requested tools in Python, appends the function responses
in the format expected by google-genai, and lets Gemini produce a final answer.

The installed google-genai SDK (3.8.0) sends function responses as a
``types.Content`` with ``role="user"`` -- see ``google/genai/chats.py`` and the
SDK's ``tests/afc`` fixtures. Do not use ``role="tool"``.
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass
from typing import Any, NoReturn

from google import genai
from google.genai import errors, types
from sqlalchemy.orm import Session

from ticket_api import llm, pii
from ticket_api.models import User
from ticket_api.tools import TICKET_TOOLS, execute_tool_call

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.5-flash-lite"
MAX_TOOL_ITERATIONS = 5
TOOL_LIMIT_ANSWER = (
    "I could not complete the request within the allowed number of tool "
    "calls. Please try a more specific question."
)
DEFAULT_SYSTEM_INSTRUCTION = (
    "You are a support assistant for an employee ticket management system. "
    "Use the provided tools to look up ticket data. Never invent ticket IDs, "
    "statuses, priorities, or categories. If a tool returns an error, explain "
    "the problem briefly and ask for the missing information. Keep the final "
    "answer short and practical."
)


@dataclass(frozen=True)
class ToolCallRecord:
    """One tool call and its JSON-serializable result."""

    name: str
    arguments: dict[str, Any]
    result: dict[str, Any]


@dataclass(frozen=True)
class ToolCallingResult:
    """Final answer plus a trace of every tool the model requested."""

    answer: str
    tool_calls: tuple[ToolCallRecord, ...]
    iterations: int


def _model_name() -> str:
    return os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_MODEL


def _create_client(api_key: str, timeout_ms: int) -> genai.Client:
    return llm._create_client(api_key, timeout_ms)


def _build_config(
    system_instruction: str | None = None,
) -> types.GenerateContentConfig:
    return types.GenerateContentConfig(
        system_instruction=(
            system_instruction or DEFAULT_SYSTEM_INSTRUCTION
        ),
        tools=TICKET_TOOLS,
        temperature=0.2,
        max_output_tokens=512,
    )


def _raise_provider_error(
    exc: BaseException,
    timeout_ms: int,
) -> NoReturn:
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


def run_tool_calling(
    question: str,
    db: Session,
    current_user: User,
    *,
    system_instruction: str | None = None,
    max_iterations: int = MAX_TOOL_ITERATIONS,
) -> ToolCallingResult:
    """Answer a question, allowing Gemini to call ticket tools.

    ``max_iterations`` is the maximum number of model turns that may request
    tools. At most that many rounds of tool execution occur.
    """
    if not question or not question.strip():
        raise ValueError("question must not be empty")

    if max_iterations < 1:
        raise ValueError("max_iterations must be at least 1")

    api_key = llm._require_api_key()
    model = _model_name()
    timeout_ms = llm._timeout_ms()
    config = _build_config(system_instruction)
    masked_question = pii.mask_pii(question.strip())

    contents: list[types.Content] = [
        types.Content(
            role="user",
            parts=[types.Part.from_text(text=masked_question)],
        )
    ]
    records: list[ToolCallRecord] = []

    with _create_client(api_key, timeout_ms) as client:
        for iteration in range(1, max_iterations + 1):
            try:
                response = client.models.generate_content(
                    model=model,
                    contents=contents,
                    config=config,
                )
            except errors.APIError as exc:
                _raise_provider_error(exc, timeout_ms)
            except llm._TIMEOUT_EXCEPTIONS as exc:
                _raise_provider_error(exc, timeout_ms)
            except llm._HTTP_EXCEPTIONS as exc:
                _raise_provider_error(exc, timeout_ms)

            function_calls = response.function_calls or []

            if not function_calls:
                return ToolCallingResult(
                    answer=llm._response_text(response),
                    tool_calls=tuple(records),
                    iterations=iteration,
                )

            model_content = (
                response.candidates[0].content
                if response.candidates
                else None
            )
            if model_content is not None:
                contents.append(model_content)

            response_parts: list[types.Part] = []
            for call in function_calls:
                name = call.name or ""
                arguments = dict(call.args or {})
                logger.info(
                    "Tool call iteration %s selected: %s",
                    iteration,
                    name or "<unnamed>",
                )
                result = execute_tool_call(
                    name, arguments, db, current_user
                )
                records.append(
                    ToolCallRecord(
                        name=name,
                        arguments=arguments,
                        result=result,
                    )
                )
                response_parts.append(
                    types.Part.from_function_response(
                        name=name,
                        response=result,
                        id=call.id,
                    )
                )

            # google-genai expects function responses as a "user" content.
            contents.append(
                types.Content(role="user", parts=response_parts)
            )

    logger.warning(
        "Tool-call iteration limit reached after %s iteration(s).",
        max_iterations,
    )
    return ToolCallingResult(
        answer=TOOL_LIMIT_ANSWER,
        tool_calls=tuple(records),
        iterations=max_iterations,
    )
