class TicketError(Exception):
    """Base error for the ticket domain."""


class TicketNotFoundError(TicketError):
    """Raised when a ticket id does not exist."""


class InvalidTransitionError(TicketError):
    """Raised when a status change is not allowed."""


class InvalidTicketError(TicketError):
    """Raised when ticket input fails validation."""
