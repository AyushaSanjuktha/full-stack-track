"""AI suggestion, chat, and agent routes."""

import logging
from typing import Any

from agents import Runner
from agents.items import ToolCallItem, ToolCallOutputItem
from fastapi import APIRouter, Depends, HTTPException, Query
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session, sessionmaker

from ticket_api import chat, embeddings, llm, suggestions
from ticket_api.agent import (
    MAX_TURNS,
    AgentContext,
    build_agent,
    build_assistant_agent,
    build_mcp_server_for_user,
    build_run_config,
    groq_api_key_configured,
)
from ticket_api.auth import get_current_user
from ticket_api.db import get_db, get_sync_session_factory
from ticket_api.llm_http import llm_error_to_http
from ticket_api.models import Comment, TicketAISuggestion, User
from ticket_api.routers.common import get_visible_ticket_or_404
from ticket_api.schemas import (
    AgentDraftRead,
    AgentDraftRequest,
    AgentQuestionRead,
    AgentQuestionRequest,
    AgentReplyApproval,
    ChatRequest,
    CommentRead,
    SimilarTicketRead,
    SimilarTicketsRead,
    TicketSuggestionFallbackRead,
    TicketSuggestionRead,
    TicketSuggestRequest,
)
from ticket_api.sla import to_naive_utc, utc_now

router = APIRouter()

# Keep the existing logger name so server logging and tests remain stable.
logger = logging.getLogger("ticket_api.main")

MANUAL_TRIAGE_MESSAGE = (
    "AI suggestions are unavailable right now. Choose a category and "
    "priority, and write a reply manually if you want one."
)


def _build_agent_draft_input(
    ticket_id: int,
    instructions: str | None,
) -> str:
    """Build the agent input without including raw ticket text."""
    lines = [
        f"Draft a reply to support ticket {ticket_id}.",
        "Use the get_ticket tool to read the ticket before drafting.",
    ]

    if instructions:
        lines.append("Additional guidance from the requester:")
        lines.append(instructions)

    lines.append("Return only the draft response text.")
    return "\n".join(lines)


def _build_agent_question_input(question: str) -> str:
    """Build assistant input. Question is user-provided; ticket data comes from MCP tools."""
    return (
        "Answer the user's support-ticket question using MCP tools when needed.\n"
        "User question:\n"
        f"{question}"
    )


def _log_agent_tool_usage(context_label: str, result: Any) -> None:
    tool_calls = [
        item for item in result.new_items if isinstance(item, ToolCallItem)
    ]
    tool_outputs = [
        item for item in result.new_items if isinstance(item, ToolCallOutputItem)
    ]
    tool_names = [item.tool_name for item in tool_calls]
    logger.info(
        "Agent tool usage: context=%s tool_calls=%d tool_outputs=%d tool_names=%s",
        context_label,
        len(tool_calls),
        len(tool_outputs),
        tool_names,
    )
    for item in tool_calls:
        logger.info(
            "Agent tool call: context=%s tool=%s",
            context_label,
            item.tool_name,
        )


@router.post(
    "/tickets/suggest",
    response_model=TicketSuggestionRead | TicketSuggestionFallbackRead,
)
async def suggest_ticket(
    payload: TicketSuggestRequest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TicketSuggestionRead | TicketSuggestionFallbackRead:
    try:
        result = await run_in_threadpool(
            suggestions.suggest_ticket_with_metrics,
            payload.title,
            payload.description,
        )
    except llm.LLMConfigError as exc:
        raise llm_error_to_http(exc) from exc
    except llm.LLMError:
        return TicketSuggestionFallbackRead(
            message=MANUAL_TRIAGE_MESSAGE,
            model=suggestions.model_name(),
            prompt_version=suggestions.prompt_version(),
        )

    suggestion = result.suggestion
    prompt_version = suggestions.prompt_version()
    row = TicketAISuggestion(
        ticket_id=None,
        user_id=current_user.id,
        suggested_category=suggestion.category.value,
        suggested_priority=suggestion.priority.value,
        suggested_reply=suggestion.suggested_reply,
        final_category=None,
        final_priority=None,
        final_reply=None,
        category_accepted=None,
        priority_accepted=None,
        reply_accepted=None,
        model=suggestions.model_name(),
        prompt_tokens=result.prompt_tokens,
        completion_tokens=result.completion_tokens,
        total_tokens=result.total_tokens,
        latency_ms=result.latency_ms,
        prompt_version=prompt_version,
        created_at=to_naive_utc(utc_now()),
    )

    db.add(row)
    await db.commit()
    await db.refresh(row)

    return TicketSuggestionRead(
        suggestion_id=row.id,
        category=suggestion.category,
        priority=suggestion.priority,
        suggested_reply=suggestion.suggested_reply,
        model=row.model,
        prompt_version=row.prompt_version,
        prompt_tokens=row.prompt_tokens,
        completion_tokens=row.completion_tokens,
        total_tokens=row.total_tokens,
        latency_ms=row.latency_ms,
    )


@router.get(
    "/tickets/{ticket_id}/similar",
    response_model=SimilarTicketsRead,
)
async def get_similar_tickets(
    ticket_id: int,
    limit: int = Query(default=3, ge=1, le=10),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SimilarTicketsRead:
    """Return resolved tickets most similar to a visible source ticket."""
    source = await get_visible_ticket_or_404(db, ticket_id, current_user)

    try:
        result = await embeddings.similar_resolved_tickets(
            db,
            source,
            current_user,
            limit,
        )
    except llm.LLMError as exc:
        raise llm_error_to_http(exc) from exc

    return SimilarTicketsRead(
        ticket_id=result.ticket_id,
        model=result.model,
        dimensions=result.dimensions,
        limit=result.limit,
        items=[
            SimilarTicketRead(
                id=item.id,
                title=item.title,
                description=item.description,
                status=item.status,
                category=item.category,
                priority=item.priority,
                similarity=item.similarity,
            )
            for item in result.items
        ],
    )


@router.post("/chat")
def chat_with_assistant(
    payload: ChatRequest,
    current_user: User = Depends(get_current_user),
) -> StreamingResponse:
    try:
        llm.validate_config()
    except llm.LLMConfigError as exc:
        raise llm_error_to_http(exc) from exc

    return StreamingResponse(
        chat.stream_chat_sse(payload.messages),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@router.post(
    "/tickets/{ticket_id}/agent-draft",
    response_model=AgentDraftRead,
)
async def create_agent_draft(
    ticket_id: int,
    payload: AgentDraftRequest,
    db: AsyncSession = Depends(get_db),
    session_factory: sessionmaker[Session] = Depends(get_sync_session_factory),
    current_user: User = Depends(get_current_user),
) -> AgentDraftRead:
    """Generate a draft reply without writing anything to the database."""
    ticket = await get_visible_ticket_or_404(db, ticket_id, current_user)

    if not groq_api_key_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "Agent drafting is unavailable: GROQ_API_KEY is not "
                "configured."
            ),
        )

    agent = build_agent()
    context = AgentContext(
        db=None,
        current_user=current_user,
        session_factory=session_factory,
    )

    try:
        result = await Runner.run(
            agent,
            _build_agent_draft_input(ticket.id, payload.instructions),
            context=context,
            max_turns=MAX_TURNS,
            run_config=build_run_config(),
        )
    except Exception as exc:
        logger.warning(
            "Agent draft generation failed for ticket %s (%s)",
            ticket.id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="The agent could not generate a draft right now.",
        ) from None

    tool_calls = [
        item for item in result.new_items if isinstance(item, ToolCallItem)
    ]
    tool_outputs = [
        item for item in result.new_items if isinstance(item, ToolCallOutputItem)
    ]
    tool_names = [item.tool_name for item in tool_calls]
    logger.info(
        "Agent draft tool usage: ticket_id=%s tool_calls=%d tool_outputs=%d tool_names=%s",
        ticket.id,
        len(tool_calls),
        len(tool_outputs),
        tool_names,
    )
    for item in tool_calls:
        logger.info("Agent tool call: context=ticket_id=%s tool=%s", ticket.id, item.tool_name)

    draft = result.final_output
    if not isinstance(draft, str) or not draft.strip():
        raise HTTPException(
            status_code=502,
            detail="The agent returned an empty draft.",
        )

    return AgentDraftRead(
        ticket_id=ticket.id,
        draft=draft.strip(),
        agent=agent.name,
    )


@router.post(
    "/agent/question",
    response_model=AgentQuestionRead,
)
async def answer_agent_question(
    payload: AgentQuestionRequest,
    session_factory: sessionmaker[Session] = Depends(get_sync_session_factory),
    current_user: User = Depends(get_current_user),
) -> AgentQuestionRead:
    """Answer a support-ticket question using MCP tools (read + propose-only)."""
    if not groq_api_key_configured():
        raise HTTPException(
            status_code=503,
            detail=(
                "Agent assistant is unavailable: GROQ_API_KEY is not "
                "configured."
            ),
        )

    context = AgentContext(
        db=None,
        current_user=current_user,
        session_factory=session_factory,
    )
    mcp_server = build_mcp_server_for_user(current_user)
    agent = build_assistant_agent(mcp_server)

    try:
        async with mcp_server:
            result = await Runner.run(
                agent,
                _build_agent_question_input(payload.question),
                context=context,
                max_turns=MAX_TURNS,
                run_config=build_run_config(),
            )
    except HTTPException:
        raise
    except Exception as exc:
        logger.warning(
            "Agent question failed for user_id=%s (%s)",
            current_user.id,
            type(exc).__name__,
        )
        raise HTTPException(
            status_code=502,
            detail="The agent could not answer the question right now.",
        ) from None

    _log_agent_tool_usage(f"user_id={current_user.id}", result)

    answer = result.final_output
    if not isinstance(answer, str) or not answer.strip():
        raise HTTPException(
            status_code=502,
            detail="The agent returned an empty answer.",
        )

    return AgentQuestionRead(answer=answer.strip(), agent=agent.name)


@router.post(
    "/tickets/{ticket_id}/agent-draft/approve",
    response_model=CommentRead,
    status_code=201,
)
async def approve_agent_draft(
    ticket_id: int,
    payload: AgentReplyApproval,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Comment:
    """Persist one approved agent draft as a comment. Never calls the model."""
    ticket = await get_visible_ticket_or_404(db, ticket_id, current_user)

    comment = Comment(
        ticket_id=ticket.id,
        user_id=current_user.id,
        body=payload.body,
    )

    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    return comment
