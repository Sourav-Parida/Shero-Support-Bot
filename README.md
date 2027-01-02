# Shero Support Bot

Shero Support Bot is an e-commerce AI customer support platform. It combines a FastAPI backend with SQLite-backed accounts, conversations, orders, and tickets, hybrid FAQ retrieval in ChromaDB, a LangGraph support agent with a model-free fallback, and a Streamlit frontend for customer, reviewer, and admin portals.

## Projects & Documentation

| Project | Responsibility |
| --- | --- |
| [Backend](App-Backend/) | FastAPI API, SQLite ORM, ChromaDB hybrid FAQ RAG, LangGraph agent, ticket workflows, analytics, RAG evaluation |
| [Frontend](App-Frontend/) | Streamlit portals for **Customer** (`/customer`), **Reviewer** (`/reviewer`), and **Admin** (`/admin`) |
| [Diagrams](docs/) | `ER_Diagram.png`, `support_flow.html`, and `support_flow.svg` |

---

## Prerequisites

- Python `3.11+` and [`uv`](https://docs.astral.sh/uv/) (shared root project in [`pyproject.toml`](pyproject.toml))
- A Google API key (`GOOGLE_API_KEY`) for FAQ embeddings and Gemini-backed agent replies; when the model is unavailable, chat uses the local model-free fallback.

---

## Run Locally

Both `App-Backend` and `App-Frontend` share a single root `uv` environment (`shero-support-bot`). Run all commands from the repository root.

### 1. Install dependencies and configure `.env`

```powershell
uv sync
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

On Bash (Linux/macOS):

```bash
uv sync
[ -f .env ] || cp .env.example .env
```

Edit the root `.env`:

- `JWT_SECRET_KEY`: unique random value of at least 32 characters (do not use the example value).
- `ADMIN_USERNAME` and `ADMIN_PASSWORD`: admin portal login credentials.
- `GOOGLE_API_KEY`: required for FAQ embeddings, semantic retrieval, and Gemini-backed agent replies.
- `SUPPORT_LLM_MODEL`: optional model setting (defaults in `.env.example`).
- `COOKIE_SECRET_KEY`: stable secret enabling encrypted refresh-cookie persistence in Streamlit.
- `API_URL`: optional frontend backend URL; defaults to `http://127.0.0.1:8000`.
- `TOP_K`: optional retrieval result count (defaults to `5` in `.env.example`).

Restart the backend after changing environment settings.

### 2. Prepare the database

Load the synthetic CSV data into an empty SQLite database:

```powershell
uv run python App-Backend/scripts/ingest_all.py
```

The script does not build the FAQ index. FAQ keyword search can use `faq.csv`; to build the index, use the admin FAQ indexing API described in the [backend README](App-Backend/README.md). Running ingestion again against a populated database can fail on duplicate IDs; reset first if you want to reload the seed data.

The SQLite database lives at `App-Backend/data/shero_support.db`; FAQ vectors live in `App-Backend/data/faq_index/`.

To start from a clean slate, **stop all backend processes first**, then reset and re-ingest:

```powershell
uv run python App-Backend/scripts/reset_all.py
uv run python App-Backend/scripts/ingest_all.py
```

`reset_all.py` removes **both** the SQLite database (including `-wal`, `-shm`, `-journal` files) **and** the ChromaDB FAQ index directory. Startup creates missing tables but does not migrate existing schemas; reset and re-ingest if your database predates the current schema. All database timestamps are stored as naive UTC.

### 3. Start the Backend API

In the first terminal:

```powershell
uv run uvicorn shero_backend.api.main:app --app-dir App-Backend/src --host 127.0.0.1 --port 8000 --reload
```

- Health check: `http://127.0.0.1:8000/health`
- Interactive API docs: `http://127.0.0.1:8000/docs`

If you change `--port`, update `API_URL` in `.env` to match and restart both services.

### 4. Start the Streamlit Frontend

In a second terminal:

```powershell
uv run streamlit run App-Frontend/src/shero_frontend/app.py --server.port 8124
```

- Customer portal: `http://localhost:8124` (or `/customer`)
- Reviewer portal: `http://localhost:8124/reviewer`
- Admin portal: `http://localhost:8124/admin`

---

## Walk Through the Demo Portals

Demo accounts from `App-Backend/data/knowledge_base/users.csv` are `user1`, `user2`, `user3`, `reviewer1`, and `reviewer2` (passwords match usernames). Admin credentials come from `.env`.

1. **Customer (`/customer`)**: Sign in, chat with the support bot (FAQ citations, order lookup, ticket escalation), and track tickets.
2. **Reviewer (`/reviewer`)**: Sign in to **My Tickets** to filter assigned/unassigned tickets, inspect conversations, save drafts, and publish final decisions and replies.
3. **Admin (`/admin`)**: Sign in to manage **Tickets** (inspect, assign/reassign, audit), **Reviewers** (workload overview), **Re-ingestion** (upload FAQ CSV or re-ingest configured `faq.csv`), and **Evaluation** (run offline/live/expanded RAG benchmarks and view saved reports).

---

## Tests, Lint & Evaluation

Run all commands from the repository root:

```powershell
uv run pytest App-Backend/tests App-Frontend/tests
uv run ruff check App-Backend/src App-Backend/tests App-Frontend/src App-Frontend/tests
```

Run RAG evaluation baselines manually (see [`App-Backend/src/shero_backend/rag_eval/README.md`](App-Backend/src/shero_backend/rag_eval/README.md)):

```powershell
uv run python -m shero_backend.rag_eval.runner --kind offline
uv run python -m shero_backend.rag_eval.runner --kind live
uv run python -m shero_backend.rag_eval.runner --kind expanded
```
