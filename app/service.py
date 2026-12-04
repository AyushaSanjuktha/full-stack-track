from collections.abc import Callable
from datetime import datetime, timezone

from app.errors import InvalidTicketError, InvalidTransitionError, TicketNotFoundError
from app.models import Priority, Status, Ticket
from app.repository import TicketRepository

_ALLOWED: dict[Status, frozenset[Status]] = {
    Status.OPEN: frozenset({Status.IN_PROGRESS, Status.CLOSED}),
    Status.IN_PROGRESS: frozenset({Status.RESOLVED, Status.OPEN}),
    Status.RESOLVED: frozenset({Status.CLOSED, Status.IN_PROGRESS}),
    Status.CLOSED: frozenset(),
}


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _require_title(title: str) -> str:
    if not isinstance(title, str):
        raise InvalidTicketError("title must be a string")
    stripped = title.strip()
    if not stripped:
        raise InvalidTicketError("title must not be blank")
    return stripped


def _require_priority(priority: Priority) -> Priority:
    if not isinstance(priority, Priority):
        raise InvalidTicketError("priority must be a Priority")
    return priority


def _require_status(status: Status) -> Status:
    if not isinstance(status, Status):
        raise InvalidTicketError("status must be a Status")
    return status


def _require_transition(current: Status, new_status: Status) -> None:
    if new_status not in _ALLOWED[current]:
        raise InvalidTransitionError(
            f"cannot transition from {current.value} to {new_status.value}"
        )


class TicketService:
    def __init__(
        self,
        repository: TicketRepository,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._repository = repository
        self._clock = _utc_now if clock is None else clock

    def create(self, title: str, priority: Priority) -> Ticket:
        clean_title = _require_title(title)
        clean_priority = _require_priority(priority)
        ticket = Ticket(
            id=self._repository.next_id(),
            title=clean_title,
            priority=clean_priority,
            status=Status.OPEN,
            created_at=self._clock(),
        )
        self._repository.add(ticket)
        return ticket

    def get(self, ticket_id: int) -> Ticket:
        ticket = self._repository.get(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(f"Ticket {ticket_id} not found")
        return ticket

    def list_tickets(
        self,
        status: Status | None = None,
        priority: Priority | None = None,
    ) -> list[Ticket]:
        if status is not None:
            _require_status(status)
        if priority is not None:
            _require_priority(priority)
        tickets = self._repository.list_tickets()
        if status is not None:
            tickets = [ticket for ticket in tickets if ticket.status == status]
        if priority is not None:
            tickets = [ticket for ticket in tickets if ticket.priority == priority]
        return tickets

    def update_status(self, ticket_id: int, new_status: Status) -> Ticket:
        ticket = self.get(ticket_id)
        checked = _require_status(new_status)
        _require_transition(ticket.status, checked)
        ticket.status = checked
        self._repository.update(ticket)
        return ticket
