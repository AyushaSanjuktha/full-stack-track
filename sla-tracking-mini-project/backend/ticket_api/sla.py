"""Pure SLA policy helpers for ticket due dates and state checks."""

from datetime import datetime, timedelta, timezone
from typing import Final

SLA_HOURS: Final[dict[str, timedelta]] = {
    "high": timedelta(hours=4),
    "medium": timedelta(hours=24),
    "low": timedelta(hours=72),
}
DUE_SOON_WINDOW: Final[timedelta] = timedelta(hours=4)
ACTIVE_TICKET_STATUSES: Final[frozenset[str]] = frozenset(
    {"open", "in_progress"}
)


def utc_now() -> datetime:
    """Return the current time as a timezone-aware UTC datetime."""
    return datetime.now(timezone.utc)


def to_aware_utc(value: datetime) -> datetime:
    """Return a datetime as timezone-aware UTC, treating naive values as UTC."""
    if value.tzinfo is None or value.utcoffset() is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def to_naive_utc(value: datetime) -> datetime:
    """Return a datetime as naive UTC for storage and database comparisons."""
    return to_aware_utc(value).replace(tzinfo=None)


def _sla_window(priority: str) -> timedelta:
    """Return the SLA target for a priority."""
    try:
        return SLA_HOURS[priority]
    except KeyError as exc:
        raise ValueError(f"Unknown ticket priority: {priority!r}") from exc


def calculate_due_at(created_at: datetime, priority: str) -> datetime:
    """Calculate the SLA deadline from the original creation time."""
    return to_aware_utc(created_at) + _sla_window(priority)


def build_ticket_sla_fields(
    clock_value: datetime,
    priority: str,
) -> tuple[datetime, datetime]:
    """Build the stored created_at and due_at pair for a ticket."""
    created_at = to_naive_utc(clock_value)
    due_at = to_naive_utc(calculate_due_at(created_at, priority))
    return created_at, due_at


def _is_active(status: str) -> bool:
    """Return whether a ticket status is subject to SLA deadlines."""
    return status in ACTIVE_TICKET_STATUSES


def is_overdue(status: str, due_at: datetime, now: datetime) -> bool:
    """Return whether an active ticket is past its SLA due date."""
    if not _is_active(status):
        return False

    return to_aware_utc(due_at) < to_aware_utc(now)


def is_due_soon(status: str, due_at: datetime, now: datetime) -> bool:
    """Return whether an active ticket is due within the inclusive window."""
    if not _is_active(status):
        return False

    due_at_utc = to_aware_utc(due_at)
    now_utc = to_aware_utc(now)
    return now_utc <= due_at_utc <= now_utc + DUE_SOON_WINDOW
