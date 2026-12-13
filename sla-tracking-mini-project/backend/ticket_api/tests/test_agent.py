"""Focused tests for the read-only OpenAI Agents SDK ticket agent.

These tests never invoke a real model. Tool calls are exercised through the
SDK's own ``FunctionTool.on_invoke_tool`` entry point against an in-memory
SQLite database, so argument validation, access rules, serialization, and PII
masking are all covered without a Groq/OpenAI API key.
"""

import asyncio
import json
import logging
import socket
import threading
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from typing import Any

import pytest
from agents import Agent, Runner
from agents.items import ToolCallItem, ToolCallOutputItem
from agents.mcp import MCPServerStdio
from agents.tool import FunctionTool
from agents.tool_context import ToolContext
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool

from ticket_api.agent import (
    AGENT_NAME,
    AGENT_TOOLS,
    MAX_TURNS,
    AgentContext,
    build_agent,
    build_groq_model,
    build_mcp_server_for_user,
    build_run_config,
    get_ticket,
    groq_api_key_configured,
    groq_model_name,
    search_tickets,
)
from ticket_api import main as main_module
from ticket_api import tools
from ticket_api.db import Base, get_db, get_sync_session_factory
from ticket_api.main import app
from ticket_api.models import Comment, Ticket, TicketAISuggestion, User


@pytest.fixture
def db_env(tmp_path):
    db_path = tmp_path / "test.db"
    sync_engine = create_engine(
        f"sqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
    )
    Base.metadata.create_all(bind=sync_engine)
    TestingSessionLocal = sessionmaker(
        bind=sync_engine,
        autoflush=False,
        autocommit=False,
    )

    async_engine = create_async_engine(
        f"sqlite+aiosqlite:///{db_path.as_posix()}",
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
    TestingAsyncSessionLocal = async_sessionmaker(
        bind=async_engine,
        autoflush=False,
    )

    try:
        yield SimpleNamespace(
            session_factory=TestingSessionLocal,
            async_session_factory=TestingAsyncSessionLocal,
        )
    finally:
        Base.metadata.drop_all(bind=sync_engine)
        sync_engine.dispose()
        asyncio.run(async_engine.dispose())


@pytest.fixture
def db_session(db_env):
    session = db_env.session_factory()

    try:
        yield session
    finally:
        session.close()


def _make_user(
    db_session: Session,
    email: str,
    role: str = "employee",
) -> User:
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
    db_session: Session,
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


def _invoke(
    tool: FunctionTool,
    db_session: Session,
    user: User,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    """Invoke a function tool through the SDK without a model or network."""
    payload = json.dumps(arguments)
    context = ToolContext(
        context=AgentContext(db=db_session, current_user=user),
        tool_name=tool.name,
        tool_call_id="test-call-1",
        tool_arguments=payload,
    )
    raw_result = asyncio.run(tool.on_invoke_tool(context, payload))

    assert isinstance(raw_result, str)
    return json.loads(raw_result)


@pytest.fixture
def client(db_env):
    async def override_get_db():
        async with db_env.async_session_factory() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_sync_session_factory] = (
        lambda: db_env.session_factory
    )

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()


TEST_PASSWORD = "Password@123"


def _register_and_login(
    client: TestClient,
    db_session: Session,
    email: str,
    role: str = "employee",
) -> tuple[dict[str, str], User]:
    response = client.post(
        "/users",
        json={"name": email, "email": email, "password": TEST_PASSWORD},
    )
    assert response.status_code == 201, response.text

    user = db_session.query(User).filter_by(email=email).one()

    if role != "employee":
        user.role = role
        db_session.commit()
        db_session.refresh(user)

    login = client.post(
        "/token",
        data={"username": email, "password": TEST_PASSWORD},
    )
    assert login.status_code == 200, login.text

    token = login.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}, user


def _mock_agent_success(
    monkeypatch: pytest.MonkeyPatch,
    draft: str = "Hello, here is a draft reply for review.",
    *,
    new_items: list[Any] | None = None,
) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def fake_run(agent, input, **kwargs):
        calls.append({"agent": agent, "input": input, "kwargs": kwargs})
        return SimpleNamespace(
            final_output=draft,
            new_items=[] if new_items is None else new_items,
        )

    monkeypatch.setattr(Runner, "run", fake_run)
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")
    return calls


def test_agent_builds_without_api_key(monkeypatch):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    agent = build_agent()

    assert isinstance(agent, Agent)
    assert agent.name == AGENT_NAME == "support-ticket-agent"
    assert agent.instructions
    assert agent.model.__class__.__name__ == "OpenAIChatCompletionsModel"
    assert agent.model.model == "openai/gpt-oss-120b"


def test_groq_model_configuration(monkeypatch):
    monkeypatch.setenv("GROQ_MODEL", "llama-3.3-70b-versatile")
    monkeypatch.setenv("GROQ_BASE_URL", "https://example.test/openai/v1")
    monkeypatch.setenv("GROQ_TIMEOUT_SECONDS", "12")
    monkeypatch.setenv("GROQ_API_KEY", "test-groq-key")

    model = build_groq_model()

    assert model.__class__.__name__ == "OpenAIChatCompletionsModel"
    assert model.model == "llama-3.3-70b-versatile"
    assert str(model._get_client().base_url).rstrip("/") == "https://example.test/openai/v1"
    assert groq_model_name() == "llama-3.3-70b-versatile"
    assert groq_api_key_configured() is True


def test_run_config_disables_tracing_and_bounds_turns():
    config = build_run_config()

    assert config.tracing_disabled is True
    assert MAX_TURNS == 5


def test_agent_registers_exactly_two_read_only_tools():
    agent = build_agent()

    assert len(agent.tools) == 2
    assert [tool.name for tool in agent.tools] == [
        "search_tickets",
        "get_ticket",
    ]
    assert all(isinstance(tool, FunctionTool) for tool in agent.tools)
    assert {tool.name for tool in AGENT_TOOLS} == {
        "search_tickets",
        "get_ticket",
    }

    write_words = ("create", "update", "delete", "comment", "send", "write")
    for tool in agent.tools:
        assert not any(word in tool.name.lower() for word in write_words)


def test_search_tool_returns_structured_results(db_session):
    alice = _make_user(db_session, "alice@example.com")
    printer = _make_ticket(
        db_session,
        alice,
        title="Printer jam",
        description="Paper is stuck in tray 2",
    )
    _make_ticket(
        db_session,
        alice,
        title="VPN down",
        description="Cannot reach the office network",
    )

    result = _invoke(search_tickets, db_session, alice, {"query": "printer"})

    assert result["count"] == 1
    assert result["limit"] == 10
    assert len(result["tickets"]) == 1

    ticket = result["tickets"][0]
    assert ticket["id"] == printer.id
    assert ticket["title"] == "Printer jam"
    assert {
        "id",
        "title",
        "description",
        "status",
        "priority",
        "category",
    } <= set(ticket)


def test_get_ticket_tool_returns_structured_ticket(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(
        db_session,
        alice,
        title="Laptop battery",
        description="Battery drains quickly",
        status="in_progress",
        priority="high",
        category="hardware",
    )

    result = _invoke(
        get_ticket,
        db_session,
        alice,
        {"ticket_id": ticket.id},
    )

    assert result["ticket"]["id"] == ticket.id
    assert result["ticket"]["title"] == "Laptop battery"
    assert result["ticket"]["status"] == "in_progress"
    assert result["ticket"]["priority"] == "high"


def test_tools_use_worker_thread_session_factory(db_env, monkeypatch):
    db = db_env.session_factory()
    try:
        alice = _make_user(db, "worker@example.com")
        alice_id = alice.id
        ticket = _make_ticket(db, alice, title="Worker thread ticket")
        ticket_id = ticket.id
        alice = db.get(User, alice_id)
        assert alice is not None
        db.expunge(alice)
    finally:
        db.close()

    main_thread = threading.get_ident()
    worker_threads: list[int] = []
    real_execute = tools.execute_tool_call

    def recording_execute(*args: Any, **kwargs: Any) -> dict[str, Any]:
        worker_threads.append(threading.get_ident())
        return real_execute(*args, **kwargs)

    monkeypatch.setattr(tools, "execute_tool_call", recording_execute)

    payload = json.dumps({"ticket_id": ticket_id})
    context = ToolContext(
        context=AgentContext(
            db=None,
            current_user=alice,
            session_factory=db_env.session_factory,
        ),
        tool_name="get_ticket",
        tool_call_id="worker-call-1",
        tool_arguments=payload,
    )

    result = json.loads(asyncio.run(get_ticket.on_invoke_tool(context, payload)))

    assert result["ticket"]["id"] == ticket_id
    assert worker_threads
    assert all(thread_id != main_thread for thread_id in worker_threads)


def test_employee_cannot_read_another_employees_ticket(db_session):
    alice = _make_user(db_session, "alice@example.com")
    bob = _make_user(db_session, "bob@example.com")
    agent_user = _make_user(db_session, "agent@example.com", role="agent")
    ticket = _make_ticket(db_session, alice, title="Private ticket")

    alice_result = _invoke(
        get_ticket,
        db_session,
        alice,
        {"ticket_id": ticket.id},
    )
    bob_result = _invoke(
        get_ticket,
        db_session,
        bob,
        {"ticket_id": ticket.id},
    )
    agent_result = _invoke(
        get_ticket,
        db_session,
        agent_user,
        {"ticket_id": ticket.id},
    )

    assert alice_result["ticket"]["id"] == ticket.id
    assert bob_result == {"error": f"Ticket {ticket.id} not found."}
    assert agent_result["ticket"]["id"] == ticket.id

    bob_search = _invoke(search_tickets, db_session, bob, {})
    agent_search = _invoke(search_tickets, db_session, agent_user, {})

    assert bob_search["count"] == 0
    assert bob_search["tickets"] == []
    assert agent_search["count"] == 1


def test_agent_tools_cannot_write_data(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(
        db_session,
        alice,
        title="Read only",
        description="No writes allowed",
    )
    before = (ticket.title, ticket.description, ticket.status, ticket.priority)

    _invoke(search_tickets, db_session, alice, {"query": "read"})
    _invoke(get_ticket, db_session, alice, {"ticket_id": ticket.id})

    comments = db_session.scalars(select(Comment)).all()
    assert comments == []

    db_session.expire_all()
    stored = db_session.get(Ticket, ticket.id)
    assert stored is not None
    assert (
        stored.title,
        stored.description,
        stored.status,
        stored.priority,
    ) == before


def test_tool_results_mask_pii(db_session):
    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(
        db_session,
        alice,
        title="Billing from jane.doe@example.com",
        description="Call +91 98765 43210 or +1 415 555 2671",
    )

    search_result = _invoke(search_tickets, db_session, alice, {})
    get_result = _invoke(
        get_ticket,
        db_session,
        alice,
        {"ticket_id": ticket.id},
    )

    for payload in (
        search_result["tickets"][0],
        get_result["ticket"],
    ):
        assert "[EMAIL]" in payload["title"]
        assert "[PHONE]" in payload["description"]
        assert "jane.doe@example.com" not in payload["title"]
        assert "98765" not in payload["description"]
        assert "415 555" not in payload["description"]


def test_invalid_arguments_return_structured_errors(db_session):
    alice = _make_user(db_session, "alice@example.com")
    _make_ticket(db_session, alice, title="Any ticket")

    bad_status = _invoke(
        search_tickets,
        db_session,
        alice,
        {"status": "urgent"},
    )
    bad_limit = _invoke(search_tickets, db_session, alice, {"limit": 0})
    bad_ticket_id = _invoke(get_ticket, db_session, alice, {"ticket_id": 0})

    assert "error" in bad_status
    assert "status must be one of" in bad_status["error"]
    assert "error" in bad_limit
    assert "limit must be between" in bad_limit["error"]
    assert "error" in bad_ticket_id
    assert "ticket_id must be a positive integer" in bad_ticket_id["error"]


def test_no_network_or_model_call_during_construction_or_tools(
    db_session,
    monkeypatch,
):
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    monkeypatch.delenv("GROQ_API_KEY", raising=False)

    def fail_call(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("model call attempted")

    real_connect = socket.socket.connect

    def guarded_connect(
        sock: socket.socket,
        address: Any,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        host = address[0] if isinstance(address, tuple) else None
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"network access attempted: {address!r}")
        real_connect(sock, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(Runner, "run", fail_call)
    monkeypatch.setattr(Runner, "run_sync", fail_call)

    alice = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, alice, title="Offline ticket")

    agent = build_agent()
    assert agent.name == "support-ticket-agent"
    assert [tool.name for tool in agent.tools] == [
        "search_tickets",
        "get_ticket",
    ]

    search_result = _invoke(search_tickets, db_session, alice, {})
    get_result = _invoke(
        get_ticket,
        db_session,
        alice,
        {"ticket_id": ticket.id},
    )

    assert search_result["count"] == 1
    assert get_result["ticket"]["id"] == ticket.id


# ---------------------------------------------------------------------------
# Draft endpoint
# ---------------------------------------------------------------------------


def test_draft_missing_groq_api_key_returns_503(
    client,
    db_session,
    monkeypatch,
):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Draft target")

    monkeypatch.delenv("GROQ_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    calls: list[Any] = []

    async def fail_run(*args: Any, **kwargs: Any) -> None:
        calls.append(args)
        raise AssertionError("Runner.run must not be called without a key")

    monkeypatch.setattr(Runner, "run", fail_run)

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={},
        headers=headers,
    )

    assert response.status_code == 503
    assert "GROQ_API_KEY" in response.json()["detail"]
    assert calls == []


def test_draft_success_returns_draft_without_writing(
    client,
    db_session,
    monkeypatch,
):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(
        db_session,
        user,
        title="Printer jam",
        description="Paper is stuck",
    )
    before = (ticket.title, ticket.description, ticket.status, ticket.priority)
    calls = _mock_agent_success(monkeypatch)

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={"instructions": "Keep it under 100 words."},
        headers=headers,
    )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "ticket_id": ticket.id,
        "draft": "Hello, here is a draft reply for review.",
        "agent": "support-ticket-agent",
    }

    assert len(calls) == 1
    assert calls[0]["agent"].name == "support-ticket-agent"
    assert calls[0]["agent"].model.__class__.__name__ == "OpenAIChatCompletionsModel"
    assert calls[0]["agent"].model.model == groq_model_name()
    assert "Keep it under 100 words." in calls[0]["input"]
    assert calls[0]["kwargs"]["max_turns"] == MAX_TURNS
    assert calls[0]["kwargs"]["run_config"].tracing_disabled is True

    assert db_session.scalars(select(Comment)).all() == []
    assert db_session.scalars(select(TicketAISuggestion)).all() == []

    db_session.expire_all()
    stored = db_session.get(Ticket, ticket.id)
    assert stored is not None
    assert (
        stored.title,
        stored.description,
        stored.status,
        stored.priority,
    ) == before


def test_main_logger_level_allows_info():
    assert logging.getLogger("ticket_api.main").level == logging.INFO


def test_draft_logs_tool_usage_without_sensitive_data(
    client,
    db_session,
    monkeypatch,
    caplog,
):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Printer jam")

    secret_argument = "SENSITIVE-ARG-user@example.com"
    secret_output = "SENSITIVE-OUTPUT-ticket-description"
    agent = build_agent()
    new_items = [
        ToolCallItem(
            agent=agent,
            raw_item={
                "type": "function_call",
                "name": "get_ticket",
                "call_id": "call-1",
                "arguments": f'{{"ticket_id": 1, "note": "{secret_argument}"}}',
            },
        ),
        ToolCallOutputItem(
            agent=agent,
            raw_item={
                "type": "function_call_output",
                "call_id": "call-1",
                "output": secret_output,
            },
            output={"description": secret_output},
        ),
        ToolCallItem(
            agent=agent,
            raw_item={
                "type": "function_call",
                "name": "search_tickets",
                "call_id": "call-2",
                "arguments": '{"query":"printer"}',
            },
        ),
        ToolCallOutputItem(
            agent=agent,
            raw_item={
                "type": "function_call_output",
                "call_id": "call-2",
                "output": secret_output,
            },
            output={"tickets": [{"description": secret_output}]},
        ),
    ]
    calls = _mock_agent_success(
        monkeypatch,
        draft="Safe draft for review.",
        new_items=new_items,
    )

    with caplog.at_level(logging.INFO, logger="ticket_api.main"):
        response = client.post(
            f"/tickets/{ticket.id}/agent-draft",
            json={},
            headers=headers,
        )

    assert response.status_code == 200, response.text
    assert response.json()["draft"] == "Safe draft for review."
    assert len(calls) == 1

    records = [
        record
        for record in caplog.records
        if "Agent draft tool usage:" in record.getMessage()
    ]
    assert len(records) == 1
    message = records[0].getMessage()

    assert f"ticket_id={ticket.id}" in message
    assert "tool_calls=2" in message
    assert "tool_outputs=2" in message
    assert "get_ticket" in message
    assert "search_tickets" in message

    assert secret_argument not in message
    assert secret_output not in message
    assert "SENSITIVE-" not in message
    assert "user@example.com" not in message


def test_employee_cannot_draft_for_another_employees_ticket(
    client,
    db_session,
    monkeypatch,
):
    _, alice = _register_and_login(client, db_session, "alice@example.com")
    bob_headers, _ = _register_and_login(
        client,
        db_session,
        "bob@example.com",
    )
    ticket = _make_ticket(db_session, alice, title="Alice private")
    calls = _mock_agent_success(monkeypatch)

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={},
        headers=bob_headers,
    )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )
    assert calls == []


def test_agent_can_draft_for_accessible_ticket(
    client,
    db_session,
    monkeypatch,
):
    _, alice = _register_and_login(client, db_session, "alice@example.com")
    agent_headers, _ = _register_and_login(
        client,
        db_session,
        "agent@example.com",
        role="agent",
    )
    ticket = _make_ticket(db_session, alice, title="Agent visible")
    calls = _mock_agent_success(monkeypatch)

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={},
        headers=agent_headers,
    )

    assert response.status_code == 200, response.text
    assert response.json()["ticket_id"] == ticket.id
    assert len(calls) == 1


def test_draft_requires_authentication(client, db_session):
    user = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, user, title="Needs auth")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={},
    )

    assert response.status_code == 401


def test_draft_invalid_ticket_ids(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    _make_ticket(db_session, user, title="Existing")

    missing = client.post(
        "/tickets/999999/agent-draft",
        json={},
        headers=headers,
    )
    malformed = client.post(
        "/tickets/not-a-number/agent-draft",
        json={},
        headers=headers,
    )

    assert missing.status_code == 404
    assert malformed.status_code == 422


def test_draft_rejects_identity_fields(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Identity check")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft",
        json={"ticket_id": ticket.id, "user_id": user.id},
        headers=headers,
    )

    assert response.status_code == 422


# ---------------------------------------------------------------------------
# Approval endpoint
# ---------------------------------------------------------------------------


def test_approval_missing_flag_returns_422(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Approval target")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "Approved reply"},
        headers=headers,
    )

    assert response.status_code == 422
    assert db_session.scalars(select(Comment)).all() == []


def test_approval_false_returns_422(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Approval target")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "Approved reply", "approved": False},
        headers=headers,
    )

    assert response.status_code == 422
    assert db_session.scalars(select(Comment)).all() == []


@pytest.mark.parametrize("body", ["", "   "])
def test_approval_blank_body_returns_422(client, db_session, body):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Approval target")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": body, "approved": True},
        headers=headers,
    )

    assert response.status_code == 422
    assert db_session.scalars(select(Comment)).all() == []


def test_valid_approval_creates_exactly_one_comment(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Approval target")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "  Approved reply text.  ", "approved": True},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    body = response.json()
    assert body["user_id"] == user.id
    assert body["body"] == "Approved reply text."

    comments = db_session.scalars(select(Comment)).all()
    assert len(comments) == 1
    assert comments[0].ticket_id == ticket.id
    assert comments[0].user_id == user.id
    assert comments[0].body == "Approved reply text."


def test_approval_does_not_call_agent(client, db_session, monkeypatch):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="No model")

    async def fail_run(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Runner.run must not be called during approval")

    monkeypatch.setattr(Runner, "run", fail_run)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "Approved reply", "approved": True},
        headers=headers,
    )

    assert response.status_code == 201, response.text
    assert len(db_session.scalars(select(Comment)).all()) == 1


def test_employee_cannot_approve_another_employees_ticket(
    client,
    db_session,
):
    _, alice = _register_and_login(client, db_session, "alice@example.com")
    bob_headers, _ = _register_and_login(
        client,
        db_session,
        "bob@example.com",
    )
    ticket = _make_ticket(db_session, alice, title="Alice private")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "Approved reply", "approved": True},
        headers=bob_headers,
    )

    assert response.status_code == 404
    assert db_session.scalars(select(Comment)).all() == []


def test_approval_requires_authentication(client, db_session):
    user = _make_user(db_session, "alice@example.com")
    ticket = _make_ticket(db_session, user, title="Needs auth")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={"body": "Approved reply", "approved": True},
    )

    assert response.status_code == 401


def test_approval_rejects_extra_fields(client, db_session):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )
    ticket = _make_ticket(db_session, user, title="Extra fields")

    response = client.post(
        f"/tickets/{ticket.id}/agent-draft/approve",
        json={
            "body": "Approved reply",
            "approved": True,
            "user_id": user.id,
        },
        headers=headers,
    )

    assert response.status_code == 422
    assert db_session.scalars(select(Comment)).all() == []


# ---------------------------------------------------------------------------
# /agent/question MCP assistant endpoint
# ---------------------------------------------------------------------------


def test_agent_question_binds_user_identity_limits_turns_and_logs_safely(
    client,
    db_session,
    monkeypatch,
    caplog,
):
    headers, user = _register_and_login(
        client,
        db_session,
        "alice@example.com",
    )

    real_connect = socket.socket.connect

    def guarded_connect(
        sock: socket.socket,
        address: Any,
        *args: Any,
        **kwargs: Any,
    ) -> None:
        host = address[0] if isinstance(address, tuple) else None
        if host not in ("127.0.0.1", "::1", "localhost"):
            raise AssertionError(f"network access attempted: {address!r}")
        real_connect(sock, address, *args, **kwargs)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)

    async def fake_aenter(self):
        return self

    async def fake_aexit(self, exc_type, exc, tb):
        return None

    monkeypatch.setattr(MCPServerStdio, "__aenter__", fake_aenter)
    monkeypatch.setattr(MCPServerStdio, "__aexit__", fake_aexit)

    secret_question = "SENSITIVE-QUESTION-Why is my VPN down?"
    secret_argument = "SENSITIVE-ARG-alice@example.com"
    secret_output = "SENSITIVE-TICKET-CONTENT-private-note"

    placeholder_agent = build_agent()
    new_items = [
        ToolCallItem(
            agent=placeholder_agent,
            raw_item={
                "type": "function_call",
                "name": "search_tickets",
                "call_id": "call-q1",
                "arguments": f'{{"query": "{secret_argument}"}}',
            },
        ),
        ToolCallOutputItem(
            agent=placeholder_agent,
            raw_item={
                "type": "function_call_output",
                "call_id": "call-q1",
                "output": secret_output,
            },
            output={"tickets": [{"description": secret_output}]},
        ),
        ToolCallItem(
            agent=placeholder_agent,
            raw_item={
                "type": "function_call",
                "name": "get_ticket",
                "call_id": "call-q2",
                "arguments": f'{{"ticket_id": 1, "secret": "{secret_argument}"}}',
            },
        ),
        ToolCallOutputItem(
            agent=placeholder_agent,
            raw_item={
                "type": "function_call_output",
                "call_id": "call-q2",
                "output": secret_output,
            },
            output={"ticket": {"description": secret_output}},
        ),
    ]
    calls = _mock_agent_success(
        monkeypatch,
        draft="Your VPN ticket is currently open.",
        new_items=new_items,
    )

    with caplog.at_level(logging.INFO, logger="ticket_api"):
        response = client.post(
            "/agent/question",
            json={"question": secret_question},
            headers=headers,
        )

    assert response.status_code == 200, response.text
    assert response.json() == {
        "answer": "Your VPN ticket is currently open.",
        "agent": "support-ticket-assistant",
    }

    assert len(calls) == 1
    call = calls[0]
    assert call["kwargs"]["max_turns"] == 5
    assert call["kwargs"]["run_config"].tracing_disabled is True

    assistant = call["agent"]
    assert len(assistant.mcp_servers) == 1
    mcp_server = assistant.mcp_servers[0]
    assert mcp_server.name == f"ticket-mcp:{user.id}"
    assert mcp_server.params.env["MCP_USER_EMAIL"] == "alice@example.com"
    assert mcp_server.params.env["MCP_MASK_PII"] == "1"

    log_messages = "\n".join(record.getMessage() for record in caplog.records)
    assert f"Agent tool usage: context=user_id={user.id}" in log_messages
    assert "tool_calls=2" in log_messages
    assert "tool_outputs=2" in log_messages
    assert "search_tickets" in log_messages
    assert "get_ticket" in log_messages

    for sensitive in (
        secret_question,
        secret_argument,
        secret_output,
        "SENSITIVE-",
        "alice@example.com",
    ):
        assert sensitive not in log_messages
