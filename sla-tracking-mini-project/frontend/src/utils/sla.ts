import type { TicketStatus } from "../api/client";

const ACTIVE_STATUSES: readonly TicketStatus[] = ["open", "in_progress"];

export function isActiveStatus(status: TicketStatus): boolean {
  return ACTIVE_STATUSES.includes(status);
}

export function isOverdue(
  status: TicketStatus,
  dueAt: string,
  now: Date = new Date()
): boolean {
  if (!isActiveStatus(status)) {
    return false;
  }

  const due = new Date(dueAt);

  if (Number.isNaN(due.getTime())) {
    return false;
  }

  return due.getTime() < now.getTime();
}

export function formatDateTime(value: string): string {
  const date = new Date(value);

  if (Number.isNaN(date.getTime())) {
    return "Unknown";
  }

  return date.toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}
