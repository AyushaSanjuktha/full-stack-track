from datetime import datetime, timedelta, timezone
from typing import Any

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ticket_api import tool_calling
from ticket_api.db import Base
from ticket_api.models import Ticket, User
from ticket_api.tool_calling import TOOL_LIMIT_ANSWER, run_tool_calling


class FakeFunctionCall:
    def __init__(
        self,
        name: str,
        args: dict[str, Any] | None = None,
        id: str | None = None,
    ) -> None:
        self.name = name
        self.args = args or {}
        self.id = id


class FakePart:
    def __init__(
        self,
        function_call: FakeFunctionCall | None = None,
        text: str | None = None,
    ) -> None:
        self.function_call = function_call
        self.text = text


class FakeContent:
    def __init__(self, parts: list[FakePart]) -> None:
        self.parts = parts


class FakeCandidate:
    def __init__(self, content: FakeContent) -> None:
        self.content = content


class FakeResponse:
    def __init__(
        self,
        *,
        function_calls: list[FakeFunctionCall] | None = None,
        text: str = "",
    ) -> None:
        self.text = text
        self._parts = [
            FakePart(function_call=call) for call in (function_calls or [])
        ]
        self.candidates = (
            [FakeCandidate(FakeContent(self._parts))]
            if self._parts
            else []
        )

    @property
    def function_calls(self) -> list[FakeFunctionCall] | None:
        calls = [
            part.function_call
            for part in self._parts
            if part.function_call is not None
        ]
        return calls or None


class FakeClient:
    def __init__(self, outcomes: list[Any]) -> None:
        self.outcomes = list(outcomes)
        self.calls: list[dict[str, Any]] = []
        self.closed = False
        self.models = self

    def __enter__(self) -> "FakeClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        self.closed = True
        return False

    def generate_content(self, **kwargs: Any) -> Any:
        self.calls.append(kwargs)

        if not self.outcomes:
            raise AssertionError("FakeClient ran out of responses")

        outcome = self.outcomes.pop(0)
        if isinstance(outcome, BaseException):
            raise outcome
        return outcome


@pytest.fixture(autouse=True)
def gemini_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.delenv("GEMINI_TIMEOUT_MS", raising=False)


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


@pytest.fixture
def sample_data(db_session):
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    agent = User(
        name="Agent",
        email="agent@example.com",
        hashed_password="x",
        role="agent",
        is_active=True,
    )
    employee = User(
        name="Employee",
        email="employee@example.com",
        hashed_password="x",
        role="employee",
        is_active=True,
    )
    db_session.add_all([agent, employee])
    db_session.commit()
    db_session.refresh(agent)
    db_session.refresh(employee)

    ticket = Ticket(
        title="Printer jam",
        description="Paper is stuck in tray 2",
        status="open",
        priority="high",
        category="hardware",
        created_at=now,
        due_at=now + timedelta(hours=4),
        user_id=employee.id,
    )
    db_session.add(ticket)
    db_session.commit()
    db_session.refresh(ticket)

    return {"agent": agent, "employee": employee, "ticket": ticket}


def _patch_client(
    monkeypatch: pytest.MonkeyPatch,
    client: FakeClient,
) -> dict[str, Any]:
    captured: dict[str, Any] = {}

    def fake_create_client(api_key: str, timeout_ms: int) -> FakeClient:
        captured["api_key"] = api_key
        captured["timeout_ms"] = timeout_ms
        return client

    monkeypatch.setattr(tool_calling, "_create_client", fake_create_client)
    return captured


def test_run_tool_calling_executes_search_tickets(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("search_tickets", {"query": "printer"})
                ]
            ),
            FakeResponse(text="There is one matching ticket."),
        ]
    )
    captured = _patch_client(monkeypatch, client)

    result = run_tool_calling(
        "Find tickets about the printer",
        db_session,
        sample_data["agent"],
    )

    assert captured["api_key"] == "test-api-key"
    assert result.answer == "There is one matching ticket."
    assert result.iterations == 2
    assert result.tool_calls[0].name == "search_tickets"
    assert result.tool_calls[0].result["count"] == 1

    config = client.calls[0]["config"]
    declaration_names = {
        declaration.name
        for declaration in config.tools[0].function_declarations
    }
    assert declaration_names == {"search_tickets", "get_ticket"}

    sent_contents = client.calls[1]["contents"]
    function_response_content = sent_contents[-1]
    assert function_response_content.role == "user"
    function_response = function_response_content.parts[
        0
    ].function_response
    assert function_response.name == "search_tickets"
    assert function_response.response["count"] == 1


def test_run_tool_calling_executes_get_ticket(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    ticket = sample_data["ticket"]
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("get_ticket", {"ticket_id": ticket.id})
                ]
            ),
            FakeResponse(text=f"Ticket {ticket.id} is open."),
        ]
    )
    _patch_client(monkeypatch, client)

    result = run_tool_calling(
        f"What is the status of ticket {ticket.id}?",
        db_session,
        sample_data["employee"],
    )

    assert result.tool_calls[0].name == "get_ticket"
    assert result.tool_calls[0].result["ticket"]["id"] == ticket.id
    assert result.tool_calls[0].result["ticket"]["status"] == "open"
    assert result.answer == f"Ticket {ticket.id} is open."


def test_run_tool_calling_masks_pii_before_sending(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    client = FakeClient(
        [
            FakeResponse(text="I cannot look up personal contact details."),
        ]
    )
    _patch_client(monkeypatch, client)

    run_tool_calling(
        "Check ticket 1 for alice@example.com or +91 9876543210",
        db_session,
        sample_data["agent"],
    )

    first_contents = client.calls[0]["contents"]
    sent_text = first_contents[0].parts[0].text
    assert sent_text == "Check ticket 1 for [EMAIL] or [PHONE]"


def test_run_tool_calling_handles_unknown_tool(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("delete_ticket", {"ticket_id": 1})
                ]
            ),
            FakeResponse(text="I cannot delete tickets."),
        ]
    )
    _patch_client(monkeypatch, client)

    result = run_tool_calling(
        "Delete ticket 1",
        db_session,
        sample_data["agent"],
    )

    assert result.tool_calls[0].result == {
        "error": "Unknown tool: delete_ticket"
    }

    sent_contents = client.calls[1]["contents"]
    function_response = sent_contents[-1].parts[0].function_response
    assert function_response.response == {
        "error": "Unknown tool: delete_ticket"
    }


def test_run_tool_calling_handles_invalid_arguments(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("get_ticket", {"ticket_id": "abc"})
                ]
            ),
            FakeResponse(text="Please provide a numeric ticket ID."),
        ]
    )
    _patch_client(monkeypatch, client)

    result = run_tool_calling(
        "Look up ticket abc",
        db_session,
        sample_data["agent"],
    )

    assert "ticket_id must be an integer" in result.tool_calls[0].result[
        "error"
    ]
    assert result.answer == "Please provide a numeric ticket ID."


def test_run_tool_calling_hides_other_users_ticket_from_employee(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    other = User(
        name="Other",
        email="other@example.com",
        hashed_password="x",
        role="employee",
        is_active=True,
    )
    db_session.add(other)
    db_session.commit()
    db_session.refresh(other)

    ticket = sample_data["ticket"]
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("get_ticket", {"ticket_id": ticket.id})
                ]
            ),
            FakeResponse(text="That ticket was not found."),
        ]
    )
    _patch_client(monkeypatch, client)

    result = run_tool_calling(
        f"What is ticket {ticket.id}?",
        db_session,
        other,
    )

    assert result.tool_calls[0].result == {
        "error": f"Ticket {ticket.id} not found."
    }


def test_run_tool_calling_stops_at_iteration_limit(
    monkeypatch: pytest.MonkeyPatch,
    db_session,
    sample_data,
) -> None:
    client = FakeClient(
        [
            FakeResponse(
                function_calls=[
                    FakeFunctionCall("search_tickets", {"query": "printer"})
                ]
            )
            for _ in range(3)
        ]
    )
    _patch_client(monkeypatch, client)

    result = run_tool_calling(
        "Keep searching forever",
        db_session,
        sample_data["agent"],
        max_iterations=3,
    )

    assert result.iterations == 3
    assert len(result.tool_calls) == 3
    assert result.answer == TOOL_LIMIT_ANSWER
    assert len(client.calls) == 3


def test_run_tool_calling_requires_question(db_session, sample_data) -> None:
    with pytest.raises(ValueError, match="question must not be empty"):
        run_tool_calling("   ", db_session, sample_data["agent"])


def test_run_tool_calling_rejects_invalid_iteration_limit(
    db_session,
    sample_data,
) -> None:
    with pytest.raises(ValueError, match="max_iterations"):
        run_tool_calling(
            "Look up ticket 1",
            db_session,
            sample_data["agent"],
            max_iterations=0,
        )
