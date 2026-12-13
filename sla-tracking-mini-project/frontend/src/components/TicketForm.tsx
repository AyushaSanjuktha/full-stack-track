import { useState } from "react";
import {
  createTicket,
  suggestTicket,
  type TicketCategory,
  type TicketPriority,
  type TicketSuggestionSuccess,
} from "../api/client";
import "./TicketForm.css";

type TicketFormProps = {
  onCreated: (ticketId: number) => void;
};

const CATEGORIES: readonly { value: TicketCategory; label: string }[] = [
  { value: "hardware", label: "Hardware" },
  { value: "software", label: "Software" },
  { value: "network", label: "Network" },
  { value: "access", label: "Access" },
  { value: "hr", label: "HR" },
  { value: "facilities", label: "Facilities" },
  { value: "finance", label: "Finance" },
  { value: "other", label: "Other" },
];

const PRIORITY_LABELS: Record<TicketPriority, string> = {
  low: "Low",
  medium: "Medium",
  high: "High",
};

function categoryLabel(value: TicketCategory): string {
  return (
    CATEGORIES.find((category) => category.value === value)?.label ?? value
  );
}

function TicketForm({ onCreated }: TicketFormProps) {
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");
  const [priority, setPriority] = useState<TicketPriority>("medium");
  const [category, setCategory] = useState<TicketCategory>("other");
  const [reply, setReply] = useState("");
  const [userId, setUserId] = useState("1");
  const [message, setMessage] = useState("");
  const [loading, setLoading] = useState(false);
  const [suggestion, setSuggestion] =
    useState<TicketSuggestionSuccess | null>(null);
  const [suggestionLoading, setSuggestionLoading] = useState(false);
  const [suggestionError, setSuggestionError] = useState("");
  const [suggestionFallback, setSuggestionFallback] = useState("");

  function clearSuggestion() {
    setSuggestion(null);
    setSuggestionError("");
    setSuggestionFallback("");
  }

  async function handleSuggest() {
    setSuggestionError("");
    setSuggestionFallback("");

    if (!title.trim() || !description.trim()) {
      setSuggestionError("Enter a title and description first.");
      return;
    }

    setSuggestionLoading(true);

    try {
      const result = await suggestTicket({
        title: title.trim(),
        description: description.trim(),
      });

      if (result.fallback) {
        setSuggestion(null);
        setSuggestionFallback(result.message);
      } else {
        setSuggestion(result);
      }
    } catch (requestError) {
      setSuggestion(null);
      setSuggestionError(
        requestError instanceof Error
          ? requestError.message
          : "Failed to get an AI suggestion."
      );
    } finally {
      setSuggestionLoading(false);
    }
  }

  function applySuggestion() {
    if (!suggestion) {
      return;
    }

    setCategory(suggestion.category);
    setPriority(suggestion.priority);
  }

  function applySuggestedReply() {
    if (!suggestion) {
      return;
    }

    setReply(suggestion.suggested_reply);
  }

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
        category,
        ...(reply.trim() ? { reply: reply.trim() } : {}),
        ...(suggestion ? { suggestion_id: suggestion.suggestion_id } : {}),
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
        onChange={(e) => {
          setTitle(e.target.value);
          clearSuggestion();
        }}
        maxLength={200}
        required
      />

      <label htmlFor="description">Description</label>
      <textarea
        id="description"
        value={description}
        onChange={(e) => {
          setDescription(e.target.value);
          clearSuggestion();
        }}
        required
      />

      <div className="ticket-form__suggestion">
        <button
          type="button"
          onClick={handleSuggest}
          disabled={
            loading ||
            suggestionLoading ||
            !title.trim() ||
            !description.trim()
          }
        >
          {suggestionLoading ? "Getting AI suggestion..." : "Suggest with AI"}
        </button>

        {suggestionError && (
          <p className="ticket-form__error" role="alert">
            {suggestionError}
          </p>
        )}

        {suggestionFallback && (
          <p className="ticket-form__fallback" role="status">
            {suggestionFallback}
          </p>
        )}

        {suggestion && (
          <div className="ticket-form__suggestion-result" role="status">
            <p>
              AI suggests <strong>{categoryLabel(suggestion.category)}</strong>{" "}
              category and <strong>{PRIORITY_LABELS[suggestion.priority]}</strong>{" "}
              priority.
            </p>
            <button type="button" onClick={applySuggestion}>
              Apply suggestion
            </button>
            <p>
              <strong>Suggested reply:</strong>{" "}
              <span className="ticket-form__suggested-reply">
                {suggestion.suggested_reply}
              </span>
            </p>
            <button type="button" onClick={applySuggestedReply}>
              Use suggested reply
            </button>
            <p className="ticket-form__hint">
              Accept it or change the category, priority, and reply below.
            </p>
          </div>
        )}
      </div>

      <label htmlFor="category">Category</label>
      <select
        id="category"
        value={category}
        onChange={(e) => setCategory(e.target.value as TicketCategory)}
      >
        {CATEGORIES.map((item) => (
          <option key={item.value} value={item.value}>
            {item.label}
          </option>
        ))}
      </select>

      <label htmlFor="priority">Priority</label>
      <select
        id="priority"
        value={priority}
        onChange={(e) => setPriority(e.target.value as TicketPriority)}
      >
        <option value="low">Low</option>
        <option value="medium">Medium</option>
        <option value="high">High</option>
      </select>

      <label htmlFor="reply">Reply</label>
      <textarea
        id="reply"
        value={reply}
        onChange={(e) => setReply(e.target.value)}
        maxLength={5000}
        rows={4}
        placeholder="Optional reply to the requester"
      />

      <label htmlFor="userId">User ID</label>
      <input
        id="userId"
        type="number"
        min="1"
        value={userId}
        onChange={(e) => setUserId(e.target.value)}
        required
      />

      <button type="submit" disabled={loading || suggestionLoading}>
        {loading ? "Creating..." : "Create Ticket"}
      </button>

      {message && <p role="alert">{message}</p>}
    </form>
  );
}

export default TicketForm;
