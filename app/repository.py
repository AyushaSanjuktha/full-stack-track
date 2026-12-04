from typing import Protocol

from app.models import Ticket


class TicketRepository(Protocol):
    def add(self, ticket: Ticket) -> None: ...

    def get(self, ticket_id: int) -> Ticket | None: ...

    def list_tickets(self) -> list[Ticket]: ...

    def update(self, ticket: Ticket) -> None: ...

    def next_id(self) -> int: ...


class InMemoryTicketRepository:
    def __init__(self) -> None:
        self._tickets: dict[int, Ticket] = {}
        self._next_id: int = 1

    def add(self, ticket: Ticket) -> None:
        self._tickets[ticket.id] = ticket

    def get(self, ticket_id: int) -> Ticket | None:
        return self._tickets.get(ticket_id)

    def list_tickets(self) -> list[Ticket]:
        return [self._tickets[ticket_id] for ticket_id in sorted(self._tickets)]

    def update(self, ticket: Ticket) -> None:
        self._tickets[ticket.id] = ticket

    def next_id(self) -> int:
        ticket_id = self._next_id
        self._next_id += 1
        return ticket_id
