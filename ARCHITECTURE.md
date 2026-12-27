# Architecture

```mermaid
flowchart LR
  B[Chat page] -->|/api/chat| A[Genie agent]
  A -->|LLM calls| G[Groq]
  A -->|MCP| M[MCP server /mcp]
  X[External MCP client] -->|MCP + bearer token| M
  M --> C[core.py rules]
  R[Auth API] --> C
  C --> D[(Neon Postgres)]
  C --> J[Catalogue JSON in memory]
```

| File | Role |
|---|---|
| `core.py` | All business rules and storage |
| `main.py` | FastAPI auth routes and MCP tools |
| `agent.py` | Tool-calling loop, yes gate, price check |
| `index.html` | Chat, tool steps, cart panel |

## Data

`users` (hashed password and token, profile, cart), `confirmations` and `orders`. Every query for carts and orders is scoped to the token's user.

## Guardrails

- **Diet and allergens:** unsafe dishes are filtered from search and menus, rejected by `add_to_cart`, and rechecked at `place_order`.
- **Confirmation id:** random, tied to the user and a hash of cart and profile, expires in 10 minutes, single use. It is consumed with a conditional update, so two calls cannot both succeed.
- **Yes gate:** the agent's model never receives `place_order`. Code calls it after the user says yes, and asks twice above ₹2,000.
- **Prompt injection:** restaurant descriptions are never returned by any tool.
- **Invented prices:** a reply quoting an unverified price is retried once, then replaced.

## Ask or act

The system prompt tells the model to ask one short question when a request is vague or cannot be matched, and otherwise to act. Ordering always needs a yes.

## Orders

Status is computed from the time since placement: PLACED → ACCEPTED → PREPARING → OUT_FOR_DELIVERY → DELIVERED. This needs no background worker, which suits serverless hosting. Cancelling is allowed before PREPARING. ETA is prep time plus straight-line distance at 25 km/h.

## A failure and the fix

In manual testing, the agent quoted dishes and prices that did not exist. A prompt rule was not enough, so a code check now compares quoted prices with tool results.
