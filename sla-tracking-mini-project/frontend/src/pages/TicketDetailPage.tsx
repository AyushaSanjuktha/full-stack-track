import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  getTicket,
  updateTicket,
  getComments,
  createComment,
  type Comment,
  type Ticket,
  type TicketStatus,
} from "../api/client";
import SlaBadge from "../components/SlaBadge";
import SimilarTickets from "../components/SimilarTickets";
import { formatDateTime, isOverdue } from "../utils/sla";

const transitions: Record<TicketStatus, TicketStatus[]> = {
  open: ["in_progress"],
  in_progress: ["open", "resolved"],
  resolved: ["open", "closed"],
  closed: [],
};

function TicketDetailPage() {
  const { id } = useParams();
  const ticketId = Number(id);
  const [ticket, setTicket] = useState<Ticket | null>(null);
  const [comments, setComments] = useState<Comment[]>([]);
  const [comment, setComment] = useState("");
  const [userId, setUserId] = useState("1");
  const [loading, setLoading] = useState(true);
  const [message, setMessage] = useState("");

  useEffect(() => {
    async function loadTicket() {
      try {
        const ticketData = await getTicket(ticketId);
        setTicket(ticketData);
        const commentData = await getComments(ticketId);
        setComments(commentData);
      } catch (error) {
        setMessage(
          error instanceof Error ? error.message : "Failed to load ticket."
        );
      } finally {
        setLoading(false);
      }
    }

    loadTicket();
  }, [ticketId]);

  async function handleStatusChange(status: TicketStatus) {
    setMessage("");
    try {
      const updatedTicket = await updateTicket(ticketId, { status });
      setTicket(updatedTicket);
      setMessage("Ticket status updated successfully!");
    } catch (error) {
      setMessage(
        error instanceof Error ? error.message : "Failed to update status."
      );
    }
  }

  async function handleCommentSubmit(e: React.FormEvent) {
    e.preventDefault();
    setMessage("");

    if (!comment.trim() || Number(userId) < 1) {
      setMessage("Enter a valid comment and user ID.");
      return;
    }

    try {
      const newComment = await createComment(ticketId, {
        user_id: Number(userId),
        body: comment.trim(),
      });
      setComments([...comments, newComment]);
      setComment("");
      setMessage("Comment added successfully!");
    } catch {
      setMessage("Failed to add comment. Check the user ID.");
    }
  }

  if (loading) return <p>Loading ticket...</p>;

  if (!ticket) {
    return (
      <div>
        <p role="alert">{message || "Ticket not found."}</p>
        <Link to="/">Back to tickets</Link>
      </div>
    );
  }

  const overdue = isOverdue(ticket.status, ticket.due_at);

  return (
    <div>
      <Link to="/">Back to Ticket List</Link>
      <h1>Ticket #{ticket.id}</h1>
      <h2>{ticket.title}</h2>
      <p>{ticket.description}</p>
      <p>Category: {ticket.category}</p>
      <p>Priority: {ticket.priority}</p>
      <p>Status: {ticket.status.replace("_", " ")}</p>
      <p>Created: {formatDateTime(ticket.created_at)}</p>
      <p>
        SLA due: {formatDateTime(ticket.due_at)} {overdue && <SlaBadge />}
      </p>
      <label htmlFor="status">Update Status:</label>
      <select
        id="status" value={ticket.status}
        onChange={(e) =>
          handleStatusChange(e.target.value as TicketStatus)
        } >
        <option value={ticket.status}>{ticket.status}</option>

        {transitions[ticket.status].map((status) => (
          <option key={status} value={status}>
            {status.replace("_", " ")}
          </option>
        ))}
      </select>
      <SimilarTickets ticketId={ticket.id} />
      <h2>Comments</h2>
      {comments.length === 0 ? (
        <p>No comments yet.</p>
      ) : (
        comments.map((item) => (
          <article key={item.id}>
            <p>{item.body}</p>
            <small>User ID: {item.user_id}</small>
          </article>
        )) )}

      <form onSubmit={handleCommentSubmit}>
        <h3>Add Comment</h3>

        <label htmlFor="comment">Comment</label>
        <textarea
          id="comment"
          value={comment}
          onChange={(e) => setComment(e.target.value)}
          maxLength={2000}
          required
        />
        <label htmlFor="commentUser">User ID</label>
        <input
          id="commentUser"
          type="number"
          min="1"
          value={userId}
          onChange={(e) => setUserId(e.target.value)}
          required
        />
        <button type="submit">Add Comment</button>
      </form>
      {message && <p role="alert">{message}</p>}
    </div>
  );
}

export default TicketDetailPage;
