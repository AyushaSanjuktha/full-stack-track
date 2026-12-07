from collections import defaultdict, deque
from time import monotonic
from fastapi.security import OAuth2PasswordRequestForm
from fastapi import Depends, FastAPI, HTTPException, Query, Response
from fastapi.middleware.cors import CORSMiddleware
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
from ticket_api.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    require_agent,
    verify_password,
)

ALLOWED_TRANSITIONS: dict[str, set[str]] = {
    TicketStatus.OPEN.value: {TicketStatus.IN_PROGRESS.value},
    TicketStatus.IN_PROGRESS.value: {TicketStatus.OPEN.value, TicketStatus.RESOLVED.value},
    TicketStatus.RESOLVED.value: {TicketStatus.OPEN.value, TicketStatus.CLOSED.value},
    TicketStatus.CLOSED.value: set(),
}
MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60

failed_login_attempts = defaultdict(deque)
app = FastAPI(title="Ticket Management API", version="1.0.0")
register_exception_handlers(app)
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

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

@app.get("/users/me", response_model=UserRead)
def read_users_me(
    current_user: User = Depends(get_current_user),
):
    return current_user

@app.post("/users", response_model=UserRead, status_code=201)
def create_user(payload: UserCreate, db: Session = Depends(get_db)) -> User:
    existing = db.scalar(select(User).where(User.email == payload.email))

    if existing is not None:
        raise ConflictError("Email already exists")

    user = User(
        name=payload.name,
        email=payload.email,
        hashed_password=hash_password(payload.password),
        role="employee",
    )

    db.add(user)

    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("Email already exists") from exc

    db.refresh(user)
    return user
@app.post("/token")
def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: Session = Depends(get_db),
):
    username = form_data.username.strip().lower()
    attempts = failed_login_attempts[username]
    now = monotonic()

    while attempts and now - attempts[0] >= LOGIN_WINDOW_SECONDS:
        attempts.popleft()

    if len(attempts) >= MAX_LOGIN_ATTEMPTS:
        raise HTTPException(
            status_code=429,
            detail="Too many login attempts. Try again later.",
        )

    user = db.scalar(
        select(User).where(User.email == form_data.username)
    )

    if (
        user is None
        or not user.is_active
        or user.hashed_password is None
        or not verify_password(form_data.password, user.hashed_password)
    ):
        attempts.append(now)
        raise HTTPException(
            status_code=401,
            detail="Incorrect email or password",
            headers={"WWW-Authenticate": "Bearer"},
        )

    failed_login_attempts.pop(username, None)

    return {
        "access_token": create_access_token(user),
        "token_type": "bearer",
    }

@app.get("/users/{user_id}", response_model=UserRead)
def get_user(
    user_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role == "employee" and current_user.id != user_id:
        raise HTTPException(
            status_code=403,
            detail="You can only view your own profile",
        )

    return _get_user_or_404(db, user_id)

@app.post("/tickets", response_model=TicketRead, status_code=201)
def create_ticket(
    payload: TicketCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    ticket = Ticket(
        title=payload.title,
        description=payload.description,
        priority=payload.priority.value,
        user_id=current_user.id,
        assignee_id=None,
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

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))

    items = list(
        db.scalars(
            stmt.order_by(Ticket.id.asc()).limit(limit).offset(offset)
        ).all()
    )

    return TicketList(
        total=total or 0,
        limit=limit,
        offset=offset,
        items=items,
    )


@app.get("/tickets/{ticket_id}", response_model=TicketRead)
def get_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    ticket = _get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    return ticket

@app.patch("/tickets/{ticket_id}", response_model=TicketRead)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Ticket:
    ticket = _get_ticket_or_404(db, ticket_id)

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
def delete_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Response:
    ticket = _get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    db.delete(ticket)
    db.commit()

    return Response(status_code=204)


@app.post("/tickets/{ticket_id}/comments", response_model=CommentRead, status_code=201)
def create_comment(
    ticket_id: int,
    payload: CommentCreate,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> Comment:
    ticket = _get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    comment = Comment(
        ticket_id=ticket_id,
        user_id=current_user.id,
        body=payload.body,
    )

    db.add(comment)
    db.commit()
    db.refresh(comment)

    return comment

@app.get("/tickets/{ticket_id}/comments", response_model=list[CommentRead])
def list_comments(
    ticket_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> list[Comment]:
    ticket = _get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    stmt = (
        select(Comment)
        .where(Comment.ticket_id == ticket_id)
        .order_by(Comment.id.asc())
    )

    return list(db.scalars(stmt).all())