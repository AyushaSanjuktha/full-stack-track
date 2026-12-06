import { Link, useNavigate } from "react-router-dom";
import TicketForm from "../components/TicketForm";

function CreateTicketPage() {
  const navigate = useNavigate();

  function handleCreated(ticketId: number) {
    navigate(`/tickets/${ticketId}`);
  }

  return (
    <div>
      <h1>Create New Ticket</h1>

      <TicketForm onCreated={handleCreated} />

      <Link to="/">Back to Ticket List</Link>
    </div>
  );
}

export default CreateTicketPage;