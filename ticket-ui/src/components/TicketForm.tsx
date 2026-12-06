import { useState } from "react";
import { createTicket } from "../api/client";
type TicketFormProps = {
  onCreated: () => void;  };
function TicketForm({ onCreated }: TicketFormProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState("medium");
  const [userId, setUserId] = useState("1");
  const [message, setMessage] = useState("");
  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setMessage("");
    try {
      await createTicket({
        title,
        description,
        priority,
        user_id: Number(userId),
      });
      setMessage("Ticket created successfully!");
      setTitle("");
      setDescription("");
      onCreated();
    } catch {
      setMessage("Failed to create ticket");
    }  };
  return (
    <form onSubmit={handleSubmit}>
      <h2>Create Ticket</h2>

      <input
        placeholder="Ticket title"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
        required
      />
      <br />
      <textarea
        placeholder="Description"
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        required
      />
      <br />
      <select
        value={priority}
        onChange={(e) => setPriority(e.target.value)}
      >
        <option value="low">Low</option>
        <option value="medium">Medium</option>
        <option value="high">High</option>
      </select>
      <br />
      <input
        type="number"
        placeholder="User ID"
        value={userId}
        onChange={(e) => setUserId(e.target.value)}
        required
      />
      <br />
      <button type="submit">Create Ticket</button>
      <p>{message}</p>
    </form>
  );
}
export default TicketForm;