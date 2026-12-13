import { clearToken, getToken, setToken } from "../auth/token";

const API_URL = import.meta.env.VITE_API_URL ?? "http://localhost:8000";

export type TicketPriority = "low" | "medium" | "high";
export type TicketStatus = "open" | "in_progress" | "resolved" | "closed";
export type TicketCategory =
  | "hardware"
  | "software"
  | "network"
  | "access"
  | "hr"
  | "facilities"
  | "finance"
  | "other";

export type Ticket = {
  id: number;
  title: string;
  description: string;
  priority: TicketPriority;
  category: TicketCategory;
  status: TicketStatus;
  user_id: number;
  assignee_id: number | null;
  created_at: string;
  due_at: string;
};

export type TicketListResponse = {
  total: number;
  limit: number;
  offset: number;
  items: Ticket[];
};

export type SimilarTicket = {
  id: number;
  title: string;
  description: string;
  status: TicketStatus;
  category: TicketCategory;
  priority: TicketPriority;
  similarity: number;
};

export type SimilarTicketsResponse = {
  ticket_id: number;
  model: string;
  dimensions: number;
  limit: number;
  items: SimilarTicket[];
};

export type Comment = {
  id: number;
  user_id: number;
  body: string;
};

export type PriorityCounts = {
  low: number;
  medium: number;
  high: number;
};

export type SlaDashboard = {
  open_count: number;
  overdue_count: number;
  due_soon_count: number;
  open_by_priority: PriorityCounts;
};

export class AuthenticationError extends Error {
  constructor(message = "Please log in to continue.") {
    super(message);
    this.name = "AuthenticationError";
  }
}

function buildHeaders(options: HeadersInit = {}): Headers {
  const headers = new Headers(options);
  const token = getToken();

  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  return headers;
}

async function readErrorDetail(
  response: Response,
  fallback = "Request failed"
): Promise<string> {
  try {
    const body = (await response.json()) as { detail?: string };
    return body.detail || fallback;
  } catch {
    return fallback;
  }
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = buildHeaders(options.headers);

  if (options.body && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const response = await fetch(`${API_URL}${path}`, {
    ...options,
    headers,
  });

  if (response.status === 401) {
    clearToken();
    throw new AuthenticationError();
  }

  if (!response.ok) {
    throw new Error(await readErrorDetail(response));
  }

  if (response.status === 204) {
    return undefined as T;
  }

  return (await response.json()) as T;
}

export async function login(
  email: string,
  password: string
): Promise<void> {
  const body = new URLSearchParams({ username: email, password });

  const response = await fetch(`${API_URL}/token`, {
    method: "POST",
    headers: {
      "Content-Type": "application/x-www-form-urlencoded",
    },
    body,
  });

  if (response.status === 401) {
    throw new AuthenticationError("Invalid email or password.");
  }

  if (!response.ok) {
    throw new Error("Login failed. Please try again.");
  }

  const data = (await response.json()) as { access_token: string };
  setToken(data.access_token);
}

export async function getTickets(params?: {
  status?: string;
  priority?: string;
  overdue?: boolean;
  limit?: number;
  offset?: number;
}): Promise<TicketListResponse> {
  const query = new URLSearchParams();

  if (params?.status) query.set("status", params.status);
  if (params?.priority) query.set("priority", params.priority);
  if (params?.overdue !== undefined) {
    query.set("overdue", String(params.overdue));
  }

  query.set("limit", String(params?.limit ?? 10));
  query.set("offset", String(params?.offset ?? 0));

  return request<TicketListResponse>(`/tickets?${query.toString()}`);
}

export async function createTicket(ticket: {
  title: string;
  description: string;
  priority: TicketPriority;
  category: TicketCategory;
  reply?: string;
  suggestion_id?: number;
  user_id?: number;
}): Promise<Ticket> {
  return request<Ticket>("/tickets", {
    method: "POST",
    body: JSON.stringify(ticket),
  });
}

export async function getTicket(id: number): Promise<Ticket> {
  return request<Ticket>(`/tickets/${id}`);
}

export async function getSimilarTickets(
  ticketId: number,
  limit = 3
): Promise<SimilarTicketsResponse> {
  return request<SimilarTicketsResponse>(
    `/tickets/${ticketId}/similar?limit=${limit}`
  );
}

export async function updateTicket(
  id: number,
  data: {
    status?: TicketStatus;
    priority?: TicketPriority;
    assignee_id?: number | null;
  }
): Promise<Ticket> {
  return request<Ticket>(`/tickets/${id}`, {
    method: "PATCH",
    body: JSON.stringify(data),
  });
}

export async function getComments(ticketId: number): Promise<Comment[]> {
  return request<Comment[]>(`/tickets/${ticketId}/comments`);
}

export async function createComment(
  ticketId: number,
  comment: { body: string; user_id?: number }
): Promise<Comment> {
  return request<Comment>(`/tickets/${ticketId}/comments`, {
    method: "POST",
    body: JSON.stringify(comment),
  });
}

export async function getSlaDashboard(): Promise<SlaDashboard> {
  return request<SlaDashboard>("/dashboard/sla");
}

export type TicketSuggestionSuccess = {
  fallback: false;
  suggestion_id: number;
  category: TicketCategory;
  priority: TicketPriority;
  suggested_reply: string;
  model: string;
  prompt_version: string;
  prompt_tokens: number | null;
  completion_tokens: number | null;
  total_tokens: number | null;
  latency_ms: number | null;
};

export type TicketSuggestionFallback = {
  fallback: true;
  message: string;
  model: string;
  prompt_version: string;
};

export type TicketSuggestion =
  | TicketSuggestionSuccess
  | TicketSuggestionFallback;

export async function suggestTicket(ticket: {
  title: string;
  description: string;
}): Promise<TicketSuggestion> {
  return request<TicketSuggestion>("/tickets/suggest", {
    method: "POST",
    body: JSON.stringify(ticket),
  });
}

export type ChatMessage = {
  role: "user" | "assistant";
  content: string;
};

type SseFrame = {
  event: string;
  data: string;
};

function parseSseFrame(frame: string): SseFrame | null {
  let event = "message";
  const data: string[] = [];

  for (const rawLine of frame.split("\n")) {
    const line = rawLine.endsWith("\r") ? rawLine.slice(0, -1) : rawLine;

    if (line.startsWith("event:")) {
      event = line.slice("event:".length).trim();
    } else if (line.startsWith("data:")) {
      data.push(line.slice("data:".length).trimStart());
    }
  }

  if (data.length === 0) {
    return null;
  }

  return { event, data: data.join("\n") };
}

function takeSseFrame(buffer: string): { frame: string; rest: string } | null {
  const lf = buffer.indexOf("\n\n");
  const crlf = buffer.indexOf("\r\n\r\n");

  if (lf === -1 && crlf === -1) {
    return null;
  }

  if (lf !== -1 && (crlf === -1 || lf < crlf)) {
    return { frame: buffer.slice(0, lf), rest: buffer.slice(lf + 2) };
  }

  return { frame: buffer.slice(0, crlf), rest: buffer.slice(crlf + 4) };
}

export type StreamChatOptions = {
  onDelta: (text: string) => void;
  signal?: AbortSignal;
};

export async function streamChat(
  messages: ChatMessage[],
  { onDelta, signal }: StreamChatOptions
): Promise<void> {
  const headers = buildHeaders({ "Content-Type": "application/json" });
  const response = await fetch(`${API_URL}/chat`, {
    method: "POST",
    headers,
    body: JSON.stringify({ messages }),
    signal,
  });

  if (response.status === 401) {
    clearToken();
    throw new AuthenticationError();
  }

  if (!response.ok) {
    throw new Error(await readErrorDetail(response, "Chat request failed."));
  }

  if (!response.body) {
    throw new Error("Streaming is not supported by this browser.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  function handleFrame(frame: string): boolean {
    const parsed = parseSseFrame(frame);

    if (!parsed) {
      return false;
    }

    if (parsed.event === "delta") {
      const payload = JSON.parse(parsed.data) as { text?: string };

      if (typeof payload.text === "string") {
        onDelta(payload.text);
      }

      return false;
    }

    if (parsed.event === "error") {
      const payload = JSON.parse(parsed.data) as { detail?: string };
      throw new Error(payload.detail || "The AI assistant failed.");
    }

    return parsed.event === "done";
  }

  try {
    let finished = false;

    while (!finished) {
      const { done, value } = await reader.read();

      if (done) {
        buffer += decoder.decode();
        break;
      }

      buffer += decoder.decode(value, { stream: true });

      let next = takeSseFrame(buffer);

      while (next) {
        buffer = next.rest;

        if (handleFrame(next.frame)) {
          finished = true;
          break;
        }

        next = takeSseFrame(buffer);
      }
    }

    if (!finished && buffer.trim()) {
      handleFrame(buffer);
    }
  } finally {
    try {
      await reader.cancel();
    } catch {
      // The stream may already be closed or aborted.
    }

    reader.releaseLock();
  }
}
