# Ticket Management API

A REST API for managing users, support tickets, and ticket comments. Built using Python, FastAPI, SQLAlchemy, SQLite, and Alembic.

## 1. Features

- Create and retrieve users.
- Create, retrieve, update, and delete tickets.
- Assign tickets to users.
- Filter tickets by status, priority, assignee, and user.
- Paginate ticket results.
- Add and retrieve ticket comments.
- Validate ticket status transitions.
- Return errors using Problem Details format.
- Store data persistently using SQLite.

## 2. Technologies Used

- Python 3.12
- FastAPI
- SQLAlchemy
- SQLite
- Alembic
- Pydantic
- Pytest

## 3. Project Structure

```text
ticket_api/
├── main.py
├── db.py
├── models.py
├── schemas.py
├── errors.py
├── seed.py
├── openapi.yaml
├── README.md
├── alembic.ini
├── alembic/
│   ├── env.py
│   └── versions/
└── tests/
    └── test_api.py
```

## 4. Installation

Run these commands from the repository root:

```powershell
uv sync
```

## 5. Database Migration

Apply database migrations:

```powershell
uv run alembic -c ticket_api/alembic.ini upgrade head
```

Check the current migration:

```powershell
uv run alembic -c ticket_api/alembic.ini current
```

## 6. Insert Sample Data

Run:

```powershell
uv run python -m ticket_api.seed
```

This inserts sample users and tickets into the database.

## 7. Run the API

Start the development server:

```powershell
uv run uvicorn ticket_api.main:app --reload
```

Open Swagger UI:

http://127.0.0.1:8000/docs

OpenAPI JSON:

http://127.0.0.1:8000/openapi.json

## 8. API Endpoints

| Method | Endpoint | Description |
|---|---|---|
| POST | `/users` | Create a user |
| GET | `/users/{user_id}` | Retrieve a user |
| POST | `/tickets` | Create a ticket |
| GET | `/tickets` | List tickets with filters and pagination |
| GET | `/tickets/{ticket_id}` | Retrieve a ticket |
| PATCH | `/tickets/{ticket_id}` | Update a ticket |
| DELETE | `/tickets/{ticket_id}` | Delete a ticket |
| POST | `/tickets/{ticket_id}/comments` | Add a comment |
| GET | `/tickets/{ticket_id}/comments` | Retrieve ticket comments |

## 9. Ticket Status Transitions

Supported statuses:

- `open`
- `in_progress`
- `resolved`
- `closed`

Allowed transitions:

- Open → In Progress
- In Progress → Open or Resolved
- Resolved → Open or Closed
- Closed → No further transitions

## 10. Error Handling

The API uses Problem Details responses with the media type:

`application/problem+json`

Common HTTP status codes:

- `200` – Successful request
- `201` – Resource created
- `204` – Resource deleted
- `404` – Resource not found
- `409` – Conflict or invalid status transition
- `422` – Validation error
- `500` – Internal server error

## 11. Run Tests

Run Ticket API integration tests:

```powershell
uv run pytest ticket_api/tests/test_api.py -v
```

Run the complete project test suite:

```powershell
uv run pytest -q
```

## 12. Test Results

### Testing

Run the Ticket API integration tests:

```powershell
uv run pytest ticket_api/tests/test_api.py -v
```

**Result:** 10 tests passed.

Run the complete project test suite:

```powershell
uv run pytest -q
```

**Result:** 44 tests passed.

The tests cover:
- User creation and duplicate email validation.
- Ticket creation and retrieval.
- Ticket status transition validation.
- Ticket listing and pagination.
- Comment creation and retrieval.
- SQL injection input handling.
- Invalid input validation.
- Unknown user validation.
- Problem Details error responses.
---

**Project:** Ticket Management API  
**Purpose:** Learning and implementing backend REST API development, database migrations, validation, and integration testing.
