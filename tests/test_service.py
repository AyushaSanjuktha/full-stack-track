from datetime import datetime, timezone

import pytest

from app.errors import (
    InvalidTicketError,
    InvalidTransitionError,
    TicketError,
    TicketNotFoundError,
)
from app.models import Priority, Status, Ticket
from app.repository import InMemoryTicketRepository
from app.service import TicketService

FIXED = datetime(2026, 12, 4, 9, 30, tzinfo=timezone.utc)


def _fixed_clock() -> datetime:
    return FIXED


def _advance_to(service: TicketService, status: Status) -> Ticket:
    ticket = service.create("Issue", Priority.MEDIUM)
    if status is Status.OPEN:
        return ticket
    if status is Status.CLOSED:
        return service.update_status(ticket.id, Status.CLOSED)
    ticket = service.update_status(ticket.id, Status.IN_PROGRESS)
    if status is Status.IN_PROGRESS:
        return ticket
    return service.update_status(ticket.id, Status.RESOLVED)


@pytest.fixture
def service() -> TicketService:
    return TicketService(InMemoryTicketRepository(), clock=_fixed_clock)


def test_create_stores_open_ticket_with_fixed_timestamp(service: TicketService) -> None:
    ticket = service.create("Login issue", Priority.HIGH)

    assert ticket.id == 1
    assert ticket.title == "Login issue"
    assert ticket.priority is Priority.HIGH
    assert ticket.status is Status.OPEN
    assert ticket.created_at == FIXED
    assert service.get(1) == ticket


def test_create_assigns_incrementing_ids(service: TicketService) -> None:
    first = service.create("First", Priority.LOW)
    second = service.create("Second", Priority.HIGH)

    assert first.id == 1
    assert second.id == 2


def test_create_strips_title(service: TicketService) -> None:
    ticket = service.create("  Login issue  ", Priority.LOW)

    assert ticket.title == "Login issue"


@pytest.mark.parametrize("title", ["", "   "])
def test_create_rejects_blank_title(service: TicketService, title: str) -> None:
    with pytest.raises(InvalidTicketError) as exc_info:
        service.create(title, Priority.LOW)

    assert isinstance(exc_info.value, TicketError)
    assert "title" in str(exc_info.value)
    assert service.list_tickets() == []


@pytest.mark.parametrize("priority", ["high", None])
def test_create_rejects_invalid_priority(service: TicketService, priority: object) -> None:
    with pytest.raises(InvalidTicketError) as exc_info:
        service.create("Login issue", priority)  # type: ignore[arg-type]

    assert isinstance(exc_info.value, TicketError)
    assert "priority" in str(exc_info.value)


def test_get_returns_created_ticket(service: TicketService) -> None:
    created = service.create("Payment issue", Priority.MEDIUM)

    fetched = service.get(created.id)

    assert fetched == created
    assert fetched.title == "Payment issue"


def test_get_missing_ticket_raises(service: TicketService) -> None:
    with pytest.raises(TicketNotFoundError) as exc_info:
        service.get(99)

    assert isinstance(exc_info.value, TicketError)
    assert "99" in str(exc_info.value)


def test_list_tickets_returns_all_in_id_order(service: TicketService) -> None:
    high = service.create("High", Priority.HIGH)
    low = service.create("Low", Priority.LOW)
    medium = service.create("Medium", Priority.MEDIUM)

    listed = service.list_tickets()

    assert [ticket.id for ticket in listed] == [high.id, low.id, medium.id]


def test_list_tickets_filters_by_status(service: TicketService) -> None:
    open_ticket = service.create("Open", Priority.LOW)
    closed_ticket = service.create("Closed", Priority.LOW)
    service.update_status(closed_ticket.id, Status.CLOSED)

    assert service.list_tickets(status=Status.OPEN) == [open_ticket]
    assert service.list_tickets(status=Status.CLOSED) == [closed_ticket]


def test_list_tickets_filters_by_priority(service: TicketService) -> None:
    low = service.create("Low", Priority.LOW)
    service.create("High", Priority.HIGH)

    assert service.list_tickets(priority=Priority.LOW) == [low]


def test_list_tickets_filters_by_status_and_priority(service: TicketService) -> None:
    match = service.create("Match", Priority.HIGH)
    service.create("Other priority", Priority.LOW)
    closed = service.create("Other status", Priority.HIGH)
    service.update_status(closed.id, Status.CLOSED)

    listed = service.list_tickets(status=Status.OPEN, priority=Priority.HIGH)

    assert listed == [match]


@pytest.mark.parametrize(
    ("start", "target"),
    [
        (Status.OPEN, Status.IN_PROGRESS),
        (Status.OPEN, Status.CLOSED),
        (Status.IN_PROGRESS, Status.RESOLVED),
        (Status.IN_PROGRESS, Status.OPEN),
        (Status.RESOLVED, Status.CLOSED),
        (Status.RESOLVED, Status.IN_PROGRESS),
    ],
)
def test_update_status_allows_legal_transitions(
    service: TicketService,
    start: Status,
    target: Status,
) -> None:
    ticket = _advance_to(service, start)

    updated = service.update_status(ticket.id, target)

    assert updated.status is target
    assert service.get(ticket.id).status is target


@pytest.mark.parametrize(
    ("start", "target"),
    [
        (Status.OPEN, Status.RESOLVED),
        (Status.IN_PROGRESS, Status.CLOSED),
        (Status.RESOLVED, Status.OPEN),
        (Status.CLOSED, Status.OPEN),
        (Status.CLOSED, Status.IN_PROGRESS),
        (Status.CLOSED, Status.RESOLVED),
        (Status.CLOSED, Status.CLOSED),
        (Status.OPEN, Status.OPEN),
        (Status.IN_PROGRESS, Status.IN_PROGRESS),
        (Status.RESOLVED, Status.RESOLVED),
    ],
)
def test_update_status_rejects_illegal_transitions(
    service: TicketService,
    start: Status,
    target: Status,
) -> None:
    ticket = _advance_to(service, start)

    with pytest.raises(InvalidTransitionError) as exc_info:
        service.update_status(ticket.id, target)

    assert isinstance(exc_info.value, TicketError)
    assert "cannot transition" in str(exc_info.value)
    assert service.get(ticket.id).status is start


def test_update_status_missing_ticket_raises(service: TicketService) -> None:
    with pytest.raises(TicketNotFoundError) as exc_info:
        service.update_status(42, Status.IN_PROGRESS)

    assert isinstance(exc_info.value, TicketError)
    assert "42" in str(exc_info.value)


def test_update_status_rejects_non_status(service: TicketService) -> None:
    ticket = service.create("Issue", Priority.LOW)

    with pytest.raises(InvalidTicketError) as exc_info:
        service.update_status(ticket.id, "closed")  # type: ignore[arg-type]

    assert isinstance(exc_info.value, TicketError)
    assert "status" in str(exc_info.value)
    assert service.get(ticket.id).status is Status.OPEN


def test_list_tickets_rejects_invalid_status_filter(service: TicketService) -> None:
    service.create("Issue", Priority.LOW)

    with pytest.raises(InvalidTicketError) as exc_info:
        service.list_tickets(status="open")  # type: ignore[arg-type]

    assert isinstance(exc_info.value, TicketError)
    assert "status" in str(exc_info.value)


def test_list_tickets_rejects_invalid_priority_filter(service: TicketService) -> None:
    service.create("Issue", Priority.LOW)

    with pytest.raises(InvalidTicketError) as exc_info:
        service.list_tickets(priority="low")  # type: ignore[arg-type]

    assert isinstance(exc_info.value, TicketError)
    assert "priority" in str(exc_info.value)
