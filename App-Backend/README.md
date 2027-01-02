# Shero Support Bot Backend

FastAPI service with SQLite-backed accounts, conversations, orders, and tickets, hybrid FAQ retrieval in ChromaDB, a LangGraph support agent (with a model-free fallback), support analytics, and RAG evaluation. For module layout, Mermaid diagrams, and route/state details, see [ARCHITECTURE.md](./ARCHITECTURE.md).

## Overview

- **FastAPI Service Layer**: REST and NDJSON streaming endpoints for authentication (customer, reviewer, admin), chat, conversations, orders, tickets, reviewer workflows, admin management, analytics, FAQ indexing, and RAG evaluations.
- **LangGraph Agent & Safety**: Supervisor routing with intent classification, order lookups, FAQ search, ticket confirmation, local PII redaction, and deterministic escalation on safety/legal/dissatisfaction signals. Falls back to the local model-free pipeline when the LLM is unavailable.
- **Hybrid FAQ Retrieval**: ChromaDB semantic retrieval paired with local TF-IDF keyword retrieval over `data/knowledge_base/faq.csv`.
- **Persistence & Analytics**: SQLAlchemy ORM with SQLite (`data/shero_support.db`) storing naive UTC timestamps, plus timestamped JSON evaluation reports under `data/evaluation_reports/`.

## Prerequisites

- Python `3.11+` and [`uv`](https://docs.astral.sh/uv/) (managed from the [root project](../pyproject.toml))
- A root [`.env`](../.env.example) file with `JWT_SECRET_KEY`, `ADMIN_USERNAME`, `ADMIN_PASSWORD`, and `GOOGLE_API_KEY` (optional: `SUPPORT_LLM_MODEL`, `API_URL`, `TOP_K`, `COOKIE_SECRET_KEY`)

## Quick Start (from repo root)

```powershell
# 1. Install dependencies
uv sync

# 2. Seed an empty SQLite database from CSV files
uv run python App-Backend/scripts/ingest_all.py

# 3. Start the API server
uv run uvicorn shero_backend.api.main:app --app-dir App-Backend/src --host 127.0.0.1 --port 8000 --reload
```

Once running:
- Health check: `http://127.0.0.1:8000/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`

Ingestion does not build the FAQ index and should be run against an empty database. Use the admin FAQ indexing API below to build the index when needed.

## Common Tasks

- **Reset local database and FAQ index** (stop the backend first):
  ```powershell
  uv run python App-Backend/scripts/reset_all.py
  uv run python App-Backend/scripts/ingest_all.py
  ```
  `reset_all.py` deletes **both** `App-Backend/data/shero_support.db` (plus `-wal`, `-shm`, `-journal`) **and** `App-Backend/data/faq_index/`.
- **Refresh FAQ index via API**: Log in via `POST /admin/login`, then call `POST /admin/faq-index/reingest` (configured `faq.csv`) or `POST /admin/faq-index` (uploaded CSV). Both replace the Chroma collection and require `GOOGLE_API_KEY`.
- **Run RAG evaluations** (see [`src/shero_backend/rag_eval/README.md`](./src/shero_backend/rag_eval/README.md)):
  ```powershell
  uv run python -m shero_backend.rag_eval.runner --kind offline
  uv run python -m shero_backend.rag_eval.runner --kind live
  uv run python -m shero_backend.rag_eval.runner --kind expanded
  ```
- **Run tests & lint**:
  ```powershell
  uv run pytest App-Backend/tests
  uv run ruff check App-Backend/src App-Backend/tests
  ```

## API Overview

Interactive schemas are available at `/docs`. Protected routes require a bearer access token unless noted.

- **Authentication**: Customer (`/auth/register`, `/auth/login`, `/auth/refresh`, `/auth/logout`, `/auth/me`), Reviewer (`/auth/reviewer/*`, no registration), and Admin (`/admin/login`, `/admin/refresh`, `/admin/logout`). Passwords are Argon2-hashed; JWTs use HS256. Demo accounts (`user1`, `user2`, `user3`, `reviewer1`, `reviewer2`) have passwords matching their usernames.
- **Chat & Conversations**: `POST /chat`, `GET /conversations`, `GET /conversations/{conversation_id}/messages`, and `DELETE /conversations/{conversation_id}`. Chat responses include `conversation_id`, `answer`, `sources`, and `mode` (`supervisor` or `offline`), and support NDJSON streaming with `stream: true`.
- **Orders & Tickets**: `GET /orders`, `GET /orders/{order_id}`, `POST /tickets`, `GET /tickets`, `GET /tickets/{ticket_id}`. Reviewers use `/reviewer/tickets` to list, inspect, and publish final decisions/replies. Admins use `/admin/tickets` and `GET /admin/reviewers`.
- **Analytics**: `GET /admin/monitor` (admin bearer token) accepts optional `start_date` and `end_date` (`YYYY-MM-DD`, inclusive UTC) and returns intent counts/percentages, tickets created, resolution rate, open tickets, and legacy all-time monitor fields.
- **Evaluations**: `POST /admin/evaluations/run` (`{"kind": "offline" | "live" | "expanded"}`) and `GET /admin/evaluations/reports` (admin only).

See [ARCHITECTURE.md](./ARCHITECTURE.md) for the complete route table, ticket states, and graph details.

## Data and Timestamps

SQLite timestamps, JWT claims, and seed CSV timestamps are stored as naive UTC. Existing databases created with IST timestamps must be reset or migrated before use. Startup creates missing tables but does not migrate existing schemas.

## Where Data Lives

- [`data/knowledge_base/`](./data/knowledge_base/) — Synthetic CSV seed data (`users.csv`, `orders.csv`, `faq.csv`, `conversations.csv`, `messages.csv`, `tickets.csv`, `user_sessions.csv`).
- `data/shero_support.db` — Runtime SQLite database (gitignored).
- `data/faq_index/` — Runtime ChromaDB FAQ vector index (gitignored).
- [`data/evaluation_reports/`](./data/evaluation_reports/) — Timestamped JSON reports from RAG evaluation runs.
