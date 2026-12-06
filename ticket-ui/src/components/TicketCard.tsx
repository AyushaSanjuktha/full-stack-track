import type { ReactElement } from "react";
import "./TicketCard.css";

export type TicketPriority = "low" | "medium" | "high";

export type TicketStatus = "open" | "in_progress" | "resolved" | "closed";

export type TicketCardProps = {
  title: string;
  description: string;
  priority: TicketPriority;
  status: TicketStatus;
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
}: TicketCardProps): ReactElement {
  const priorityLabel = formatLabel(priority);
  const statusLabel = formatLabel(status);

  return (
    <article className="ticket-card" data-priority={priority} data-status={status}>
      <header className="ticket-card__header">
        <h3 className="ticket-card__title">{title}</h3>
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
      </dl>
    </article>
  );
}

export default TicketCard;
