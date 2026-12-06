from sqlalchemy import select

from ticket_api.db import SessionLocal
from ticket_api.models import User, Ticket, Comment


def seed_data() -> None:
    db = SessionLocal()

    try:
        users = [
            ("Ravi", "ravi@example.com"),
            ("Priya", "priya@example.com"),
            ("Arjun", "arjun@example.com"),
        ]

        for name, email in users:
            existing = db.scalar(
                select(User).where(User.email == email)
            )
            if existing is None:
                db.add(User(name=name, email=email))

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
                db.add(
                    Ticket(
                        title=title,
                        description=description,
                        priority=priority,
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