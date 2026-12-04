from ticket import Ticket, get_ticket, TicketNotFoundError
tickets = [
    Ticket(1, "Login issue"),
    Ticket(2, "Payment issue", "closed")
]

# Check existing ticket
ticket = get_ticket(tickets, 1)
assert ticket.title == "Login issue"

# Check missing ticket
try:
    get_ticket(tickets, 3)
    raise SystemExit("Expected TicketNotFoundError")
except TicketNotFoundError:
    pass

print("All ticket tests passed!")