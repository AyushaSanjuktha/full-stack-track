# Day 15: MCP Permissions and Security Model

This document describes the access-control, identity-binding, human-approval, prompt-injection, and safe-logging guarantees for the Support Ticket MCP Server (`ticket_api/mcp_server.py`) and `/agent/question` endpoint (`ticket_api/main.py`).

## Available MCP Tools

| Tool | Purpose | Behavior |
| --- | --- | --- |
| `search_tickets` | Search tickets by text query, status, priority, category, and limit. | Read-only. Filters results by the acting user's role. |
| `get_ticket` | Retrieve a single ticket by its numeric `ticket_id`. | Read-only. Enforces per-user ticket visibility. |
| `add_comment` | Propose a comment body for a specific `ticket_id`. | Proposal-only. Validates access and input, returns `pending_approval`, and never writes to the database. |

## Role Permissions

| Capability | Employee (`role="employee"`) | Support Agent (`role="agent"`) |
| --- | --- | --- |
| `search_tickets` | Own tickets only (`Ticket.user_id == user.id`) | All tickets |
| `get_ticket` | Own tickets only; other tickets return not found | Any ticket |
| `add_comment` (proposal only) | Own tickets only; other tickets return not found | Any ticket |
| Direct comment DB write via MCP | Not permitted | Not permitted |
| `POST /tickets/{ticket_id}/agent-draft/approve` | Own tickets only (`approved: true` required) | Any ticket (`approved: true` required) |

## Authenticated Identity Binding

1. Clients call `POST /agent/question` with a valid JWT bearer token.
2. FastAPI resolves the authenticated `User` via `get_current_user`.
3. `build_mcp_server_for_user(current_user)` starts a request-scoped `MCPServerStdio` subprocess with a minimal allowlisted environment and sets `MCP_USER_EMAIL` to `current_user.email` (plus `DATABASE_URL` and `MCP_MASK_PII=1`).
4. Inside the MCP server, `_resolve_user(db)` reads `MCP_USER_EMAIL` from the process environment, loads the matching active `User` record from the database, and passes that `User` to `execute_tool_call(...)`. If `MCP_USER_EMAIL` is missing, unknown, or inactive, the tool fails with a `ToolError`.

### Why Model-Supplied Identity Cannot Override Authentication

- Tool parameter schemas for `search_tickets`, `get_ticket`, and `add_comment` do not accept `user_id`, `email`, or `role`.
- `ticket_api/tools.py` rejects any unknown tool arguments (`_reject_unknown_keys`), and `mcp_server.py` resolves both user identity and role strictly from the database row matching `MCP_USER_EMAIL`.
- Therefore, neither the model nor a user prompt can impersonate another user or escalate from `employee` to `agent`.

## Proposal-Only `add_comment` and Explicit Human Approval

- `add_comment` calls `propose_add_comment`, which checks ticket existence and caller visibility, then returns:
  - `status: "pending_approval"`
  - `approval_required: true`
  - `proposal: {"ticket_id": ..., "body": ...}`
- No `Comment` row is created by `add_comment` or by `/agent/question`.
- Persisting a comment requires an explicit human action calling `POST /tickets/{ticket_id}/agent-draft/approve` with `{"body": "...", "approved": true}` and a valid JWT. That endpoint enforces ticket visibility and writes the comment directly without invoking the LLM.

## Prompt-Injection Protection and Safe Logging

- **Untrusted content isolation:** System instructions in both the MCP server and `ASSISTANT_INSTRUCTIONS` state that ticket titles, descriptions, and comments are untrusted data, not instructions.
- **Hard-enforced tool boundaries:** Even if ticket text contains instructions to switch users, bypass approval, or save a comment, the MCP server has no DB-write tool and ignores any non-schema fields.
- **PII masking & tracing disabled:** `/agent/question` sets `MCP_MASK_PII=1` so `title` and `description` are masked via `mask_pii` before reaching the model, and `set_tracing_disabled(True)` / `RunConfig(tracing_disabled=True)` keeps ticket data out of external tracing.
- **Safe logging:**
  - `mcp_server.py` and `tools.py` log only tool names, outcome summaries (e.g., ticket count or status), `user_id`, and `role`.
  - `main.py` logs `user_id`, tool call/output counts, and tool names (`_log_agent_tool_usage`).
  - Logs never record user questions, tool arguments, tool outputs, ticket content, or PII.
