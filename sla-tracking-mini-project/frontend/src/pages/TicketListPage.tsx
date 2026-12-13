import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getTickets, type Ticket } from "../api/client";
import TicketCard from "../components/TicketCard";
import TicketFilter, {
  type TicketFilterValue,
} from "../components/TicketFilter";

function TicketListPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const status = searchParams.get("status") || "all";
  const priority = searchParams.get("priority") || "";
  const overdueOnly = searchParams.get("overdue") === "true";
  const limit = Number(searchParams.get("limit")) || 10;
  const offset = Number(searchParams.get("offset")) || 0;

  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [total, setTotal] = useState(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  useEffect(() => {
    setLoading(true);
    setError("");

    getTickets({
      status: status === "all" ? undefined : status,
      priority: priority || undefined,
      overdue: overdueOnly ? true : undefined,
      limit,
      offset,
    })
      .then((data) => {
        setTickets(data.items);
        setTotal(data.total);
      })
      .catch((requestError) => {
        setError(
          requestError instanceof Error
            ? requestError.message
            : "Failed to load tickets"
        );
      })
      .finally(() => {
        setLoading(false);
      });
  }, [status, priority, overdueOnly, limit, offset]);

  function updateFilters(key: string, value: string) {
    const params = new URLSearchParams(searchParams);

    if (value) {
      params.set(key, value);
    } else {
      params.delete(key);
    }

    if (key !== "offset") {
      params.set("offset", "0");
    }

    setSearchParams(params);
  }

  return (
    <div>
      <h1>Ticket Management System</h1>

      <nav className="ticket-list__nav">
        <Link to="/new">Create New Ticket</Link>
        <Link to="/dashboard">SLA Dashboard</Link>
        <Link to="/chat">Ask AI</Link>
      </nav>

      <h2>Ticket List</h2>

      <TicketFilter
        value={status as TicketFilterValue}
        onChange={(value) => updateFilters("status", value === "all" ? "" : value)}
      />

      <label>
        Filter by priority:
        <select
          value={priority}
          onChange={(event) => updateFilters("priority", event.target.value)}
        >
          <option value="">All</option>
          <option value="low">Low</option>
          <option value="medium">Medium</option>
          <option value="high">High</option>
        </select>
      </label>

      <label>
        <input
          type="checkbox"
          checked={overdueOnly}
          onChange={(event) =>
            updateFilters("overdue", event.target.checked ? "true" : "")
          }
        />
        Overdue only
      </label>

      <label>
        Tickets per page:
        <select
          value={limit}
          onChange={(event) => updateFilters("limit", event.target.value)}
        >
          <option value="5">5</option>
          <option value="10">10</option>
          <option value="20">20</option>
        </select>
      </label>

      {loading && <p>Loading tickets...</p>}
      {error && <p role="alert">{error}</p>}

      {!loading && !error && tickets.length === 0 && (
        <p>No tickets found.</p>
      )}

      {!loading &&
        !error &&
        tickets.map((ticket) => (
          <Link key={ticket.id} to={`/tickets/${ticket.id}`}>
            <TicketCard
              title={ticket.title}
              description={ticket.description}
              priority={ticket.priority}
              status={ticket.status}
              createdAt={ticket.created_at}
              dueAt={ticket.due_at}
            />
          </Link>
        ))}

      <p>
        Showing {tickets.length} of {total} tickets
      </p>

      <button
        disabled={offset === 0}
        onClick={() => updateFilters("offset", String(Math.max(0, offset - limit)))}
      >
        Previous
      </button>

      <button
        disabled={offset + limit >= total}
        onClick={() => updateFilters("offset", String(offset + limit))}
      >
        Next
      </button>
    </div>
  );
}

export default TicketListPage;
