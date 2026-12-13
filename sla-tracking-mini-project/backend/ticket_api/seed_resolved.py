"""Idempotent synthetic seed data for the Day 17 Mini-Project 2 evaluation.

The script creates:

- three evaluation accounts (Employee A, Employee B, an agent), looked up by
  their synthetic email address;
- ten resolved knowledge-base tickets ``R1``-``R10``;
- ten open source tickets ``Q1``-``Q10`` used as the evaluation queries.

Run from ``sla-tracking-mini-project/backend``::

    $env:SEED_PASSWORD = "<synthetic-password>"
    uv run python -m ticket_api.seed_resolved

``JWT_SECRET_KEY`` must be set because the shared auth module is imported for
password hashing. Ticket data is matched by ``(title, user_id)`` and users by
``email``, so rerunning creates nothing new. Existing tickets are never
modified. All ticket text is synthetic and contains no real names, email
addresses, or phone numbers.

Ownership is deliberate:

- Employee B owns ``R1`` and source ticket ``Q1`` so the VPN relevance query
  runs against B's own resolved ticket;
- Employee A owns ``R2``-``R10`` and source tickets ``Q2``-``Q10``;
- the agent is the assignee on every seeded ticket and is used for the Q10
  visibility check (the agent must see Employee B's ``R1``).
"""

import os
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session

from ticket_api.auth import hash_password
from ticket_api.db import SessionLocal
from ticket_api.models import Ticket, User
from ticket_api.schemas import TicketCategory, TicketPriority, TicketStatus
from ticket_api.sla import build_ticket_sla_fields, utc_now


@dataclass(frozen=True)
class EvaluationUserSeed:
    """A synthetic evaluation account."""

    name: str
    email: str
    role: str


EMPLOYEE_A = EvaluationUserSeed(
    name="Evaluation Employee A",
    email="eval.employee.a@example.com",
    role="employee",
)
EMPLOYEE_B = EvaluationUserSeed(
    name="Evaluation Employee B",
    email="eval.employee.b@example.com",
    role="employee",
)
AGENT = EvaluationUserSeed(
    name="Evaluation Agent",
    email="eval.agent@example.com",
    role="agent",
)

SEED_USERS = (EMPLOYEE_A, EMPLOYEE_B, AGENT)


@dataclass(frozen=True)
class TicketSeed:
    """Synthetic ticket content plus its intended owner."""

    ref: str
    title: str
    description: str
    category: str
    priority: str
    owner_email: str


RESOLVED_TICKETS = (
    TicketSeed(
        ref="R1",
        title="VPN authentication failure after password reset",
        description=(
            "After a domain password reset, the VPN client rejected the new "
            "credentials on every attempt. Removing the saved VPN profile, "
            "restarting the client, and signing in with the new password "
            "restored access."
        ),
        category=TicketCategory.NETWORK.value,
        priority=TicketPriority.HIGH.value,
        owner_email=EMPLOYEE_B.email,
    ),
    TicketSeed(
        ref="R2",
        title="Office Wi-Fi drops every few minutes on laptop",
        description=(
            "A laptop repeatedly disconnected from the office wireless network "
            "every few minutes. Updating the wireless driver and forgetting "
            "then rejoining the office network stopped the disconnects."
        ),
        category=TicketCategory.NETWORK.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R3",
        title="Excel crashes when opening a large CSV export",
        description=(
            "Excel closed unexpectedly whenever a large CSV export was opened "
            "directly. Importing the file through the data import wizard "
            "instead of double-clicking it avoided the crash."
        ),
        category=TicketCategory.SOFTWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R4",
        title="Outlook not syncing after a Windows update",
        description=(
            "Mail stopped arriving in Outlook after a Windows update. "
            "Rebuilding the Outlook profile and resetting the offline cache "
            "restored normal synchronization."
        ),
        category=TicketCategory.SOFTWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R5",
        title="Laptop battery drains within one hour",
        description=(
            "A work laptop lost a full battery charge in under an hour. "
            "Battery diagnostics showed heavy wear, and replacing the battery "
            "restored normal runtime."
        ),
        category=TicketCategory.HARDWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R6",
        title="External monitor flickers with docking station",
        description=(
            "An external monitor flickered and lost signal while connected "
            "through a docking station. Replacing the dock cable and updating "
            "the dock firmware stabilized the display."
        ),
        category=TicketCategory.HARDWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R7",
        title="Cannot access shared finance folder after team change",
        description=(
            "After transferring to a new team, the shared finance folder "
            "returned access denied. The folder permissions were updated for "
            "the new team group and access was restored."
        ),
        category=TicketCategory.ACCESS.value,
        priority=TicketPriority.HIGH.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R8",
        title="Password reset link expires before use",
        description=(
            "The account password reset link expired before it could be "
            "opened. Requesting a fresh link and completing the reset "
            "immediately resolved the issue."
        ),
        category=TicketCategory.ACCESS.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R9",
        title="Incorrect leave balance after policy update",
        description=(
            "The HR portal showed an incorrect leave balance after the annual "
            "policy update. HR recalculated the entitlement and corrected the "
            "displayed balance."
        ),
        category=TicketCategory.HR.value,
        priority=TicketPriority.LOW.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="R10",
        title="Meeting room projector shows no signal",
        description=(
            "The meeting room projector displayed no signal when a laptop was "
            "connected. Replacing the HDMI cable and selecting the correct "
            "input source fixed the display."
        ),
        category=TicketCategory.FACILITIES.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
)

SOURCE_TICKETS = (
    TicketSeed(
        ref="Q1",
        title="VPN keeps asking for my password after I reset it",
        description=(
            "I changed my domain password this morning and now the VPN client "
            "asks for the password again on every connection attempt."
        ),
        category=TicketCategory.NETWORK.value,
        priority=TicketPriority.HIGH.value,
        owner_email=EMPLOYEE_B.email,
    ),
    TicketSeed(
        ref="Q2",
        title="Wi-Fi disconnects every few minutes",
        description=(
            "My work laptop drops off the office Wi-Fi every few minutes and "
            "I have to reconnect manually."
        ),
        category=TicketCategory.NETWORK.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q3",
        title="Excel freezes when I open a big CSV file",
        description=(
            "Opening a large CSV export in Excel makes the application hang "
            "and then close unexpectedly."
        ),
        category=TicketCategory.SOFTWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q4",
        title="Laptop battery only lasts about an hour",
        description=(
            "The battery on my work laptop goes from full to empty in under "
            "an hour even with light use."
        ),
        category=TicketCategory.HARDWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q5",
        title="Second monitor blinking when connected to the dock",
        description=(
            "My second monitor keeps flickering and going black while it is "
            "connected through the docking station."
        ),
        category=TicketCategory.HARDWARE.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q6",
        title="Finance shared folder says access denied",
        description=(
            "Since moving to a new team I cannot open the shared finance "
            "folder; it always says access denied."
        ),
        category=TicketCategory.ACCESS.value,
        priority=TicketPriority.HIGH.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q7",
        title="My leave balance is wrong after the policy change",
        description=(
            "The HR portal shows fewer leave days than I expected after the "
            "new leave policy was applied."
        ),
        category=TicketCategory.HR.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q8",
        title="Projector in the meeting room has no input",
        description=(
            "The projector in the main meeting room shows no signal whenever "
            "a laptop is connected."
        ),
        category=TicketCategory.FACILITIES.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q9",
        title="I cannot log in",
        description=(
            "My account will not let me sign in and I am not sure whether the "
            "problem is my password or my access."
        ),
        category=TicketCategory.ACCESS.value,
        priority=TicketPriority.MEDIUM.value,
        owner_email=EMPLOYEE_A.email,
    ),
    TicketSeed(
        ref="Q10",
        title="VPN password reset keeps looping",
        description=(
            "The VPN client sends me back to the password reset screen every "
            "time I try to sign in, so I cannot connect."
        ),
        category=TicketCategory.NETWORK.value,
        priority=TicketPriority.HIGH.value,
        owner_email=EMPLOYEE_A.email,
    ),
)


@dataclass
class SeedStats:
    """Result of one seed run."""

    users_created: int = 0
    tickets_created: int = 0
    tickets_skipped: int = 0
    resolved_ids: dict[str, int] = field(default_factory=dict)
    source_ids: dict[str, int] = field(default_factory=dict)


def _find_user(session: Session, email: str) -> User | None:
    return session.scalar(select(User).where(User.email == email))


def _resolve_users(
    session: Session,
    password: str | None,
    stats: SeedStats,
) -> dict[str, User]:
    """Return evaluation users, creating missing accounts when allowed."""
    users: dict[str, User] = {}

    for seed in SEED_USERS:
        user = _find_user(session, seed.email)

        if user is None:
            if not password:
                raise RuntimeError(
                    "SEED_PASSWORD must be set to create evaluation users."
                )

            user = User(
                name=seed.name,
                email=seed.email,
                hashed_password=hash_password(password),
                role=seed.role,
            )
            session.add(user)
            session.flush()
            stats.users_created += 1

        users[seed.email] = user

    return users


def _ticket_id(session: Session, title: str, owner_id: int) -> int | None:
    """Return an existing ticket id for the given title and owner."""
    return session.scalar(
        select(Ticket.id).where(
            Ticket.title == title,
            Ticket.user_id == owner_id,
        )
    )


def _create_tickets(
    session: Session,
    seeds: tuple[TicketSeed, ...],
    *,
    status: str,
    users: dict[str, User],
    agent: User,
    stats: SeedStats,
    ids: dict[str, int],
) -> None:
    for seed in seeds:
        owner = users[seed.owner_email]
        existing_id = _ticket_id(session, seed.title, owner.id)

        if existing_id is not None:
            ids[seed.ref] = existing_id
            stats.tickets_skipped += 1
            continue

        created_at, due_at = build_ticket_sla_fields(utc_now(), seed.priority)
        ticket = Ticket(
            title=seed.title,
            description=seed.description,
            status=status,
            priority=seed.priority,
            category=seed.category,
            created_at=created_at,
            due_at=due_at,
            user_id=owner.id,
            assignee_id=agent.id,
        )
        session.add(ticket)
        session.flush()

        if ticket.id is None:
            raise RuntimeError("ticket was not assigned an id")

        ids[seed.ref] = ticket.id
        stats.tickets_created += 1


def seed_resolved_data(password: str | None = None) -> SeedStats:
    """Insert the evaluation users and tickets, skipping existing rows."""
    if password is None:
        password = os.getenv("SEED_PASSWORD")

    stats = SeedStats()

    with SessionLocal() as session:
        users = _resolve_users(session, password, stats)
        agent = users[AGENT.email]

        _create_tickets(
            session,
            RESOLVED_TICKETS,
            status=TicketStatus.RESOLVED.value,
            users=users,
            agent=agent,
            stats=stats,
            ids=stats.resolved_ids,
        )
        _create_tickets(
            session,
            SOURCE_TICKETS,
            status=TicketStatus.OPEN.value,
            users=users,
            agent=agent,
            stats=stats,
            ids=stats.source_ids,
        )

        session.commit()

    return stats


def main() -> int:
    """Run the seed and print aggregate counts plus the ref-to-id map."""
    try:
        stats = seed_resolved_data()
    except RuntimeError as exc:
        print(f"Seed aborted: {exc}")
        return 2

    print(
        "users_created={users_created} tickets_created={tickets_created} "
        "tickets_skipped={tickets_skipped}".format(
            users_created=stats.users_created,
            tickets_created=stats.tickets_created,
            tickets_skipped=stats.tickets_skipped,
        )
    )
    print(
        "resolved: "
        + " ".join(
            f"{ref}={ticket_id}"
            for ref, ticket_id in stats.resolved_ids.items()
        )
    )
    print(
        "sources: "
        + " ".join(
            f"{ref}={ticket_id}"
            for ref, ticket_id in stats.source_ids.items()
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
