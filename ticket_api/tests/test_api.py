import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from ticket_api.db import Base, get_db
from ticket_api.main import app


@pytest.fixture
def client():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )

    TestingSessionLocal = sessionmaker(
        bind=engine,
        autoflush=False,
        autocommit=False,
    )

    Base.metadata.create_all(bind=engine)

    def override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db

    with TestClient(app) as test_client:
        yield test_client

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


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
    create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Employee issue",
            "description": "Testing agent access",
        },
    ).json()

    # Change the user's role to agent for testing
    from ticket_api.models import User
    from ticket_api.db import get_db

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    user = db.get(User, 1)
    user.role = "agent"
    db.commit()
    db.close()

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