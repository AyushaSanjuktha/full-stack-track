"""Unit tests for the pure SLA policy helpers."""

from datetime import datetime, timedelta, timezone

import pytest

from ticket_api.sla import (
    build_ticket_sla_fields,
    calculate_due_at,
    is_due_soon,
    is_overdue,
    to_aware_utc,
    to_naive_utc,
    utc_now,
)

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=timezone.utc)
PRIORITY_HOURS = [
    ("high", 4),
    ("medium", 24),
    ("low", 72),
]
ACTIVE_STATUSES = ["open", "in_progress"]
INACTIVE_STATUSES = ["resolved", "closed"]


def test_utc_now_returns_timezone_aware_utc() -> None:
    now = utc_now()

    assert now.tzinfo is not None
    assert now.utcoffset() == timedelta(0)


@pytest.mark.parametrize(("priority", "hours"), PRIORITY_HOURS)
def test_calculate_due_at_uses_priority_target(
    priority: str,
    hours: int,
) -> None:
    assert calculate_due_at(NOW, priority) == NOW + timedelta(hours=hours)


def test_recalculation_uses_the_original_created_at() -> None:
    original_created_at = NOW - timedelta(days=7)
    priority_change_time = NOW

    due_at = calculate_due_at(original_created_at, "high")

    assert due_at == original_created_at + timedelta(hours=4)
    assert due_at != priority_change_time + timedelta(hours=4)


def test_naive_created_at_is_treated_as_utc() -> None:
    naive_created_at = NOW.replace(tzinfo=None)

    due_at = calculate_due_at(naive_created_at, "medium")

    assert due_at == NOW + timedelta(hours=24)
    assert due_at.utcoffset() == timedelta(0)


def test_unknown_priority_raises_value_error() -> None:
    with pytest.raises(ValueError, match="Unknown ticket priority"):
        calculate_due_at(NOW, "urgent")


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_active_ticket_due_exactly_now_is_not_overdue(status: str) -> None:
    assert is_overdue(status, NOW, NOW) is False


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_active_ticket_one_microsecond_past_due_is_overdue(status: str) -> None:
    due_at = NOW - timedelta(microseconds=1)

    assert is_overdue(status, due_at, NOW) is True


@pytest.mark.parametrize("status", INACTIVE_STATUSES)
def test_resolved_and_closed_tickets_are_never_overdue(status: str) -> None:
    past_due_at = NOW - timedelta(days=10)

    assert is_overdue(status, past_due_at, NOW) is False


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_active_ticket_due_exactly_now_is_due_soon(status: str) -> None:
    assert is_due_soon(status, NOW, NOW) is True
    assert is_overdue(status, NOW, NOW) is False


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_active_ticket_due_exactly_four_hours_from_now_is_due_soon(
    status: str,
) -> None:
    due_at = NOW + timedelta(hours=4)

    assert is_due_soon(status, due_at, NOW) is True


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_active_ticket_due_more_than_four_hours_from_now_is_not_due_soon(
    status: str,
) -> None:
    due_at = NOW + timedelta(hours=4, microseconds=1)

    assert is_due_soon(status, due_at, NOW) is False


@pytest.mark.parametrize("status", ACTIVE_STATUSES)
def test_overdue_ticket_is_not_due_soon(status: str) -> None:
    due_at = NOW - timedelta(microseconds=1)

    assert is_due_soon(status, due_at, NOW) is False


@pytest.mark.parametrize("status", INACTIVE_STATUSES)
def test_resolved_and_closed_tickets_are_never_due_soon(status: str) -> None:
    assert is_due_soon(status, NOW, NOW) is False
    assert is_due_soon(status, NOW + timedelta(hours=1), NOW) is False


def test_utc_normalization_keeps_instants_stable() -> None:
    naive_utc = NOW.replace(tzinfo=None)
    offset_timezone = timezone(timedelta(hours=5, minutes=30))
    equivalent_offset_time = NOW.astimezone(offset_timezone)

    assert to_naive_utc(naive_utc) == naive_utc
    assert to_naive_utc(equivalent_offset_time) == naive_utc
    assert to_aware_utc(naive_utc) == NOW
    assert to_aware_utc(equivalent_offset_time) == NOW


def test_weekend_hours_count_toward_the_sla_deadline() -> None:
    friday = datetime(2026, 12, 11, 10, 0, tzinfo=timezone.utc)
    monday = datetime(2026, 12, 14, 10, 0, tzinfo=timezone.utc)

    due_at = calculate_due_at(friday, "low")

    assert due_at == monday
    assert due_at - friday == timedelta(hours=72)
    assert due_at.weekday() == 0


@pytest.mark.parametrize(("priority", "hours"), PRIORITY_HOURS)
def test_build_ticket_sla_fields_populates_both_values(
    priority: str,
    hours: int,
) -> None:
    expected_created_at = NOW.replace(tzinfo=None)
    expected_due_at = (NOW + timedelta(hours=hours)).replace(tzinfo=None)

    created_at, due_at = build_ticket_sla_fields(NOW, priority)

    assert created_at == expected_created_at
    assert due_at == expected_due_at
    assert created_at.tzinfo is None
    assert due_at.tzinfo is None
