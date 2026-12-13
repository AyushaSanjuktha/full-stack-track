"""Ticket and dashboard routes."""

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ticket_api.auth import get_current_user
from ticket_api.db import get_db
from ticket_api.errors import (
    ConflictError,
    InvalidTransitionError,
    NotFoundError,
)
from ticket_api.models import Comment, Ticket, TicketAISuggestion, User
from ticket_api.routers.common import get_ticket_or_404, get_user_or_404
from ticket_api.schemas import (
    CommentCreate,
    CommentRead,
    PriorityCounts,
    SlaDashboard,
    TicketCreate,
    TicketList,
    TicketPriority,
    TicketRead,
    TicketStatus,
    TicketUpdate,
)
from ticket_api.sla import (
    ACTIVE_TICKET_STATUSES,
    DUE_SOON_WINDOW,
    build_ticket_sla_fields,
    calculate_due_at,
    to_naive_utc,
    utc_now,
)

router = APIRouter()

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    TicketStatus.OPEN.value: {TicketStatus.IN_PROGRESS.value},
    TicketStatus.IN_PROGRESS.value: {TicketStatus.OPEN.value, TicketStatus.RESOLVED.value},
    TicketStatus.RESOLVED.value: {TicketStatus.OPEN.value, TicketStatus.CLOSED.value},
    TicketStatus.CLOSED.value: set(),
}


@router.post("/tickets", response_model=TicketRead, status_code=201)
async def create_ticket(
    payload: TicketCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    clock_value = utc_now()
    created_at, due_at = build_ticket_sla_fields(
        clock_value,
        payload.priority.value,
    )

    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        priority=payload.priority.value,
        category=payload.category.value,
        created_at=created_at,
        due_at=due_at,
        user_id=current_user.id,
        assignee_id=None,
        status=TicketStatus.OPEN.value,
    )

    db.add(ticket)

    if payload.suggestion_id is not None:
        suggestion = await db.get(TicketAISuggestion, payload.suggestion_id)

        if suggestion is None or suggestion.user_id != current_user.id:
            raise NotFoundError(
                f"AI suggestion {payload.suggestion_id} not found"
            )

        if suggestion.ticket_id is not None:
            raise ConflictError("AI suggestion has already been used")

        await db.flush()
        suggestion.ticket_id = ticket.id
        suggestion.final_category = ticket.category
        suggestion.final_priority = ticket.priority
        suggestion.category_accepted = (
            suggestion.suggested_category == ticket.category
        )
        suggestion.priority_accepted = (
            suggestion.suggested_priority == ticket.priority
        )
        final_reply = (
            payload.reply.strip() if payload.reply is not None else None
        )
        suggestion.final_reply = final_reply
        suggestion.reply_accepted = (
            None
            if final_reply is None
            else final_reply == suggestion.suggested_reply.strip()
        )

    await db.commit()
    await db.refresh(ticket)
    return ticket


@router.get("/tickets", response_model=TicketList)
async def list_tickets(
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    assignee_id: int | None = Query(default=None, ge=1),
    overdue: bool | None = Query(default=None),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user_id: int | None = Query(default=None, ge=1),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> TicketList:
    stmt = select(Ticket)

    if current_user.role == "employee":
        stmt = stmt.where(Ticket.user_id == current_user.id)
    elif user_id is not None:
        stmt = stmt.where(Ticket.user_id == user_id)

    if status is not None:
        stmt = stmt.where(Ticket.status == status.value)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority.value)
    if assignee_id is not None:
        stmt = stmt.where(Ticket.assignee_id == assignee_id)
    if overdue is not None:
        now = to_naive_utc(utc_now())
        overdue_condition = Ticket.status.in_(
            tuple(ACTIVE_TICKET_STATUSES)
        ) & (Ticket.due_at < now)
        stmt = stmt.where(
            overdue_condition if overdue else ~overdue_condition
        )

    total = await db.scalar(select(func.count()).select_from(stmt.subquery()))

    items = list(
        (
            await db.scalars(
                stmt.order_by(Ticket.id.asc()).limit(limit).offset(offset)
            )
        ).all()
    )

    return TicketList(
        total=total or 0,
        limit=limit,
        offset=offset,
        items=items,
    )


@router.get("/dashboard/sla", response_model=SlaDashboard)
async def get_sla_dashboard(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> SlaDashboard:
    now = to_naive_utc(utc_now())
    scope = []

    if current_user.role == "employee":
        scope.append(Ticket.user_id == current_user.id)

    active_condition = Ticket.status.in_(tuple(ACTIVE_TICKET_STATUSES))
    overdue_condition = active_condition & (Ticket.due_at < now)
    due_soon_condition = (
        active_condition
        & (Ticket.due_at >= now)
        & (Ticket.due_at <= now + DUE_SOON_WINDOW)
    )
    open_condition = Ticket.status == TicketStatus.OPEN.value

    open_count = await db.scalar(
        select(func.count()).select_from(Ticket).where(
            open_condition, *scope
        )
    )
    overdue_count = await db.scalar(
        select(func.count()).select_from(Ticket).where(
            overdue_condition, *scope
        )
    )
    due_soon_count = await db.scalar(
        select(func.count()).select_from(Ticket).where(
            due_soon_condition, *scope
        )
    )

    priority_rows = (
        await db.execute(
            select(Ticket.priority, func.count())
            .where(open_condition, *scope)
            .group_by(Ticket.priority)
        )
    ).all()

    open_by_priority = {"low": 0, "medium": 0, "high": 0}
    for priority, count in priority_rows:
        if priority in open_by_priority:
            open_by_priority[priority] = int(count)

    return SlaDashboard(
        open_count=int(open_count or 0),
        overdue_count=int(overdue_count or 0),
        due_soon_count=int(due_soon_count or 0),
        open_by_priority=PriorityCounts(**open_by_priority),
    )


@router.get("/tickets/{ticket_id}", response_model=TicketRead)
async def get_ticket(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    return ticket


@router.patch("/tickets/{ticket_id}", response_model=TicketRead)
async def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee":
        if ticket.user_id != current_user.id:
            raise NotFoundError(f"Ticket {ticket_id} not found")

        if "assignee_id" in payload.model_fields_set:
            raise HTTPException(
                status_code=403,
                detail="Employees cannot assign tickets",
            )

    if "assignee_id" in payload.model_fields_set:
        if current_user.role != "agent":
            raise HTTPException(
                status_code=403,
                detail="Agent access required",
            )

        if payload.assignee_id is not None:
            await get_user_or_404(db, payload.assignee_id)

        ticket.assignee_id = payload.assignee_id

    if "priority" in payload.model_fields_set and payload.priority is not None:
        ticket.priority = payload.priority.value
        ticket.due_at = to_naive_utc(
            calculate_due_at(ticket.created_at, ticket.priority)
        )

    if "status" in payload.model_fields_set and payload.status is not None:
        new_status = payload.status.value
        current_status = ticket.status

        if new_status != current_status:
            allowed = ALLOWED_TRANSITIONS.get(current_status, set())

            if new_status not in allowed:
                raise InvalidTransitionError(
                    f"Cannot transition ticket from '{current_status}' to '{new_status}'"
                )

            ticket.status = new_status

    await db.commit()
    await db.refresh(ticket)
    return ticket


@router.delete("/tickets/{ticket_id}", status_code=204)
async def delete_ticket(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    await db.delete(ticket)
    await db.commit()

    return Response(status_code=204)


@router.post("/tickets/{ticket_id}/comments", response_model=CommentRead, status_code=201)
async def create_comment(
    ticket_id: int,
    payload: CommentCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Comment:
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    comment = Comment(
        ticket_id=ticket_id,
        user_id=current_user.id,
        body=payload.body,
    )

    db.add(comment)
    await db.commit()
    await db.refresh(comment)

    return comment


@router.get("/tickets/{ticket_id}/comments", response_model=list[CommentRead])
async def list_comments(
    ticket_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[Comment]:
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    stmt = (
        select(Comment)
        .where(Comment.ticket_id == ticket_id)
        .order_by(Comment.id.asc())
    )

    return list((await db.scalars(stmt)).all())
