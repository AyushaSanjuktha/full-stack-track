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


def test_create_user(client):
    response = client.post(
        "/users",
        json={"name": "Ayusha", "email": "ayusha@example.com"},
    )

    assert response.status_code == 201
    assert response.json()["name"] == "Ayusha"


def test_duplicate_email(client):
    create_user(client)

    response = client.post(
        "/users",
        json={"name": "Another User", "email": "ayusha@example.com"},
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
            "priority": "high",
            "user_id": user_id,
        },
    )

    assert response.status_code == 201
    assert response.json()["status"] == "open"
    assert response.json()["priority"] == "high"


def test_ticket_not_found(client):
    response = client.get("/tickets/999")

    assert response.status_code == 404


def test_invalid_ticket_status(client):
    user_id = create_user(client)

    ticket = client.post(
        "/tickets",
        json={
            "title": "Network issue",
            "description": "Wi-Fi is not working",
            "user_id": user_id,
        },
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
                "description": "Test issue",
                "user_id": user_id,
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
            "description": "Payment failed",
            "user_id": user_id,
        },
    ).json()

    response = client.post(
        f"/tickets/{ticket['id']}/comments",
        json={
            "user_id": user_id,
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
            "priority": "urgent",
            "user_id": user_id,
        },
    )

    assert response.status_code == 422
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )

def test_create_ticket_with_unknown_user(client):
    response = client.post(
        "/tickets",
        json={
            "title": "Test ticket",
            "description": "Testing foreign key validation",
            "user_id": 999,
        },
    )

    assert response.status_code == 404
    assert response.headers["content-type"].startswith(
        "application/problem+json"
    )