import { useEffect, useState } from "react";
import { getTickets } from "../api/client";
type Ticket = {
  id: number;
  title: string;
  description: string;
  priority: string;
  status: string;
  user_id: number;
};
function TicketList({ refreshKey }: { refreshKey: number }) {
  const [tickets, setTickets] = useState<Ticket[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  useEffect(() => {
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
  return (
    <div>
      <h2>Ticket List</h2>

      {tickets.map((ticket) => (
        <div key={ticket.id}>
          <h3>{ticket.title}</h3>
          <p>{ticket.description}</p>
          <p>Priority: {ticket.priority}</p>
          <p>Status: {ticket.status}</p>
        </div>
      ))}
    </div>
  );
}
export default TicketList;