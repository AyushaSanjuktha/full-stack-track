from dataclasses import dataclass


@dataclass
class Ticket:
    id: int
    title: str
    status: str = "open"


class TicketNotFoundError(Exception):
    """Raised when a ticket is not found."""


def get_ticket(tickets: list[Ticket], ticket_id: int) -> Ticket:
    for ticket in tickets:
        if ticket.id == ticket_id:
            return ticket

    raise TicketNotFoundError(f"Ticket {ticket_id} not found")