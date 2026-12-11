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
    from ticket_api.models import User
    from ticket_api.db import get_db

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    agent = db.get(User, 2)
    agent.role = "agent"
    db.commit()
    db_generator.close()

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

    from ticket_api.models import User

    db_generator = app.dependency_overrides[get_db]()
    db = next(db_generator)

    user = db.query(User).filter_by(email="ayusha@example.com").first()
    user.is_active = False
    db.commit()
    db_generator.close()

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