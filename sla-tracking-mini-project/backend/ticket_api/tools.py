"""Gemini function tools for looking up support tickets.

The declarations describe the two tools exposed to Gemini. The execution
functions reuse the application's SQLAlchemy models, Pydantic schemas, and
existing employee/agent access rules.

Tool results are plain JSON-serializable dictionaries. Invalid arguments and
missing tickets are returned as ``{"error": ...}`` so the model can recover
without raising inside the tool-calling loop.
"""

from __future__ import annotations

import logging
from typing import Any

from google.genai import types
from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from ticket_api.models import Ticket, User
from ticket_api.schemas import (
    TicketCategory,
    TicketPriority,
    TicketRead,
    TicketStatus,
)

logger = logging.getLogger(__name__)

DEFAULT_SEARCH_LIMIT = 10
MAX_SEARCH_LIMIT = 50
MAX_QUERY_LENGTH = 200
MAX_COMMENT_BODY_LENGTH = 2000

_SEARCH_ARGUMENTS = {"query", "status", "priority", "category", "limit"}
_GET_ARGUMENTS = {"ticket_id"}
_ADD_COMMENT_ARGUMENTS = {"ticket_id", "body"}


class ToolArgumentError(ValueError):
    """Raised when a Gemini tool call contains invalid arguments."""


def _enum_values(enum_type: type) -> list[str]:
    return [member.value for member in enum_type]


def _as_arguments(arguments: dict[str, Any] | None) -> dict[str, Any]:
    if arguments is None:
        return {}
    if not isinstance(arguments, dict):
        raise ToolArgumentError("Tool arguments must be a JSON object.")
    return arguments


def _reject_unknown_keys(
    arguments: dict[str, Any],
    allowed: set[str],
) -> None:
    unknown = sorted(set(arguments) - allowed)
    if unknown:
        raise ToolArgumentError(
            "Unknown tool argument(s): " + ", ".join(unknown)
        )


def _coerce_int(value: Any, name: str) -> int:
    if isinstance(value, bool):
        raise ToolArgumentError(f"{name} must be an integer.")
    if isinstance(value, int):
        return value
    if isinstance(value, float) and value.is_integer():
        return int(value)
    raise ToolArgumentError(f"{name} must be an integer.")


def _validate_optional_string(value: Any, name: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ToolArgumentError(f"{name} must be a string.")
    value = value.strip()
    return value or None


def _validate_enum(
    value: Any,
    name: str,
    enum_type: type,
) -> str | None:
    normalized = _validate_optional_string(value, name)
    if normalized is None:
        return None

    allowed = _enum_values(enum_type)
    normalized = normalized.lower()
    if normalized not in allowed:
        raise ToolArgumentError(
            f"{name} must be one of: " + ", ".join(allowed)
        )
    return normalized


def _validate_search_arguments(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    arguments = _as_arguments(arguments)
    _reject_unknown_keys(arguments, _SEARCH_ARGUMENTS)

    query = _validate_optional_string(arguments.get("query"), "query")
    if query is not None and len(query) > MAX_QUERY_LENGTH:
        raise ToolArgumentError(
            f"query must be at most {MAX_QUERY_LENGTH} characters."
        )

    status = _validate_enum(
        arguments.get("status"), "status", TicketStatus
    )
    priority = _validate_enum(
        arguments.get("priority"), "priority", TicketPriority
    )
    category = _validate_enum(
        arguments.get("category"), "category", TicketCategory
    )

    raw_limit = arguments.get("limit", DEFAULT_SEARCH_LIMIT)
    limit = _coerce_int(raw_limit, "limit")
    if limit < 1 or limit > MAX_SEARCH_LIMIT:
        raise ToolArgumentError(
            f"limit must be between 1 and {MAX_SEARCH_LIMIT}."
        )

    return {
        "query": query,
        "status": status,
        "priority": priority,
        "category": category,
        "limit": limit,
    }


def _validate_get_ticket_arguments(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    arguments = _as_arguments(arguments)
    _reject_unknown_keys(arguments, _GET_ARGUMENTS)

    if "ticket_id" not in arguments:
        raise ToolArgumentError("ticket_id is required.")

    ticket_id = _coerce_int(arguments["ticket_id"], "ticket_id")
    if ticket_id < 1:
        raise ToolArgumentError("ticket_id must be a positive integer.")

    return {"ticket_id": ticket_id}


def _validate_add_comment_arguments(
    arguments: dict[str, Any],
) -> dict[str, Any]:
    arguments = _as_arguments(arguments)
    _reject_unknown_keys(arguments, _ADD_COMMENT_ARGUMENTS)

    if "ticket_id" not in arguments:
        raise ToolArgumentError("ticket_id is required.")
    if "body" not in arguments:
        raise ToolArgumentError("body is required.")

    ticket_id = _coerce_int(arguments["ticket_id"], "ticket_id")
    if ticket_id < 1:
        raise ToolArgumentError("ticket_id must be a positive integer.")

    body = arguments.get("body")
    if not isinstance(body, str):
        raise ToolArgumentError("body must be a string.")
    body = body.strip()
    if not body:
        raise ToolArgumentError("body must not be blank.")
    if len(body) > MAX_COMMENT_BODY_LENGTH:
        raise ToolArgumentError(
            f"body must be at most {MAX_COMMENT_BODY_LENGTH} characters."
        )

    return {"ticket_id": ticket_id, "body": body}


def _like_pattern(value: str) -> str:
    """Escape LIKE wildcards so a search term is matched literally."""
    escaped = (
        value.replace("\\", "\\\\")
        .replace("%", "\\%")
        .replace("_", "\\_")
    )
    return f"%{escaped}%"


def _ticket_to_dict(ticket: Ticket) -> dict[str, Any]:
    return TicketRead.model_validate(ticket).model_dump(mode="json")


def search_tickets(
    db: Session,
    current_user: User,
    *,
    query: str | None = None,
    status: str | None = None,
    priority: str | None = None,
    category: str | None = None,
    limit: int = DEFAULT_SEARCH_LIMIT,
) -> dict[str, Any]:
    """Search tickets with the same access rules as the HTTP API.

    Employees only see their own tickets. Agents see all tickets.
    """
    stmt = select(Ticket)

    if current_user.role == "employee":
        stmt = stmt.where(Ticket.user_id == current_user.id)

    if query:
        pattern = _like_pattern(query)
        stmt = stmt.where(
            or_(
                Ticket.title.ilike(pattern, escape="\\"),
                Ticket.description.ilike(pattern, escape="\\"),
            )
        )
    if status is not None:
        stmt = stmt.where(Ticket.status == status)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority)
    if category is not None:
        stmt = stmt.where(Ticket.category == category)

    stmt = stmt.order_by(Ticket.id.asc()).limit(limit)
    tickets = list(db.scalars(stmt).all())

    return {
        "count": len(tickets),
        "limit": limit,
        "tickets": [_ticket_to_dict(ticket) for ticket in tickets],
    }


def get_ticket(
    db: Session,
    current_user: User,
    *,
    ticket_id: int,
) -> dict[str, Any]:
    """Return one ticket if the current user is allowed to see it."""
    ticket = db.get(Ticket, ticket_id)

    if ticket is None:
        return {"error": f"Ticket {ticket_id} not found."}

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        return {"error": f"Ticket {ticket_id} not found."}

    return {"ticket": _ticket_to_dict(ticket)}


def propose_add_comment(
    db: Session,
    current_user: User,
    *,
    ticket_id: int,
    body: str,
) -> dict[str, Any]:
    """Validate a comment proposal without writing to the database.

    The model may propose a comment, but actual persistence happens only after
    explicit human approval through the authenticated FastAPI approval endpoint.
    """
    ticket = db.get(Ticket, ticket_id)

    if ticket is None:
        return {"error": f"Ticket {ticket_id} not found."}

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        return {"error": f"Ticket {ticket_id} not found."}

    return {
        "status": "pending_approval",
        "approval_required": True,
        "message": (
            "Comment proposal created. No comment was saved. "
            "A human must explicitly approve this proposal before it is posted."
        ),
        "proposal": {
            "ticket_id": ticket.id,
            "body": body,
        },
    }


SEARCH_TICKETS_DECLARATION = types.FunctionDeclaration(
    name="search_tickets",
    description=(
        "Search support tickets by free text, status, priority, or category. "
        "Returns a limited list of matching tickets. Employees can only see "
        "their own tickets."
    ),
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "query": types.Schema(
                type=types.Type.STRING,
                description=(
                    "Optional free-text term matched against ticket title "
                    "and description."
                ),
            ),
            "status": types.Schema(
                type=types.Type.STRING,
                description="Optional ticket status filter.",
                enum=_enum_values(TicketStatus),
            ),
            "priority": types.Schema(
                type=types.Type.STRING,
                description="Optional ticket priority filter.",
                enum=_enum_values(TicketPriority),
            ),
            "category": types.Schema(
                type=types.Type.STRING,
                description="Optional ticket category filter.",
                enum=_enum_values(TicketCategory),
            ),
            "limit": types.Schema(
                type=types.Type.INTEGER,
                description=(
                    "Maximum number of tickets to return "
                    f"(1-{MAX_SEARCH_LIMIT}, default {DEFAULT_SEARCH_LIMIT})."
                ),
            ),
        },
    ),
)


GET_TICKET_DECLARATION = types.FunctionDeclaration(
    name="get_ticket",
    description=(
        "Retrieve a single support ticket by its numeric ticket ID. "
        "Employees can only retrieve their own tickets."
    ),
    parameters=types.Schema(
        type=types.Type.OBJECT,
        properties={
            "ticket_id": types.Schema(
                type=types.Type.INTEGER,
                description="Numeric ID of the ticket to retrieve.",
            ),
        },
        required=["ticket_id"],
    ),
)


TICKET_TOOLS = [
    types.Tool(
        function_declarations=[
            SEARCH_TICKETS_DECLARATION,
            GET_TICKET_DECLARATION,
        ]
    )
]


def execute_tool_call(
    name: str,
    arguments: dict[str, Any] | None,
    db: Session,
    current_user: User,
) -> dict[str, Any]:
    """Validate and execute one tool call.

    Unknown tools and invalid arguments are reported to the model instead of
    raising. Logging records only the tool name and a non-sensitive summary.
    add_comment is proposal-only and never writes to the database.
    """
    logger.info("Executing tool: %s", name or "<unnamed>")

    try:
        if name == "search_tickets":
            result = search_tickets(
                db, current_user, **_validate_search_arguments(arguments)
            )
            logger.info(
                "Tool search_tickets returned %s ticket(s).",
                result.get("count", 0),
            )
            return result

        if name == "get_ticket":
            result = get_ticket(
                db, current_user, **_validate_get_ticket_arguments(arguments)
            )
            logger.info(
                "Tool get_ticket returned %s.",
                "a ticket" if "ticket" in result else "an error",
            )
            return result

        if name == "add_comment":
            result = propose_add_comment(
                db, current_user, **_validate_add_comment_arguments(arguments)
            )
            logger.info(
                "Tool add_comment returned %s.",
                result.get("status", "an error"),
            )
            return result

        logger.warning("Unknown tool requested: %s", name or "<unnamed>")
        return {"error": f"Unknown tool: {name or '<unnamed>'}"}
    except ToolArgumentError as exc:
        logger.warning("Invalid arguments for tool %s: %s", name, exc)
        return {"error": str(exc)}
