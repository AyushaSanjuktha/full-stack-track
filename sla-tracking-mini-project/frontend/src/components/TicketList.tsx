import { useEffect, useState } from "react";
import { getTickets } from "../api/client";
import TicketCard, { type TicketPriority, type TicketStatus } from "./TicketCard";
import TicketFilter, { type TicketFilterValue } from "./TicketFilter";

type Ticket = {
  id: number;
  title: string;
  description: string;
  priority: TicketPriority;
  status: TicketStatus;
  user_id: number;
  created_at: string;
  due_at: string;
};

function TicketList({ refreshKey }: { refreshKey: number }) {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [filter, setFilter] = useState<TicketFilterValue>("all");

  useEffect(() => {
    setLoading(true);
    setError("");

    getTickets()
      .then((data) => {
        setTickets(data.items);
      })
      .catch(() => {
        setError("Failed to load tickets");
      })
      .finally(() => {
        setLoading(false);
      });
  }, [refreshKey]);

  if (loading) {
    return <p>Loading tickets...</p>;
  }

  if (error) {
    return <p>{error}</p>;
  }

  if (tickets.length === 0) {
    return <p>No tickets found.</p>;
  }

  const filteredTickets =
    filter === "all"
      ? tickets
      : tickets.filter((ticket) => ticket.status === filter);

  return (
    <div>
      <h2>Ticket List</h2>

      <TicketFilter value={filter} onChange={setFilter} />

      {filteredTickets.length === 0 ? (
        <p>No tickets match this status.</p>
      ) : (
        filteredTickets.map((ticket) => (
          <TicketCard
            key={ticket.id}
            title={ticket.title}
            description={ticket.description}
            priority={ticket.priority}
            status={ticket.status}
            createdAt={ticket.created_at}
            dueAt={ticket.due_at}
          />
        ))
      )}
    </div>
  );
}

export default TicketList;