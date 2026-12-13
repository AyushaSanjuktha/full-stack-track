import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ticket_api.db import Base
from ticket_api.models import Ticket, User
from ticket_api.tools import (
    DEFAULT_SEARCH_LIMIT,
    MAX_SEARCH_LIMIT,
    TICKET_TOOLS,
    execute_tool_call,
    get_ticket,
    search_tickets,
)


@pytest.fixture
def db_session():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )
    session = TestingSessionLocal()

    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


def _make_user(db_session, email: str, role: str = "employee") -> User:
    user = User(
        name=email.split("@")[0],
        email=email,
        hashed_password="x",
        role=role,
        is_active=True,
    )
    db_session.add(user)
    db_session.commit()
    db_session.refresh(user)
    return user


def _make_ticket(
    db_session,
    owner: User,
    *,
    title: str,
    description: str = "Description",
    status: str = "open",
    priority: str = "medium",
    category: str = "other",
) -> Ticket:
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    ticket = Ticket(
        title=title,
        description=description,
        status=status,
        priority=priority,
        category=category,
        created_at=now,
        due_at=now + timedelta(hours=4),
        user_id=owner.id,
    )
    db_session.add(ticket)
    db_session.commit()
    db_session.refresh(ticket)
    return ticket


def test_tool_declarations_expose_search_and_get():
    declarations = TICKET_TOOLS[0].function_declarations

    assert {declaration.name for declaration in declarations} == {
        "search_tickets",
        "get_ticket",
    }


def test_search_tickets_matches_title_and_description(db_session):
    alice = _make_user(db_session, "alice@example.com")
    _make_ticket(
        db_session,
        alice,
        title="Printer jam",
        description="Paper is stuck in tray 2",
    )
    _make_ticket(
        db_session,
        alice,
        title="VPN down",
        description="Cannot reach the office printer",
    )
    _make_ticket(
        db_session,
        alice,
        title="Invoice question",
        description="Billing address is wrong",
    )

    result = search_tickets(db_session, alice, query="printer")

    assert result["count"] == 2
    assert {ticket["title"] for ticket in result["tickets"]} == {
        "Printer jam",
        "VPN down",
    }


def test_search_tickets_applies_status_priority_and_category(db_session):
    alice = _make_user(db_session, "alice@example.com")
    _make_ticket(
        db_session,
        alice,
        title="Network outage",
        description="No connectivity",
        status="open",
        priority="high",
        category="network",
    )
    _make_ticket(
        db_session,
        alice,
        title="Network question",
        description="How do I connect?",
        status="resolved",
        priority="low",
        category="network",
    )
    _make_ticket(
        db_session,
        alice,
        title="Printer issue",
        description="Toner is low",
        status="open",
        priority="high",
        category="hardware",
    )

    result = search_tickets(
        db_session,
        alice,
        status="open",
        priority="high",
        category="network",
    )

    assert result["count"] == 1
    assert result["tickets"][0]["title"] == "Network outage"


def test_search_tickets_respects_limit_and_default(db_session):
    alice = _make_user(db_session, "alice@example.com")
    for index in range(5):
        _make_ticket(db_session, alice, title=f"Ticket {index}")

    default_result = search_tickets(db_session, alice)
    limited_result = search_tickets(db_session, alice, limit=2)

    assert default_result["limit"] == DEFAULT_SEARCH_LIMIT
    assert default_result["count"] == 5
    assert limited_result["count"] == 2
    assert limited_result["limit"] == 2


def test_search_tickets_scopes_employees_but_not_agents(db_session):
    alice = _make_user(db_session, "alice@example.com", role="employee")
    bob = _make_user(db_session, "bob@example.com", role="employee")
    agent = _make_user(db_session, "agent@example.com", role="agent")
    _make_ticket(db_session, alice, title="Alice ticket")
    _make_ticket(db_session, bob, title="Bob ticket")

    alice_result = search_tickets(db_session, alice)
    agent_result = search_tickets(db_session, agent)

    assert alice_result["count"] == 1
    assert alice_result["tickets"][0]["title"] == "Alice ticket"
    assert agent_result["count"] == 2


def test_search_tickets_treats_like_wildcards_literally(db_session):
    alice = _make_user(db_session, "alice@example.com")
    _make_ticket(db_session, alice, title="CPU at 100%")
    _make_ticket(db_session, alice, title="Normal ticket")

    result = search_tickets(db_session, alice, query="%")

    assert result["count"] == 1
    assert result["tickets"][0]["title"] == "CPU at 100%"


def test_get_ticket_returns_owner_ticket(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, alice, title="Printer jam")

    result = get_ticket(db_session, alice, ticket_id=ticket.id)

    assert result["ticket"]["id"] == ticket.id
    assert result["ticket"]["title"] == "Printer jam"


def test_get_ticket_returns_error_for_missing_ticket(db_session):
    alice = _make_user(db_session, "alice@example.com")

    result = get_ticket(db_session, alice, ticket_id=9999)

    assert result == {"error": "Ticket 9999 not found."}


def test_get_ticket_hides_other_users_ticket_from_employee(db_session):
    alice = _make_user(db_session, "alice@example.com", role="employee")
    bob = _make_user(db_session, "bob@example.com", role="employee")
    agent = _make_user(db_session, "agent@example.com", role="agent")
    ticket = _make_ticket(db_session, alice, title="Alice ticket")

    employee_result = get_ticket(db_session, bob, ticket_id=ticket.id)
    agent_result = get_ticket(db_session, agent, ticket_id=ticket.id)

    assert employee_result == {"error": f"Ticket {ticket.id} not found."}
    assert agent_result["ticket"]["id"] == ticket.id


def test_execute_tool_call_runs_search_tickets(db_session):
    alice = _make_user(db_session, "alice@example.com")
    _make_ticket(db_session, alice, title="Printer jam")

    result = execute_tool_call(
        "search_tickets", {"query": "printer"}, db_session, alice
    )

    assert result["count"] == 1


def test_execute_tool_call_runs_get_ticket(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, alice, title="Printer jam")

    result = execute_tool_call(
        "get_ticket", {"ticket_id": ticket.id}, db_session, alice
    )

    assert result["ticket"]["id"] == ticket.id


def test_execute_tool_call_returns_error_for_unknown_tool(db_session):
    alice = _make_user(db_session, "alice@example.com")

    result = execute_tool_call("delete_ticket", {}, db_session, alice)

    assert result == {"error": "Unknown tool: delete_ticket"}


@pytest.mark.parametrize(
    ("name", "arguments", "message"),
    [
        ("search_tickets", {"status": "urgent"}, "status must be one of"),
        ("search_tickets", {"priority": "urgent"}, "priority must be one of"),
        ("search_tickets", {"category": "kitchen"}, "category must be one of"),
        ("search_tickets", {"limit": 0}, "limit must be between"),
        (
            "search_tickets",
            {"limit": MAX_SEARCH_LIMIT + 1},
            "limit must be between",
        ),
        ("search_tickets", {"query": 123}, "query must be a string"),
        ("search_tickets", {"ticket_id": 1}, "Unknown tool argument"),
        ("get_ticket", {}, "ticket_id is required"),
        ("get_ticket", {"ticket_id": "abc"}, "ticket_id must be an integer"),
        (
            "get_ticket",
            {"ticket_id": 0},
            "ticket_id must be a positive integer",
        ),
        ("get_ticket", {"ticket_id": 1, "extra": 2}, "Unknown tool argument"),
    ],
)
def test_execute_tool_call_reports_invalid_arguments(
    db_session,
    name: str,
    arguments: dict,
    message: str,
):
    alice = _make_user(db_session, "alice@example.com")

    result = execute_tool_call(name, arguments, db_session, alice)

    assert message in result["error"]


def test_tool_results_are_json_serializable(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, alice, title="Printer jam")

    search_result = execute_tool_call(
        "search_tickets", {"query": "printer"}, db_session, alice
    )
    get_result = execute_tool_call(
        "get_ticket", {"ticket_id": ticket.id}, db_session, alice
    )

    json.dumps(search_result)
    json.dumps(get_result)
