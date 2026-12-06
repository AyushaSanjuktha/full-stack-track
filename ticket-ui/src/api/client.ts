const API_URL = import.meta.env.VITE_API_URL;

export async function getTickets(params?: {
  status?: string;
  priority?: string;
  limit?: number;
  offset?: number;
}) {
  const query = new URLSearchParams();

  if (params?.status) query.set("status", params.status);
  if (params?.priority) query.set("priority", params.priority);

  query.set("limit", String(params?.limit ?? 10));
  query.set("offset", String(params?.offset ?? 0));

  const response = await fetch(`${API_URL}/tickets?${query}`);

  if (!response.ok) {
    throw new Error("Failed to fetch tickets");
  }

  return response.json();
}

export async function createTicket(ticket: {
  title: string;
  description: string;
  priority: string;
  user_id: number;
}) {
  const response = await fetch(`${API_URL}/tickets`, {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(ticket),
  });

  if (!response.ok) {
    throw new Error("Failed to create ticket");
  }

  return response.json();
}
export async function getTicket(id: number) {
  const response = await fetch(`${API_URL}/tickets/${id}`);

  if (response.status === 404) {
    throw new Error("Ticket not found.");
  }

  if (!response.ok) {
    throw new Error("Failed to fetch ticket.");
  }

  return response.json();
}

export async function updateTicket(
  id: number,
  data: { status: string }
) {
  const response = await fetch(`${API_URL}/tickets/${id}`, {
    method: "PATCH",
    headers: {
      "Content-Type": "application/json",
    },
    body: JSON.stringify(data),
  });

  if (!response.ok) {
    const error = await response.json();
    throw new Error(error.detail || "Failed to update ticket");
  }

  return response.json();
}

export async function getComments(ticketId: number) {
  const response = await fetch(
    `${API_URL}/tickets/${ticketId}/comments`
  );

  if (!response.ok) {
    throw new Error("Failed to fetch comments");
  }

  return response.json();
}

export async function createComment(
  ticketId: number,
  comment: { user_id: number; body: string }
) {
  const response = await fetch(
    `${API_URL}/tickets/${ticketId}/comments`,
    {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
      },
      body: JSON.stringify(comment),
    }
  );

  if (!response.ok) {
    throw new Error("Failed to add comment");
  }

  return response.json();
}