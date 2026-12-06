import { useState } from "react";
import { createTicket } from "../api/client";

type TicketFormProps = {
  onCreated: (ticketId: number) => void;
};

function TicketForm({ onCreated }: TicketFormProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState("medium");
  const [userId, setUserId] = useState("1");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage("");

    if (!title.trim() || !description.trim()) {
      setMessage("Title and description are required.");
      return;
    }

    if (!Number.isInteger(Number(userId)) || Number(userId) < 1) {
      setMessage("Enter a valid user ID.");
      return;
    }

    setLoading(true);

    try {
      const ticket = await createTicket({
        title: title.trim(),
        description: description.trim(),
        priority,
        user_id: Number(userId),
      });

      onCreated(ticket.id);
    } catch {
      setMessage("Failed to create ticket. Please check your details.");
    } finally {
      setLoading(false);
    }
  };

  return (
    <form onSubmit={handleSubmit}>
      <h2>Create Ticket</h2>

      <label htmlFor="title">Title</label>
      <input
        id="title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        maxLength={200}
        required
      />

      <label htmlFor="description">Description</label>
      <textarea
        id="description"
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        required
      />

      <label htmlFor="priority">Priority</label>
      <select
        id="priority"
        value={priority}
        onChange={(e) => setPriority(e.target.value)}
      >
        <option value="low">Low</option>
        <option value="medium">Medium</option>
        <option value="high">High</option>
      </select>

      <label htmlFor="userId">User ID</label>
      <input
        id="userId"
        type="number"
        min="1"
        value={userId}
        onChange={(e) => setUserId(e.target.value)}
        required
      />

      <button type="submit" disabled={loading}>
        {loading ? "Creating..." : "Create Ticket"}
      </button>

      {message && <p role="alert">{message}</p>}
    </form>
  );
}

export default TicketForm;