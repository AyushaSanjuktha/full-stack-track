import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { getTickets } from "../api/client";
import TicketCard, {
  type TicketPriority,
  type TicketStatus,
} from "../components/TicketCard";
import TicketFilter, {
  type TicketFilterValue,
} from "../components/TicketFilter";

type Ticket = {
  id: number;
  title: string;
  description: string;
  priority: TicketPriority;
  status: TicketStatus;
  user_id: number;
};

function TicketListPage() {
  const [searchParams, setSearchParams] = useSearchParams();

  const status = searchParams.get("status") || "all";
  const priority = searchParams.get("priority") || "";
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
      limit,
      offset,
    })
      .then((data) => {
        setTickets(data.items);
        setTotal(data.total);
      })
      .catch(() => {
        setError("Failed to load tickets");
      })
      .finally(() => {
        setLoading(false);
      });
  }, [status, priority, limit, offset]);

  function updateFilters(key: string, value: string) {
    const params = new URLSearchParams(searchParams);

    if (value) {
      params.set(key, value);
    } else {
      params.delete(key);
    }

    params.set("offset", "0");
    setSearchParams(params);
  }

  return (
    <div>
      <h1>Ticket Management System</h1>

      <Link to="/new">Create New Ticket</Link>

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