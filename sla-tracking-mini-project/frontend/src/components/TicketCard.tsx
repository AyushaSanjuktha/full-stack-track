import type { ReactElement } from "react";
import SlaBadge from "./SlaBadge";
import { formatDateTime, isOverdue } from "../utils/sla";
import "./TicketCard.css";

export type TicketPriority = "low" | "medium" | "high";

export type TicketStatus = "open" | "in_progress" | "resolved" | "closed";

export type TicketCardProps = {
  title: string;
  description: string;
  priority: TicketPriority;
  status: TicketStatus;
  createdAt: string;
  dueAt: string;
};

function formatLabel(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function TicketCard({
  title,
  description,
  priority,
  status,
  createdAt,
  dueAt,
}: TicketCardProps): ReactElement {
  const priorityLabel = formatLabel(priority);
  const statusLabel = formatLabel(status);
  const overdue = isOverdue(status, dueAt);

  return (
    <article className="ticket-card" data-priority={priority} data-status={status}>
      <header className="ticket-card__header">
        <h3 className="ticket-card__title">{title}</h3>
        {overdue && <SlaBadge />}
      </header>
      <p className="ticket-card__description">{description}</p>
      <dl className="ticket-card__meta">
        <div className="ticket-card__field">
          <dt>Priority</dt>
          <dd>{priorityLabel}</dd>
        </div>
        <div className="ticket-card__field">
          <dt>Status</dt>
          <dd>{statusLabel}</dd>
        </div>
        <div className="ticket-card__field">
          <dt>Created</dt>
          <dd>{formatDateTime(createdAt)}</dd>
        </div>
        <div className="ticket-card__field">
          <dt>SLA due</dt>
          <dd>{formatDateTime(dueAt)}</dd>
        </div>
      </dl>
    </article>
  );
}

export default TicketCard;
