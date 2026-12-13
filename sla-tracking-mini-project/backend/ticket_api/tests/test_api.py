import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import NullPool

from ticket_api import embeddings, llm, suggestions
from ticket_api.db import Base, get_db
from ticket_api.main import app
from ticket_api.models import (
    Ticket,
    TicketAISuggestion,
    TicketEmbedding,
    User,
)
from ticket_api.schemas import TicketCategory, TicketPriority, TicketSuggestion


@pytest.fixture
def client(tmp_path):
    db_path = tmp_path / "test.db"
    sync_url = f"sqlite:///{db_path.as_posix()}"
    async_url = f"sqlite+aiosqlite:///{db_path.as_posix()}"

    engine = create_engine(
        sync_url,
        connect_args={"check_same_thread": False},
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    async_engine = create_async_engine(
        async_url,
        connect_args={"check_same_thread": False},
        poolclass=NullPool,
    )
    TestingAsyncSessionLocal = async_sessionmaker(
        bind=async_engine,
        autoflush=False,
    )

    async def override_get_db():
        async with TestingAsyncSessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    app.state.testing_session_local = TestingSessionLocal

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    del app.state.testing_session_local
    Base.metadata.drop_all(bind=engine)
    engine.dispose()
    asyncio.run(async_engine.dispose())


def create_user(client):
    response = client.post(
        "/users",
        json={"name": "Ayusha", "email": "ayusha@example.com"},
    )
    return response.json()["id"]


def create_user(client):
    client.post(
        "/users",
        json={
            "name": "Ayusha",
            "email": "ayusha@example.com",
            "password": "Ayusha@123",
        },
    )

    login = client.post(
        "/token",
        data={
            "username": "ayusha@example.com",
            "password": "Ayusha@123",
        },
    )

    token = login.json()["access_token"]
    client.headers.update({"Authorization": f"Bearer {token}"})

    return 1


def _utc_naive_now() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _update_ticket(ticket_id: int, **values: object) -> None:
    with app.state.testing_session_local() as db:
        ticket = db.get(Ticket, ticket_id)
        for name, value in values.items():
            setattr(ticket, name, value)
        db.commit()


def _promote_to_agent(email: str) -> None:
    with app.state.testing_session_local() as db:
        user = db.query(User).filter_by(email=email).first()
        user.role = "agent"
        db.commit()


def _register_and_login(
    client: TestClient,
    email: str,
    password: str,
) -> None:
    client.post(
        "/users",
        json={"name": email, "email": email, "password": password},
    )
    login = client.post(
        "/token",
        data={"username": email, "password": password},
    )
    client.headers.update(
        {"Authorization": f"Bearer {login.json()['access_token']}"}
    )


def test_duplicate_email(client):
    create_user(client)

    response = client.post(
        "/users",
        json={"name": "Ayusha", "email": "ayusha@example.com", "password": "Ayusha@123",},
    )

    assert response.status_code == 409
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )


def test_create_ticket(client):
    user_id = create_user(client)

    response = client.post(
        "/tickets",
        json={
            "title": "Login issue",
            "description": "Unable to log in",
            "priority": "high"
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "open"
    assert response.json()["priority"] == "high"


def test_ticket_not_found(client):
    create_user(client)
    response = client.get("/tickets/999")
    assert response.status_code == 404


def test_invalid_ticket_status(client):
    user_id = create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Network issue",
            "description": "Wi-Fi is not working" },
    ).json()

    response = client.patch(
        f"/tickets/{ticket['id']}",
        json={"status": "closed"},
    )

    assert response.status_code == 409


def test_list_tickets(client):
    user_id = create_user(client)

    for number in range(3):
        client.post(
            "/tickets",
            json={
                "title": f"Issue {number}",
                "description": "Test issue"
            },
        )

    response = client.get("/tickets?limit=2&offset=0")

    assert response.status_code == 200
    assert response.json()["total"] == 3
    assert len(response.json()["items"]) == 2


def test_create_and_list_comments(client):
    user_id = create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Payment issue",
            "description": "Payment failed"
        },
    ).json()

    response = client.post(
        f"/tickets/{ticket['id']}/comments",
        json={
            "body": "I am checking this issue.",
        },
    )

    assert response.status_code == 201

    comments = client.get(
        f"/tickets/{ticket['id']}/comments"
    )

    assert comments.status_code == 200
    assert len(comments.json()) == 1
def test_sql_injection_input_is_treated_as_text(client):
    user_id = create_user(client)

    response = client.post(
        "/tickets",
        json={
            "title": "' OR 1=1 --",
            "description": "Testing SQL injection protection",
            "user_id": user_id,
        },
    )

    assert response.status_code == 201
    assert response.json()["title"] == "' OR 1=1 --"

def test_invalid_ticket_input(client):
    user_id = create_user(client)

    response = client.post(
        "/tickets",
        json={
            "title": "",
            "description": "Testing invalid input",
            "priority": "urgent"
        },
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )
def test_unauthorized_access(client):
    response = client.get("/tickets")

    assert response.status_code == 401
def test_employee_cannot_access_another_users_ticket(client):
    create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Private issue",
            "description": "This belongs to another user",
        },
    ).json()

    # Create another user
    client.headers.clear()

    client.post(
        "/users",
        json={
            "name": "Another User",
            "email": "another@example.com",
            "password": "Another@123",
        },
    )

    login = client.post(
        "/token",
        data={
            "username": "another@example.com",
            "password": "Another@123",
        },
    )

    client.headers.update({
        "Authorization": f"Bearer {login.json()['access_token']}"
    })

    response = client.get(f"/tickets/{ticket['id']}")

    assert response.status_code == 404
def test_employee_cannot_assign_ticket(client):
    create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Network issue",
            "description": "Wi-Fi is not working",
        },
    ).json()

    response = client.patch(
        f"/tickets/{ticket['id']}",
        json={"assignee_id": 1},
    )

    assert response.status_code == 403
    assert response.json()["detail"] == "Employees cannot assign tickets"


def test_agent_can_access_all_tickets(client):
    # Employee creates a ticket
    create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Employee issue",
            "description": "Testing agent access",
        },
    ).json()

    # Register a second user
    client.post(
        "/users",
        json={
            "name": "Agent",
            "email": "agent@example.com",
            "password": "AgentPass123",
        },
    )

    # Log in as the second user
    login_response = client.post(
        "/token",
        data={
            "username": "agent@example.com",
            "password": "AgentPass123",
        },
    )

    token = login_response.json()["access_token"]

    # Change the second user's role to agent in the test database
    with app.state.testing_session_local() as db:
        agent = db.get(User, 2)
        agent.role = "agent"
        db.commit()

    client.headers["Authorization"] = f"Bearer {token}"

    # Agent accesses the employee's ticket
    response = client.get(f"/tickets/{ticket['id']}")

    assert response.status_code == 200

def test_comment_uses_logged_in_user_id(client):
    user_id = create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Payment issue",
            "description": "Payment failed",
        },
    ).json()

    response = client.post(
        f"/tickets/{ticket['id']}/comments",
        json={
            "body": "I am checking this issue.",
        },
    )

    assert response.status_code == 201
    assert response.json()["user_id"] == user_id
def test_invalid_login_credentials(client):
    client.post(
        "/users",
        json={
            "name": "Test User",
            "email": "test@example.com",
            "password": "TestPass123",
        },
    )

    response = client.post(
        "/token",
        data={
            "username": "test@example.com",
            "password": "WrongPass123",
        },
    )

    assert response.status_code == 401
    assert response.json()["detail"] == "Incorrect email or password"
def test_jwt_token_contains_user_details(client):
    create_user(client)

    from ticket_api.auth import SECRET_KEY, ALGORITHM
    import jwt

    token = client.headers["Authorization"].replace("Bearer ", "")

    payload = jwt.decode(
        token,
        SECRET_KEY,
        algorithms=[ALGORITHM],
    )

    assert payload["sub"] == "1"
    assert payload["role"] == "employee"
    assert "exp" in payload
def test_ticket_description_too_long(client):
    create_user(client)

    response = client.post(
        "/tickets",
        json={
            "title": "Long description",
            "description": "A" * 5001,
        },
    )

    assert response.status_code == 422
def test_login_rate_limit(client):
    for attempt in range(6):
        response = client.post(
            "/token",
            data={
                "username": "limit-test@example.com",
                "password": "WrongPass123",
            },
        )

        if attempt < 5:
            assert response.status_code == 401
        else:
            assert response.status_code == 429
def test_inactive_user_cannot_login_or_access_tickets(client):
    create_user(client)

    with app.state.testing_session_local() as db:
        user = db.query(User).filter_by(email="ayusha@example.com").first()
        user.is_active = False
        db.commit()

    login = client.post(
        "/token",
        data={
            "username": "ayusha@example.com",
            "password": "Ayusha@123",
        },
    )
    assert login.status_code == 401

    response = client.get("/tickets")
    assert response.status_code == 401


def _create_ticket(
    client: TestClient,
    title: str = "SLA ticket",
    priority: str = "medium",
) -> dict:
    response = client.post(
        "/tickets",
        json={
            "title": title,
            "description": "SLA test ticket",
            "priority": priority,
        },
    )
    assert response.status_code == 201
    return response.json()


def test_creation_returns_sla_timestamps_for_every_priority(client):
    create_user(client)

    targets = {"high": 4, "medium": 24, "low": 72}

    for priority, hours in targets.items():
        payload = _create_ticket(client, priority=priority)
        created_at = datetime.fromisoformat(payload["created_at"])
        due_at = datetime.fromisoformat(payload["due_at"])

        assert created_at.utcoffset() == timedelta(0)
        assert due_at.utcoffset() == timedelta(0)
        assert due_at - created_at == timedelta(hours=hours)


def test_priority_change_recalculates_low_to_high(client):
    create_user(client)
    ticket = _create_ticket(client, priority="low")
    created_at = _utc_naive_now() - timedelta(hours=1)

    _update_ticket(
        ticket["id"],
        created_at=created_at,
        due_at=created_at + timedelta(hours=72),
    )

    response = client.patch(
        f"/tickets/{ticket['id']}",
        json={"priority": "high"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert datetime.fromisoformat(payload["created_at"]) == created_at.replace(
        tzinfo=timezone.utc
    )
    assert datetime.fromisoformat(payload["due_at"]) == (
        created_at + timedelta(hours=4)
    ).replace(tzinfo=timezone.utc)


def test_priority_change_recalculates_high_to_medium(client):
    create_user(client)
    ticket = _create_ticket(client, priority="high")
    created_at = _utc_naive_now() - timedelta(hours=1)

    _update_ticket(
        ticket["id"],
        created_at=created_at,
        due_at=created_at + timedelta(hours=4),
    )

    response = client.patch(
        f"/tickets/{ticket['id']}",
        json={"priority": "medium"},
    )

    assert response.status_code == 200
    assert datetime.fromisoformat(response.json()["due_at"]) == (
        created_at + timedelta(hours=24)
    ).replace(tzinfo=timezone.utc)


def test_old_ticket_can_become_immediately_overdue_after_priority_change(client):
    create_user(client)
    ticket = _create_ticket(client, priority="low")
    created_at = _utc_naive_now() - timedelta(hours=48)

    _update_ticket(
        ticket["id"],
        created_at=created_at,
        due_at=created_at + timedelta(hours=72),
    )

    response = client.patch(
        f"/tickets/{ticket['id']}",
        json={"priority": "high"},
    )

    assert response.status_code == 200

    overdue = client.get("/tickets?overdue=true")
    assert [item["id"] for item in overdue.json()["items"]] == [ticket["id"]]


def test_overdue_filter_excludes_resolved_tickets(client):
    create_user(client)
    now = _utc_naive_now()

    overdue_ticket = _create_ticket(client, title="Overdue")
    _update_ticket(
        overdue_ticket["id"],
        created_at=now - timedelta(hours=5),
        due_at=now - timedelta(hours=1),
    )

    future_ticket = _create_ticket(client, title="Future")
    _update_ticket(
        future_ticket["id"],
        created_at=now,
        due_at=now + timedelta(hours=4),
    )

    resolved_ticket = _create_ticket(client, title="Resolved overdue")
    _update_ticket(
        resolved_ticket["id"],
        status="resolved",
        created_at=now - timedelta(hours=5),
        due_at=now - timedelta(hours=1),
    )

    overdue = client.get("/tickets?overdue=true")
    assert [item["id"] for item in overdue.json()["items"]] == [
        overdue_ticket["id"]
    ]

    non_overdue = client.get("/tickets?overdue=false")
    assert {item["id"] for item in non_overdue.json()["items"]} == {
        future_ticket["id"],
        resolved_ticket["id"],
    }


def test_ticket_due_exactly_now_is_not_overdue(client, monkeypatch):
    create_user(client)
    frozen = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    naive_frozen = frozen.replace(tzinfo=None)
    monkeypatch.setattr("ticket_api.routers.tasks.utc_now", lambda: frozen)

    ticket = _create_ticket(client)
    _update_ticket(
        ticket["id"],
        created_at=naive_frozen - timedelta(hours=4),
        due_at=naive_frozen,
    )

    response = client.get("/tickets?overdue=true")
    assert response.json()["total"] == 0


def test_overdue_filter_combines_with_filters_and_total(client):
    create_user(client)
    now = _utc_naive_now()
    past = now - timedelta(hours=1)

    high_overdue = _create_ticket(client, title="High overdue", priority="high")
    _update_ticket(high_overdue["id"], due_at=past)

    medium_overdue = _create_ticket(
        client, title="Medium overdue", priority="medium"
    )
    _update_ticket(medium_overdue["id"], due_at=past)

    high_in_progress = _create_ticket(
        client, title="High in progress", priority="high"
    )
    _update_ticket(high_in_progress["id"], status="in_progress", due_at=past)

    high_future = _create_ticket(client, title="High future", priority="high")
    _update_ticket(high_future["id"], due_at=now + timedelta(hours=4))

    high_overdue_only = client.get("/tickets?overdue=true&priority=high")
    assert {item["id"] for item in high_overdue_only.json()["items"]} == {
        high_overdue["id"],
        high_in_progress["id"],
    }

    open_high_overdue = client.get(
        "/tickets?overdue=true&priority=high&status=open"
    )
    assert [item["id"] for item in open_high_overdue.json()["items"]] == [
        high_overdue["id"]
    ]

    paginated = client.get("/tickets?overdue=true&limit=1&offset=0")
    assert paginated.json()["total"] == 3
    assert len(paginated.json()["items"]) == 1


def test_overdue_filter_combines_with_assignee_id(client):
    create_user(client)
    _register_and_login(client, "agent-sla@example.com", "AgentPass123")
    _promote_to_agent("agent-sla@example.com")

    with app.state.testing_session_local() as db:
        agent = db.query(User).filter_by(email="agent-sla@example.com").first()
        agent_id = agent.id

    now = _utc_naive_now()
    assigned = _create_ticket(client, title="Assigned")
    _update_ticket(
        assigned["id"],
        assignee_id=agent_id,
        due_at=now - timedelta(hours=1),
    )
    unassigned = _create_ticket(client, title="Unassigned")
    _update_ticket(unassigned["id"], due_at=now - timedelta(hours=1))

    _register_and_login(client, "agent-sla@example.com", "AgentPass123")
    response = client.get(f"/tickets?overdue=true&assignee_id={agent_id}")

    assert [item["id"] for item in response.json()["items"]] == [
        assigned["id"]
    ]


def test_dashboard_counts_only_open_for_open_fields(client):
    create_user(client)
    _create_ticket(client, title="Open", priority="medium")

    in_progress = _create_ticket(client, title="In progress", priority="high")
    _update_ticket(in_progress["id"], status="in_progress")

    resolved = _create_ticket(client, title="Resolved", priority="high")
    _update_ticket(resolved["id"], status="resolved")

    response = client.get("/dashboard/sla")

    assert response.status_code == 200
    payload = response.json()
    assert payload["open_count"] == 1
    assert payload["open_by_priority"] == {"low": 0, "medium": 1, "high": 0}


def test_dashboard_scope_for_employee_and_agent(client):
    create_user(client)
    _create_ticket(client, title="Employee one ticket")

    _register_and_login(client, "employee-two@example.com", "Password123")
    _create_ticket(client, title="Employee two ticket")

    employee_dashboard = client.get("/dashboard/sla")
    assert employee_dashboard.json()["open_count"] == 1

    _promote_to_agent("employee-two@example.com")

    agent_dashboard = client.get("/dashboard/sla")
    assert agent_dashboard.json()["open_count"] == 2


def test_dashboard_due_soon_boundaries_are_inclusive(client, monkeypatch):
    create_user(client)
    frozen = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    naive_frozen = frozen.replace(tzinfo=None)
    monkeypatch.setattr("ticket_api.routers.tasks.utc_now", lambda: frozen)

    due_now = _create_ticket(client, title="Due now", priority="high")
    _update_ticket(
        due_now["id"],
        created_at=naive_frozen,
        due_at=naive_frozen,
    )

    due_in_four_hours = _create_ticket(
        client, title="Due in four hours", priority="high"
    )
    _update_ticket(
        due_in_four_hours["id"],
        status="in_progress",
        created_at=naive_frozen,
        due_at=naive_frozen + timedelta(hours=4),
    )

    closed_later = _create_ticket(client, title="Closed later", priority="high")
    _update_ticket(
        closed_later["id"],
        status="closed",
        created_at=naive_frozen,
        due_at=naive_frozen + timedelta(hours=5),
    )

    resolved_now = _create_ticket(
        client, title="Resolved now", priority="high"
    )
    _update_ticket(
        resolved_now["id"],
        status="resolved",
        created_at=naive_frozen,
        due_at=naive_frozen,
    )

    payload = client.get("/dashboard/sla").json()

    assert payload["open_count"] == 1
    assert payload["overdue_count"] == 0
    assert payload["due_soon_count"] == 2
    assert payload["open_by_priority"] == {"low": 0, "medium": 0, "high": 1}


def test_dashboard_excludes_resolved_and_closed_from_sla_counts(
    client, monkeypatch
):
    create_user(client)
    frozen = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)
    naive_frozen = frozen.replace(tzinfo=None)
    monkeypatch.setattr("ticket_api.routers.tasks.utc_now", lambda: frozen)

    resolved = _create_ticket(client, title="Resolved overdue")
    _update_ticket(
        resolved["id"],
        status="resolved",
        created_at=naive_frozen - timedelta(hours=5),
        due_at=naive_frozen - timedelta(hours=1),
    )

    closed = _create_ticket(client, title="Closed due soon")
    _update_ticket(
        closed["id"],
        status="closed",
        created_at=naive_frozen,
        due_at=naive_frozen,
    )

    payload = client.get("/dashboard/sla").json()

    assert payload["overdue_count"] == 0
    assert payload["due_soon_count"] == 0


def test_dashboard_requires_authentication(client):
    response = client.get("/dashboard/sla")
    assert response.status_code == 401


def _suggestion_rows() -> list[dict]:
    with app.state.testing_session_local() as db:
        rows = db.query(TicketAISuggestion).order_by(TicketAISuggestion.id).all()
        return [
            {
                "id": row.id,
                "ticket_id": row.ticket_id,
                "user_id": row.user_id,
                "suggested_category": row.suggested_category,
                "suggested_priority": row.suggested_priority,
                "suggested_reply": row.suggested_reply,
                "final_category": row.final_category,
                "final_priority": row.final_priority,
                "final_reply": row.final_reply,
                "category_accepted": row.category_accepted,
                "priority_accepted": row.priority_accepted,
                "reply_accepted": row.reply_accepted,
                "model": row.model,
                "prompt_tokens": row.prompt_tokens,
                "completion_tokens": row.completion_tokens,
                "total_tokens": row.total_tokens,
                "latency_ms": row.latency_ms,
                "prompt_version": row.prompt_version,
            }
            for row in rows
        ]


SUGGESTED_REPLY = "Thanks for reporting this. Our team is looking into it."


def _patch_suggestion(
    monkeypatch: pytest.MonkeyPatch,
    category: str,
    priority: str,
    suggested_reply: str = SUGGESTED_REPLY,
) -> None:
    def fake_suggest(
        _title: str,
        _description: str,
    ) -> suggestions.TriageResult:
        return suggestions.TriageResult(
            suggestion=TicketSuggestion(
                category=TicketCategory(category),
                priority=TicketPriority(priority),
                suggested_reply=suggested_reply,
            ),
            prompt_tokens=11,
            completion_tokens=7,
            total_tokens=18,
            latency_ms=123,
        )

    monkeypatch.setattr(
        "ticket_api.suggestions.suggest_ticket_with_metrics",
        fake_suggest,
    )
    monkeypatch.setattr(
        "ticket_api.suggestions.model_name",
        lambda: "gemini-test-model",
    )


def _create_suggestion(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    category: str = "network",
    priority: str = "high",
    suggested_reply: str = SUGGESTED_REPLY,
) -> dict:
    _patch_suggestion(monkeypatch, category, priority, suggested_reply)
    response = client.post(
        "/tickets/suggest",
        json={
            "title": "Wi-Fi outage",
            "description": "The whole floor cannot connect to Wi-Fi.",
        },
    )
    assert response.status_code == 200
    return response.json()


class _FakeGeminiResponse:
    def __init__(self, parsed: dict[str, str]) -> None:
        self.parsed = parsed
        self.text = None


class _FakeGeminiClient:
    def __init__(
        self,
        parsed: dict[str, str],
        calls: list[dict],
    ) -> None:
        self.parsed = parsed
        self.calls = calls
        self.models = self

    def __enter__(self) -> "_FakeGeminiClient":
        return self

    def __exit__(self, *_args: object) -> bool:
        return False

    def generate_content(self, **kwargs) -> _FakeGeminiResponse:
        self.calls.append(kwargs)
        return _FakeGeminiResponse(self.parsed)


def test_suggest_ticket_requires_authentication(client):
    response = client.post(
        "/tickets/suggest",
        json={"title": "Title", "description": "Description"},
    )

    assert response.status_code == 401


def test_suggest_ticket_persists_pending_row(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)

    body = _create_suggestion(client, monkeypatch)

    assert body["fallback"] is False
    assert body["category"] == "network"
    assert body["priority"] == "high"
    assert body["suggested_reply"] == SUGGESTED_REPLY
    assert body["model"] == "gemini-test-model"
    assert body["prompt_version"] == "triage_v1"
    assert body["prompt_tokens"] == 11
    assert body["completion_tokens"] == 7
    assert body["total_tokens"] == 18
    assert body["latency_ms"] == 123

    rows = _suggestion_rows()
    assert len(rows) == 1
    assert rows[0]["id"] == body["suggestion_id"]
    assert rows[0]["ticket_id"] is None
    assert rows[0]["suggested_category"] == "network"
    assert rows[0]["suggested_priority"] == "high"
    assert rows[0]["suggested_reply"] == SUGGESTED_REPLY
    assert rows[0]["final_category"] is None
    assert rows[0]["final_reply"] is None
    assert rows[0]["category_accepted"] is None
    assert rows[0]["reply_accepted"] is None
    assert rows[0]["prompt_tokens"] == 11
    assert rows[0]["completion_tokens"] == 7
    assert rows[0]["total_tokens"] == 18
    assert rows[0]["latency_ms"] == 123
    assert rows[0]["prompt_version"] == "triage_v1"


def test_suggest_ticket_masks_pii_and_keeps_original_ticket_content(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")
    calls: list[dict] = []
    fake_client = _FakeGeminiClient(
        {
            "category": "access",
            "priority": "high",
            "suggested_reply": (
                "Thanks for reaching out. We will help restore access."
            ),
        },
        calls,
    )
    monkeypatch.setattr(
        "ticket_api.suggestions._create_client",
        lambda _api_key, _timeout_ms: fake_client,
    )
    monkeypatch.setattr(
        "ticket_api.suggestions.model_name",
        lambda: "gemini-test-model",
    )
    title = "Cannot log in as ayusha@example.com"
    description = "Call 9876543210 or +1 415 555 2671."

    suggest_response = client.post(
        "/tickets/suggest",
        json={"title": title, "description": description},
    )

    assert suggest_response.status_code == 200
    suggestion = suggest_response.json()
    assert suggestion["prompt_version"] == "triage_v1"
    assert suggestion["prompt_tokens"] is None
    assert suggestion["completion_tokens"] is None
    assert suggestion["total_tokens"] is None
    assert isinstance(suggestion["latency_ms"], int)
    assert suggestion["latency_ms"] >= 0
    sent = calls[0]["contents"]
    assert "[EMAIL]" in sent
    assert sent.count("[PHONE]") == 2
    assert "ayusha@example.com" not in sent
    assert "9876543210" not in sent
    assert "+1 415 555 2671" not in sent

    ticket_response = client.post(
        "/tickets",
        json={
            "title": title,
            "description": description,
            "category": suggestion["category"],
            "priority": suggestion["priority"],
            "reply": suggestion["suggested_reply"],
            "suggestion_id": suggestion["suggestion_id"],
        },
    )

    assert ticket_response.status_code == 201
    ticket = ticket_response.json()
    assert ticket["title"] == title
    assert ticket["description"] == description

    with app.state.testing_session_local() as db:
        stored = db.get(Ticket, ticket["id"])
        assert stored.title == title
        assert stored.description == description


def test_suggest_ticket_rejects_blank_fields(client):
    create_user(client)

    response = client.post(
        "/tickets/suggest",
        json={"title": "   ", "description": "Description"},
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )


def test_suggest_ticket_maps_missing_config(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    response = client.post(
        "/tickets/suggest",
        json={"title": "Title", "description": "Description"},
    )

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]
    assert _suggestion_rows() == []


def _patch_suggestion_failure(
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
) -> None:
    def fail(
        *_args: object,
        **_kwargs: object,
    ) -> suggestions.TriageResult:
        raise error

    monkeypatch.setattr(
        "ticket_api.suggestions.suggest_ticket_with_metrics",
        fail,
    )
    monkeypatch.setattr(
        "ticket_api.suggestions.model_name",
        lambda: "gemini-test-model",
    )


def test_suggest_ticket_returns_manual_fallback_after_retry_exhaustion(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    _patch_suggestion_failure(
        monkeypatch,
        llm.LLMRateLimitError("Gemini rate limit reached."),
    )

    response = client.post(
        "/tickets/suggest",
        json={"title": "Title", "description": "Description"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["fallback"] is True
    assert "manually" in body["message"].lower()
    assert body["model"] == "gemini-test-model"
    assert body["prompt_version"] == "triage_v1"
    assert "suggestion_id" not in body
    assert "category" not in body
    assert "priority" not in body
    assert "suggested_reply" not in body
    assert _suggestion_rows() == []


def test_suggest_ticket_returns_fallback_for_invalid_structured_output(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    _patch_suggestion_failure(
        monkeypatch,
        suggestions.SuggestionError("Gemini returned invalid structured output."),
    )

    response = client.post(
        "/tickets/suggest",
        json={"title": "Title", "description": "Description"},
    )

    assert response.status_code == 200
    assert response.json()["fallback"] is True
    assert _suggestion_rows() == []


def test_create_ticket_manually_after_fallback(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    _patch_suggestion_failure(
        monkeypatch,
        llm.LLMTimeoutError("Gemini request timed out."),
    )
    fallback = client.post(
        "/tickets/suggest",
        json={"title": "Title", "description": "Description"},
    ).json()
    assert fallback["fallback"] is True

    response = client.post(
        "/tickets",
        json={
            "title": "Title",
            "description": "Description",
            "category": "facilities",
            "priority": "low",
            "reply": "A technician will check the meeting room.",
        },
    )

    assert response.status_code == 201
    ticket = response.json()
    assert ticket["category"] == "facilities"
    assert ticket["priority"] == "low"
    assert _suggestion_rows() == []


def test_create_ticket_accepts_ai_suggestion_and_logs_it(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    suggestion = _create_suggestion(client, monkeypatch, "network", "high")

    response = client.post(
        "/tickets",
        json={
            "title": "Wi-Fi outage",
            "description": "The whole floor cannot connect to Wi-Fi.",
            "category": "network",
            "priority": "high",
            "reply": SUGGESTED_REPLY,
            "suggestion_id": suggestion["suggestion_id"],
        },
    )

    assert response.status_code == 201
    ticket = response.json()
    assert ticket["category"] == "network"

    rows = _suggestion_rows()
    assert rows[0]["ticket_id"] == ticket["id"]
    assert rows[0]["final_category"] == "network"
    assert rows[0]["final_priority"] == "high"
    assert rows[0]["final_reply"] == SUGGESTED_REPLY
    assert rows[0]["category_accepted"] is True
    assert rows[0]["priority_accepted"] is True
    assert rows[0]["reply_accepted"] is True


def test_create_ticket_records_overridden_suggestion_values(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    suggestion = _create_suggestion(client, monkeypatch, "network", "high")

    edited_reply = (
        "Thanks for the details. Our software team will follow up with you "
        "directly."
    )
    response = client.post(
        "/tickets",
        json={
            "title": "Wi-Fi outage",
            "description": "The whole floor cannot connect to Wi-Fi.",
            "category": "software",
            "priority": "low",
            "reply": edited_reply,
            "suggestion_id": suggestion["suggestion_id"],
        },
    )

    assert response.status_code == 201

    rows = _suggestion_rows()
    assert rows[0]["final_category"] == "software"
    assert rows[0]["final_priority"] == "low"
    assert rows[0]["final_reply"] == edited_reply
    assert rows[0]["category_accepted"] is False
    assert rows[0]["priority_accepted"] is False
    assert rows[0]["reply_accepted"] is False


def test_create_ticket_with_suggestion_without_reply_leaves_reply_unset(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    suggestion = _create_suggestion(client, monkeypatch, "access", "medium")

    response = client.post(
        "/tickets",
        json={
            "title": "Access request",
            "description": "I need access to the shared drive.",
            "category": "access",
            "priority": "medium",
            "suggestion_id": suggestion["suggestion_id"],
        },
    )

    assert response.status_code == 201

    rows = _suggestion_rows()
    assert rows[0]["final_reply"] is None
    assert rows[0]["reply_accepted"] is None


def test_create_ticket_rejects_blank_reply(client):
    create_user(client)

    response = client.post(
        "/tickets",
        json={
            "title": "General request",
            "description": "No AI suggestion.",
            "reply": "   ",
        },
    )

    assert response.status_code == 422


def test_create_ticket_defaults_category_without_suggestion(
    client,
):
    create_user(client)

    response = client.post(
        "/tickets",
        json={"title": "General request", "description": "No AI suggestion."},
    )

    assert response.status_code == 201
    assert response.json()["category"] == "other"
    assert _suggestion_rows() == []


def test_create_ticket_rejects_reused_suggestion(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    suggestion = _create_suggestion(client, monkeypatch, "access", "medium")
    payload = {
        "title": "Access request",
        "description": "I need access to the shared drive.",
        "category": "access",
        "priority": "medium",
        "suggestion_id": suggestion["suggestion_id"],
    }

    first = client.post("/tickets", json=payload)
    second = client.post("/tickets", json=payload)

    assert first.status_code == 201
    assert second.status_code == 409


def test_create_ticket_rejects_another_users_suggestion(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    suggestion = _create_suggestion(client, monkeypatch, "finance", "low")

    client.headers.clear()
    _register_and_login(client, "other@example.com", "Other@123")

    response = client.post(
        "/tickets",
        json={
            "title": "Finance request",
            "description": "An invoice is missing.",
            "category": "finance",
            "priority": "low",
            "suggestion_id": suggestion["suggestion_id"],
        },
    )

    assert response.status_code == 404


def test_chat_requires_authentication(client):
    response = client.post(
        "/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 401


def test_chat_rejects_invalid_conversation(client):
    create_user(client)

    empty = client.post("/chat", json={"messages": []})
    wrong_role = client.post(
        "/chat",
        json={"messages": [{"role": "assistant", "content": "Hello"}]},
    )

    assert empty.status_code == 422
    assert wrong_role.status_code == 422


def test_chat_streams_sse_events(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")

    async def fake_stream(
        _contents: object,
        _system_instruction: str | None = None,
    ):
        yield "Hello"
        yield " world"

    monkeypatch.setattr(
        "ticket_api.streaming.stream_contents_async",
        fake_stream,
    )

    response = client.post(
        "/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    body = response.text
    assert body.count("event: delta") == 2
    assert 'data: {"text": "Hello"}' in body
    assert "event: done" in body


def test_chat_missing_config_returns_503(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    response = client.post(
        "/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 503


def test_chat_reports_midstream_error_event(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    monkeypatch.setenv("GEMINI_API_KEY", "test-api-key")

    async def fake_stream(
        _contents: object,
        _system_instruction: str | None = None,
    ):
        yield "partial"
        raise llm.LLMRateLimitError("Gemini rate limit reached.")

    monkeypatch.setattr(
        "ticket_api.streaming.stream_contents_async",
        fake_stream,
    )

    response = client.post(
        "/chat",
        json={"messages": [{"role": "user", "content": "Hello"}]},
    )

    assert response.status_code == 200
    assert "event: error" in response.text
    assert "rate limit" in response.text


def test_delete_ticket(client):
    create_user(client)
    ticket = _create_ticket(client, title="Ticket to delete")

    response = client.delete(f"/tickets/{ticket['id']}")

    assert response.status_code == 204
    assert response.content == b""
    assert client.get(f"/tickets/{ticket['id']}").status_code == 404


def test_employee_cannot_delete_another_users_ticket(client):
    create_user(client)
    ticket = _create_ticket(client, title="Private ticket")

    _register_and_login(client, "other@example.com", "Other@123")

    response = client.delete(f"/tickets/{ticket['id']}")

    assert response.status_code == 404


@pytest.mark.parametrize(
    "authorization",
    [
        "Bearer not-a-valid-jwt",
        "Bearer ",
        "Basic dXNlcjpwYXNz",
    ],
    ids=["malformed-jwt", "missing-token", "wrong-scheme"],
)
def test_requests_with_invalid_authentication_are_rejected(
    client,
    authorization: str,
):
    response = client.get(
        "/tickets",
        headers={"Authorization": authorization},
    )

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("payload", "case"),
    [
        ({"description": "Missing title"}, "missing-title"),
        ({"title": "Missing description"}, "missing-description"),
        (
            {"title": "Valid", "description": "Valid", "priority": "urgent"},
            "invalid-priority",
        ),
        (
            {"title": "Valid", "description": "Valid", "category": "unknown"},
            "invalid-category",
        ),
        (
            {"title": "A" * 201, "description": "Valid"},
            "title-too-long",
        ),
    ],
)
def test_create_ticket_validation_errors(client, payload, case):
    create_user(client)

    response = client.post("/tickets", json=payload)

    assert response.status_code == 422, case
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )


# --- Similar resolved-ticket search -----------------------------------------


def _create_resolved_ticket(
    client: TestClient,
    title: str,
    description: str = "Resolved test ticket",
    *,
    status: str = "resolved",
    category: str = "other",
    priority: str = "medium",
) -> dict:
    response = client.post(
        "/tickets",
        json={
            "title": title,
            "description": description,
            "category": category,
            "priority": priority,
        },
    )
    assert response.status_code == 201
    ticket = response.json()
    _update_ticket(
        ticket["id"],
        status=status,
        category=category,
        priority=priority,
    )
    ticket["status"] = status
    ticket["category"] = category
    ticket["priority"] = priority
    return ticket


def _similarity_vector(text: str) -> list[float]:
    lowered = text.lower()

    if "vpn" in lowered:
        return [1.0, 0.0, 0.0]

    if "wifi" in lowered:
        return [0.8, 0.2, 0.0]

    if "printer" in lowered:
        return [0.0, 1.0, 0.0]

    return [0.0, 0.0, 1.0]


def _patch_similar_embeddings(
    monkeypatch: pytest.MonkeyPatch,
    *,
    error: BaseException | None = None,
) -> list[dict]:
    calls: list[dict] = []

    async def fake_embed(
        texts: list[str],
        *,
        model: str | None = None,
        dimensions: int | None = None,
    ) -> list[list[float]]:
        calls.append(
            {
                "texts": list(texts),
                "model": model,
                "dimensions": dimensions,
            }
        )

        if error is not None:
            raise error

        return [_similarity_vector(text) for text in texts]

    monkeypatch.setattr(
        "ticket_api.embeddings.embed_texts_async",
        fake_embed,
    )
    monkeypatch.setenv("GEMINI_EMBEDDING_DIMENSIONS", "3")
    return calls


def _embedding_ticket_ids() -> set[int]:
    with app.state.testing_session_local() as db:
        rows = db.query(TicketEmbedding).all()
        return {row.ticket_id for row in rows}


def _embedding_model(ticket_id: int) -> str | None:
    with app.state.testing_session_local() as db:
        row = (
            db.query(TicketEmbedding)
            .filter(TicketEmbedding.ticket_id == ticket_id)
            .one_or_none()
        )
        return None if row is None else row.model


def test_similar_requires_authentication(client):
    response = client.get("/tickets/1/similar")

    assert response.status_code == 401


def test_similar_unknown_ticket_returns_404(client):
    create_user(client)

    response = client.get("/tickets/9999/similar")

    assert response.status_code == 404


def test_similar_employee_cannot_use_another_users_source_ticket(client):
    create_user(client)
    ticket = _create_resolved_ticket(client, "VPN issue", status="open")

    _register_and_login(client, "other@example.com", "Other@123")

    response = client.get(f"/tickets/{ticket['id']}/similar")

    assert response.status_code == 404


def test_similar_happy_path_orders_and_returns_expected_fields(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    first = _create_resolved_ticket(
        client,
        "VPN authentication failure",
        category="network",
        priority="high",
    )
    second = _create_resolved_ticket(
        client,
        "VPN client rejects saved credentials",
        category="network",
    )
    third = _create_resolved_ticket(
        client,
        "WiFi drops every few minutes",
        category="network",
    )
    fourth = _create_resolved_ticket(
        client,
        "Printer shows offline",
        category="hardware",
    )
    calls = _patch_similar_embeddings(monkeypatch)

    response = client.get(f"/tickets/{source['id']}/similar?limit=3")

    assert response.status_code == 200
    body = response.json()
    assert body["ticket_id"] == source["id"]
    assert body["model"] == embeddings.DEFAULT_EMBEDDING_MODEL
    assert body["dimensions"] == 3
    assert body["limit"] == 3
    assert [item["id"] for item in body["items"]] == [
        second["id"],
        first["id"],
        third["id"],
    ]

    top = body["items"][0]
    assert top["title"] == "VPN client rejects saved credentials"
    assert top["status"] == "resolved"
    assert top["category"] == "network"
    assert top["priority"] == "medium"
    assert top["similarity"] == 1.0
    assert body["items"][2]["similarity"] == round(
        0.8 / (0.68 ** 0.5),
        4,
    )
    assert fourth["id"] not in [item["id"] for item in body["items"]]
    assert len(calls) == 1


def test_similar_excludes_source_and_non_resolved_tickets(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue")
    resolved = _create_resolved_ticket(client, "VPN password reset")
    open_ticket = _create_resolved_ticket(client, "VPN open", status="open")
    in_progress = _create_resolved_ticket(
        client,
        "VPN in progress",
        status="in_progress",
    )
    closed = _create_resolved_ticket(client, "VPN closed", status="closed")
    _patch_similar_embeddings(monkeypatch)

    response = client.get(f"/tickets/{source['id']}/similar?limit=10")

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert resolved["id"] in ids
    assert source["id"] not in ids
    assert open_ticket["id"] not in ids
    assert in_progress["id"] not in ids
    assert closed["id"] not in ids


def test_similar_employee_visibility_isolation(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    employee_token = client.headers["Authorization"]
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    own_resolved = _create_resolved_ticket(client, "VPN own resolution")

    _register_and_login(client, "other@example.com", "Other@123")
    other_resolved = _create_resolved_ticket(
        client,
        "VPN other resolution",
    )
    client.headers["Authorization"] = employee_token
    _patch_similar_embeddings(monkeypatch)

    response = client.get(f"/tickets/{source['id']}/similar?limit=10")

    assert response.status_code == 200
    ids = [item["id"] for item in response.json()["items"]]
    assert own_resolved["id"] in ids
    assert other_resolved["id"] not in ids


def test_similar_agent_sees_all_users_resolved_tickets(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    employee_token = client.headers["Authorization"]
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    own_resolved = _create_resolved_ticket(client, "VPN own resolution")

    _register_and_login(client, "other@example.com", "Other@123")
    other_resolved = _create_resolved_ticket(
        client,
        "VPN other resolution",
    )
    client.headers["Authorization"] = employee_token
    _patch_similar_embeddings(monkeypatch)

    employee_response = client.get(
        f"/tickets/{source['id']}/similar?limit=10"
    )
    assert employee_response.status_code == 200
    employee_ids = [
        item["id"] for item in employee_response.json()["items"]
    ]
    assert own_resolved["id"] in employee_ids
    assert other_resolved["id"] not in employee_ids

    _promote_to_agent("ayusha@example.com")
    agent_response = client.get(f"/tickets/{source['id']}/similar?limit=10")

    assert agent_response.status_code == 200
    agent_ids = [item["id"] for item in agent_response.json()["items"]]
    assert own_resolved["id"] in agent_ids
    assert other_resolved["id"] in agent_ids


def test_similar_empty_resolved_collection_skips_gemini(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    _create_resolved_ticket(client, "VPN still open", status="open")
    _create_resolved_ticket(client, "VPN in progress", status="in_progress")
    calls = _patch_similar_embeddings(monkeypatch)

    response = client.get(f"/tickets/{source['id']}/similar")

    assert response.status_code == 200
    body = response.json()
    assert body["items"] == []
    assert body["ticket_id"] == source["id"]
    assert calls == []


@pytest.mark.parametrize("limit", ["0", "11", "not-a-number"])
def test_similar_rejects_invalid_limit(client, limit: str):
    create_user(client)
    ticket = _create_resolved_ticket(client, "VPN issue", status="open")

    response = client.get(f"/tickets/{ticket['id']}/similar?limit={limit}")

    assert response.status_code == 422


@pytest.mark.parametrize("limit", ["1", "3", "10"])
def test_similar_accepts_valid_limit(client, limit: str, monkeypatch):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    _create_resolved_ticket(client, "VPN resolution")
    _patch_similar_embeddings(monkeypatch)

    response = client.get(f"/tickets/{source['id']}/similar?limit={limit}")

    assert response.status_code == 200
    assert response.json()["limit"] == int(limit)


def test_similar_reuses_cached_embeddings(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    candidate = _create_resolved_ticket(client, "VPN resolution")
    calls = _patch_similar_embeddings(monkeypatch)

    first = client.get(f"/tickets/{source['id']}/similar")
    second = client.get(f"/tickets/{source['id']}/similar")

    assert first.status_code == 200
    assert second.status_code == 200
    assert len(calls) == 1
    assert _embedding_ticket_ids() == {source["id"], candidate["id"]}


def test_similar_refreshes_stale_embeddings(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    candidate = _create_resolved_ticket(client, "VPN resolution")
    calls = _patch_similar_embeddings(monkeypatch)

    first = client.get(f"/tickets/{source['id']}/similar")
    assert first.status_code == 200

    with app.state.testing_session_local() as db:
        row = (
            db.query(TicketEmbedding)
            .filter(TicketEmbedding.ticket_id == candidate["id"])
            .one()
        )
        row.model = "old-embedding-model"
        db.commit()

    second = client.get(f"/tickets/{source['id']}/similar")

    assert second.status_code == 200
    assert len(calls) == 2
    assert _embedding_model(candidate["id"]) == (
        embeddings.DEFAULT_EMBEDDING_MODEL
    )


def test_similar_missing_api_key_returns_503(
    client,
    monkeypatch: pytest.MonkeyPatch,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    _create_resolved_ticket(client, "VPN resolution")
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)

    response = client.get(f"/tickets/{source['id']}/similar")

    assert response.status_code == 503
    assert "GEMINI_API_KEY" in response.json()["detail"]


@pytest.mark.parametrize(
    ("error", "status_code"),
    [
        (llm.LLMConfigError("GEMINI_API_KEY is not set."), 503),
        (llm.LLMRateLimitError("Gemini rate limit reached."), 429),
        (llm.LLMTimeoutError("Gemini request timed out."), 504),
        (llm.LLMAPIError("Gemini API request failed."), 502),
    ],
    ids=["config", "rate-limit", "timeout", "api-error"],
)
def test_similar_maps_gemini_failures_to_http(
    client,
    monkeypatch: pytest.MonkeyPatch,
    error: BaseException,
    status_code: int,
):
    create_user(client)
    source = _create_resolved_ticket(client, "VPN issue", status="open")
    _create_resolved_ticket(client, "VPN resolution")
    _patch_similar_embeddings(monkeypatch, error=error)

    response = client.get(f"/tickets/{source['id']}/similar")

    assert response.status_code == status_code
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )