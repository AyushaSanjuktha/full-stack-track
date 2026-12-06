from fastapi import Depends, FastAPI, Query, Response
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticket_api.db import get_db
from ticket_api.errors import (
    ConflictError,
    InvalidTransitionError,
    NotFoundError,
    register_exception_handlers,
)
from ticket_api.models import Comment, Ticket, User
from ticket_api.schemas import (
    CommentCreate,
    CommentRead,
    TicketCreate,
    TicketList,
    TicketPriority,
    TicketRead,
    TicketStatus,
    TicketUpdate,
    UserCreate,
    UserRead,
)

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    TicketStatus.OPEN.value: {TicketStatus.IN_PROGRESS.value},
    TicketStatus.IN_PROGRESS.value: {TicketStatus.OPEN.value, TicketStatus.RESOLVED.value},
    TicketStatus.RESOLVED.value: {TicketStatus.OPEN.value, TicketStatus.CLOSED.value},
    TicketStatus.CLOSED.value: set(),
}

app = FastAPI(title="Ticket Management API", version="1.0.0")
register_exception_handlers(app)


def _get_user_or_404(db: Session, user_id: int) -> User:
    user = db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} not found")
    return user


def _get_ticket_or_404(db: Session, ticket_id: int) -> Ticket:
    ticket = db.get(Ticket, ticket_id)
    if ticket is None:
        raise NotFoundError(f"Ticket {ticket_id} not found")
    return ticket


@app.post("/users", response_model=UserRead, status_code=201)
def create_user(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    existing = db.scalar(select(User).where(User.email == payload.email))
    if existing is not None:
        raise ConflictError("Email already exists")

    user = User(name=payload.name, email=payload.email)
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Email already exists") from exc
    db.refresh(user)
    return user


@app.get("/users/{user_id}", response_model=UserRead)
def get_user(user_id: int, db: Session = Depends(get_db)) -> User:
    return _get_user_or_404(db, user_id)


@app.post("/tickets", response_model=TicketRead, status_code=201)
def create_ticket(payload: TicketCreate, db: Session = Depends(get_db)) -> Ticket:
    _get_user_or_404(db, payload.user_id)
    if payload.assignee_id is not None:
        _get_user_or_404(db, payload.assignee_id)

    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        priority=payload.priority.value,
        user_id=payload.user_id,
        assignee_id=payload.assignee_id,
        status=TicketStatus.OPEN.value,
    )
    db.add(ticket)
    db.commit()
    db.refresh(ticket)
    return ticket


@app.get("/tickets", response_model=TicketList)
def list_tickets(
    status: TicketStatus | None = None,
    priority: TicketPriority | None = None,
    assignee_id: int | None = Query(default=None, ge=1),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user_id: int | None = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> TicketList:
    stmt = select(Ticket)
    if status is not None:
        stmt = stmt.where(Ticket.status == status.value)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority.value)
    if assignee_id is not None:
        stmt = stmt.where(Ticket.assignee_id == assignee_id)
    if user_id is not None:
        stmt = stmt.where(Ticket.user_id == user_id)

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = list(
        db.scalars(stmt.order_by(Ticket.id.asc()).limit(limit).offset(offset)).all()
    )
    return TicketList(total=total or 0, limit=limit, offset=offset, items=items)


@app.get("/tickets/{ticket_id}", response_model=TicketRead)
def get_ticket(ticket_id: int, db: Session = Depends(get_db)) -> Ticket:
    return _get_ticket_or_404(db, ticket_id)


@app.patch("/tickets/{ticket_id}", response_model=TicketRead)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
) -> Ticket:
    ticket = _get_ticket_or_404(db, ticket_id)

    if "assignee_id" in payload.model_fields_set:
        if payload.assignee_id is not None:
            _get_user_or_404(db, payload.assignee_id)
        ticket.assignee_id = payload.assignee_id

    if "priority" in payload.model_fields_set and payload.priority is not None:
        ticket.priority = payload.priority.value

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

    db.commit()
    db.refresh(ticket)
    return ticket


@app.delete("/tickets/{ticket_id}", status_code=204)
def delete_ticket(ticket_id: int, db: Session = Depends(get_db)) -> Response:
    ticket = _get_ticket_or_404(db, ticket_id)
    db.delete(ticket)
    db.commit()
    return Response(status_code=204)


@app.post("/tickets/{ticket_id}/comments", response_model=CommentRead, status_code=201)
def create_comment(
    ticket_id: int,
    payload: CommentCreate,
    db: Session = Depends(get_db),
) -> Comment:
    _get_ticket_or_404(db, ticket_id)
    _get_user_or_404(db, payload.user_id)

    comment = Comment(ticket_id=ticket_id, user_id=payload.user_id, body=payload.body)
    db.add(comment)
    db.commit()
    db.refresh(comment)
    return comment


@app.get("/tickets/{ticket_id}/comments", response_model=list[CommentRead])
def list_comments(ticket_id: int, db: Session = Depends(get_db)) -> list[Comment]:
    _get_ticket_or_404(db, ticket_id)
    stmt = select(Comment).where(Comment.ticket_id == ticket_id).order_by(Comment.id.asc())
    return list(db.scalars(stmt).all())
