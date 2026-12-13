"""Shared helpers for the FastAPI route modules."""

from sqlalchemy.ext.asyncio import AsyncSession

from ticket_api.errors import NotFoundError
from ticket_api.models import Ticket, User


async def get_user_or_404(db: AsyncSession, user_id: int) -> User:
    user = await db.get(User, user_id)
    if user is None:
        raise NotFoundError(f"User {user_id} not found")
    return user


async def get_ticket_or_404(db: AsyncSession, ticket_id: int) -> Ticket:
    ticket = await db.get(Ticket, ticket_id)
    if ticket is None:
        raise NotFoundError(f"Ticket {ticket_id} not found")
    return ticket


async def get_visible_ticket_or_404(
    db: AsyncSession,
    ticket_id: int,
    current_user: User,
) -> Ticket:
    """Return a ticket or raise 404 using the API's access conventions."""
    ticket = await get_ticket_or_404(db, ticket_id)

    if current_user.role == "employee" and ticket.user_id != current_user.id:
        raise NotFoundError(f"Ticket {ticket_id} not found")

    return ticket
