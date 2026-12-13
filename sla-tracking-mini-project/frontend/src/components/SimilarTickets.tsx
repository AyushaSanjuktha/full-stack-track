import { useEffect, useState, type ReactElement } from "react";
import { Link } from "react-router-dom";
import { getSimilarTickets, type SimilarTicket } from "../api/client";
import "./SimilarTickets.css";

export type SimilarTicketsProps = {
  ticketId: number;
};

type SimilarTicketsState = {
  ticketId: number;
  loading: boolean;
  failed: boolean;
  items: SimilarTicket[];
};

function formatLabel(value: string): string {
  return value
    .split("_")
    .map((part) => part.charAt(0).toUpperCase() + part.slice(1))
    .join(" ");
}

function SimilarTickets({ ticketId }: SimilarTicketsProps): ReactElement {
  const [state, setState] = useState<SimilarTicketsState>({
    ticketId,
    loading: true,
    failed: false,
    items: [],
  });

  useEffect(() => {
    let active = true;

    getSimilarTickets(ticketId)
      .then((response) => {
        if (active) {
          setState({
            ticketId,
            loading: false,
            failed: false,
            items: response.items,
          });
        }
      })
      .catch(() => {
        if (active) {
          setState({ ticketId, loading: false, failed: true, items: [] });
        }
      });

    return () => {
      active = false;
    };
  }, [ticketId]);

  const current: SimilarTicketsState =
    state.ticketId === ticketId
      ? state
      : { ticketId, loading: true, failed: false, items: [] };

  const suggestions = current.items.slice(0, 3);

  return (
    <section
      className="similar-tickets"
      aria-labelledby="similar-tickets-heading"
      aria-busy={current.loading}
    >
      <h2 id="similar-tickets-heading" className="similar-tickets__heading">
        Similar Resolved Tickets
      </h2>

      {current.loading && (
        <p className="similar-tickets__status" role="status">
          Loading similar tickets...
        </p>
      )}

      {!current.loading && current.failed && (
        <p className="similar-tickets__error" role="alert">
          Similar resolved tickets are unavailable right now.
        </p>
      )}

      {!current.loading && !current.failed && suggestions.length === 0 && (
        <p className="similar-tickets__empty">
          No similar resolved tickets found.
        </p>
      )}

      {!current.loading && !current.failed && suggestions.length > 0 && (
        <ul className="similar-tickets__list">
          {suggestions.map((item) => {
            const percentage = Math.round(item.similarity * 100);

            return (
              <li key={item.id} className="similar-ticket">
                <div className="similar-ticket__header">
                  <h3 className="similar-ticket__title">
                    <Link to={`/tickets/${item.id}`}>{item.title}</Link>
                  </h3>
                  <span
                    className="similar-ticket__similarity"
                    aria-label={`${percentage} percent similar`}
                  >
                    {percentage}%
                  </span>
                </div>

                {item.description && (
                  <p className="similar-ticket__description">
                    {item.description}
                  </p>
                )}

                <dl className="similar-ticket__meta">
                  <div className="similar-ticket__field">
                    <dt>Category</dt>
                    <dd>{formatLabel(item.category)}</dd>
                  </div>
                  <div className="similar-ticket__field">
                    <dt>Priority</dt>
                    <dd>{formatLabel(item.priority)}</dd>
                  </div>
                  <div className="similar-ticket__field">
                    <dt>Status</dt>
                    <dd>{formatLabel(item.status)}</dd>
                  </div>
                </dl>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

export default SimilarTickets;
