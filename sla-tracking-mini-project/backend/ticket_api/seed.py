
import os

from sqlalchemy import select

from ticket_api.auth import hash_password
from ticket_api.db import SessionLocal
from ticket_api.models import User, Ticket, Comment
from ticket_api.sla import build_ticket_sla_fields, utc_now


def seed_data() -> None:
    seed_password = os.getenv("SEED_PASSWORD")

    if not seed_password:
        raise RuntimeError("SEED_PASSWORD must be set")

    db = SessionLocal()

    try:
        users = [
            ("Ravi", "ravi@example.com", "employee"),
            ("Priya", "priya@example.com", "agent"),
            ("Arjun", "arjun@example.com", "employee"),
        ]

        for name, email, role in users:
            existing = db.scalar(
                select(User).where(User.email == email)
            )

            if existing is None:
                db.add(
                    User(
                        name=name,
                        email=email,
                        hashed_password=hash_password(seed_password),
                        role=role,
                    )
                )
            else:
                if not existing.hashed_password:
                    existing.hashed_password = hash_password(seed_password)

                existing.role = role

        db.commit()

        ravi = db.scalar(
            select(User).where(User.email == "ravi@example.com")
        )
        priya = db.scalar(
            select(User).where(User.email == "priya@example.com")
        )

        tickets = [
            ("Login issue", "Unable to log in", "high"),
            ("Network issue", "Wi-Fi is not working", "medium"),
            ("Payment issue", "Payment failed", "low"),
        ]

        for title, description, priority in tickets:
            existing = db.scalar(
                select(Ticket).where(Ticket.title == title)
            )

            if existing is None:
                created_at, due_at = build_ticket_sla_fields(
                    utc_now(),
                    priority,
                )
                db.add(
                    Ticket(
                        title=title,
                        description=description,
                        priority=priority,
                        created_at=created_at,
                        due_at=due_at,
                        status="open",
                        user_id=ravi.id,
                        assignee_id=priya.id,
                    )
                )

        db.commit()
        print("Sample data inserted successfully!")

    finally:
        db.close()


if __name__ == "__main__":
    seed_data()
