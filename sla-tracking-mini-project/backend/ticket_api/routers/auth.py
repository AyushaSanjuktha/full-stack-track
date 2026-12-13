"""Authentication and user routes."""

from collections import defaultdict, deque
from time import monotonic

from fastapi import APIRouter, Depends, HTTPException
from fastapi.concurrency import run_in_threadpool
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ticket_api.auth import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_password,
)
from ticket_api.db import get_db
from ticket_api.errors import ConflictError
from ticket_api.models import User
from ticket_api.routers.common import get_user_or_404
from ticket_api.schemas import UserCreate, UserRead

router = APIRouter()

MAX_LOGIN_ATTEMPTS = 5
LOGIN_WINDOW_SECONDS = 15 * 60

failed_login_attempts = defaultdict(deque)


@router.get("/users/me", response_model=UserRead)
def read_users_me(
    current_user: User = Depends(get_current_user),
):
    return current_user


@router.post("/users", response_model=UserRead, status_code=201)
async def create_user(
    payload: UserCreate,
    db: AsyncSession = Depends(get_db),
) -> User:
    existing = await db.scalar(select(User).where(User.email == payload.email))

    if existing is not None:
        raise ConflictError("Email already exists")

    user = User(
        name=payload.name,
        email=payload.email,
        hashed_password=await run_in_threadpool(hash_password, payload.password),
        role="employee",
    )

    db.add(user)

    try:
        await db.commit()
    except IntegrityError as exc:
        await db.rollback()
        raise ConflictError("Email already exists") from exc

    await db.refresh(user)
    return user


@router.post("/token")
async def login(
    form_data: OAuth2PasswordRequestForm = Depends(),
    db: AsyncSession = Depends(get_db),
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

    user = await db.scalar(
        select(User).where(User.email == form_data.username)
    )

    if (
        user is None
        or not user.is_active
        or user.hashed_password is None
        or not await run_in_threadpool(
            verify_password,
            form_data.password,
            user.hashed_password,
        )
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


@router.get("/users/{user_id}", response_model=UserRead)
async def get_user(
    user_id: int,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> User:
    if current_user.role == "employee" and current_user.id != user_id:
        raise HTTPException(
            status_code=403,
            detail="You can only view your own profile",
        )

    return await get_user_or_404(db, user_id)
