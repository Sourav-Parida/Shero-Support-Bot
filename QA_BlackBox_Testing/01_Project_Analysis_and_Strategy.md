# Phase 1: Project Understanding & Phase 2: Black-Box Testing Strategy

**Project:** Shero Support Bot (`App-Backend` + `App-Frontend`)  
**Tech Stack:** Python 3.11+, FastAPI, SQLAlchemy 2.0 (SQLite), Argon2 (`argon2-cffi`), HMAC-SHA256 JWT, LangGraph (`MemorySaver`), Google Gemini (`langchain-google-genai`), ChromaDB, Streamlit.

---

## PHASE 1: UNDERSTAND THE PROJECT

### 1. Project Architecture
The system follows a **client-server layered architecture**:
- **Presentation Layer (`App-Frontend`):** A Streamlit web application (`app.py`) communicating with the backend exclusively over HTTP (`api_client.py`). Customer portal supports login, chat, and ticket tracking; `/admin` and `/reviewer` login pages exist, while their dashboards are documented as placeholders.
- **API Layer (`App-Backend/src/shero_backend/api/`):** FastAPI application (`main.py`) with lifespan `init_db()` and modular routers (`auth.py`, `admin.py`, `admin_tickets.py`, `chat.py`, `tickets.py`, `faq_index.py`).
- **Service Layer (`services/`):** Business orchestration (`chat_service.py`, `conversation_service.py`, `conversation_summary.py`, `order_service.py`, `ticket_service.py`).
- **AI/Agent Layer (`agents/`, `tools/`, `rag/`):**
  - LangGraph state machine (`graph.py`) with a `supervisor` node (`supervisor.py`) that routes to `search_faq`, `lookup_order`, `list_orders`, `create_ticket` (`draft_ticket` -> `confirm_ticket`), or direct `reply`.
  - Hybrid RAG (`hybrid_retriever.py`): tries ChromaDB semantic search (`semantic_retriever.py`, `gemini-embedding-001`, threshold `0.70`), falls back to TF-IDF/keyword search (`keyword_retriever.py`, threshold `0.20`), and finally returns an escalation miss message.
- **Data Access & Persistence Layer (`repositories/`, `models/`):** SQLAlchemy ORM models backed by SQLite (`App-Backend/data/shero_support.db`) with `PRAGMA foreign_keys=ON` enabled per connection.

### 2. Major Modules and Functionalities
| Module | Responsibility |
|---|---|
| `api/routes/auth.py` | Customer & reviewer registration, login, JWT refresh rotation, logout (token blacklisting + session revocation), `/me` profile. |
| `api/routes/admin.py` | `.env`-backed admin login, refresh, logout, and `/admin/monitor` placeholder (`{}`). |
| `api/routes/chat.py` | Starting/continuing chats (JSON or NDJSON streaming), listing conversations, reading messages, deleting conversations. |
| `api/main.py` | App initialization, `/health`, and customer-scoped `/orders` and `/orders/{order_id}`. |
| `api/routes/tickets.py` | Customer ticket creation/listing/detail (hiding unpublished drafts) and reviewer queue, claim/drafting (`PATCH`), and publishing (`POST /publish`). |
| `api/routes/admin_tickets.py` | Admin listing of active reviewers, all tickets, ticket assignment/reassignment, ticket updates, conversation inspection, and audit logs. |
| `api/routes/faq_index.py` | Admin CSV upload (`POST /admin/faq-index`) and re-ingestion (`POST /admin/faq-index/reingest`) into ChromaDB. |

### 3. Complete API Endpoint Inventory

#### Authentication & Admin
| Method | Endpoint | Access | Request Body / Params | Expected Success Response |
|---|---|---|---|---|
| `GET` | `/health` | Public | None | `200` `{"status": "ok"}` |
| `POST` | `/auth/register` | Public | JSON: `user_name` (1–100), `user_email` (3–255), `password` (min 8) | `201` user object (no `password_hash`, `role: "user"`) |
| `POST` | `/auth/login` | Public | JSON: `user_name`, `password` | `200` `{"access_token", "refresh_token", "token_type": "bearer"}` |
| `POST` | `/auth/refresh` | Refresh token | JSON: `refresh_token` | `200` rotated `access_token`, `refresh_token`, `token_type` |
| `POST` | `/auth/logout` | Customer Bearer | None | `200` `{"message": "Logged out", "refresh_token": null}` |
| `GET` | `/auth/me` | Customer Bearer | None | `200` user profile dict |
| `POST` | `/auth/reviewer/login` | Public | JSON: `user_name`, `password` | `200` tokens (only `role == "reviewer"`) |
| `POST` | `/auth/reviewer/refresh` | Refresh token | JSON: `refresh_token` | `200` rotated tokens |
| `POST` | `/auth/reviewer/logout` | Reviewer Bearer | None | `200` `{"message": "Logged out", "refresh_token": null}` |
| `GET` | `/auth/reviewer/me` | Reviewer Bearer | None | `200` reviewer profile dict |
| `POST` | `/admin/login` | Public | JSON: `user_name`, `password` (matched against `.env`) | `200` tokens |
| `POST` | `/admin/refresh` | Refresh token | JSON: `refresh_token` | `200` rotated tokens |
| `POST` | `/admin/logout` | Admin Bearer | None | `200` `{"message": "Logged out", "refresh_token": null}` |
| `GET` | `/admin/monitor` | Admin Bearer | None | `200` `{}` (placeholder) |

#### Chat, Conversations & Orders
| Method | Endpoint | Access | Request Body / Params | Expected Success Response |
|---|---|---|---|---|
| `POST` | `/chat` | Customer Bearer | JSON: `message` (1–4000), `conversation_id` (opt), `stream` (bool, default `false`) | `200` `{"conversation_id", "answer", "sources"}` or `application/x-ndjson` stream |
| `GET` | `/conversations` | Customer Bearer | None | `200` list of `{"id", "title", "created_at"}` |
| `GET` | `/conversations/{conversation_id}/messages` | Customer Bearer | Path: `conversation_id` | `200` list of message objects (`id`, `sender`, `content`, `intent`, `source_type`, `sources`, `steps`, `seconds`, `created_at`) |
| `POST` | `/conversations/{conversation_id}/messages` | Customer Bearer | Path: `conversation_id`; JSON: `message` (1–4000), `stream` (bool) | `200` `{"conversation_id", "answer", "sources"}` or NDJSON stream |
| `DELETE` | `/conversations/{conversation_id}` | Customer Bearer | Path: `conversation_id` | `200` `{"deleted": true, "conversation_id"}` |
| `GET` | `/orders` | Customer Bearer | None | `200` list of owned `Order` dicts |
| `GET` | `/orders/{order_id}` | Customer Bearer | Path: `order_id` (trimmed & uppercased) | `200` owned `Order` dict |

#### Tickets (Customer, Reviewer, Admin) & FAQ Index
| Method | Endpoint | Access | Request Body / Params | Expected Success Response |
|---|---|---|---|---|
| `POST` | `/tickets` | Customer Bearer | JSON: `conversation_id`, `order_id` (opt) | `201` customer ticket dict (`decision`/`reply` hidden until published) |
| `GET` | `/tickets` | Customer Bearer | None | `200` list of owned customer ticket dicts |
| `GET` | `/tickets/{ticket_id}` | Customer Bearer | Path: `ticket_id` | `200` owned customer ticket dict |
| `GET` | `/reviewer/tickets` | Reviewer Bearer | Query: `status` (opt str), `assignment` (`all`\|`mine`\|`unassigned`) | `200` list of reviewer ticket dicts |
| `GET` | `/reviewer/tickets/{ticket_id}` | Reviewer Bearer | Path: `ticket_id` | `200` reviewer ticket dict + `messages` list |
| `PATCH` | `/reviewer/tickets/{ticket_id}` | Reviewer Bearer | JSON: `decision` (opt Literal), `draft_reply` (opt str, max 10000) | `200` updated reviewer ticket dict (`status: "in_review"`) |
| `POST` | `/reviewer/tickets/{ticket_id}/publish` | Reviewer Bearer | None | `200` published reviewer ticket dict |
| `GET` | `/admin/reviewers` | Admin Bearer | None | `200` list of `{"id", "name"}` for active reviewers |
| `GET` | `/admin/tickets` | Admin Bearer | Query: `status` (opt Literal), `reviewer_id` (opt str) | `200` list of reviewer ticket dicts |
| `GET` | `/admin/tickets/{ticket_id}` | Admin Bearer | Path: `ticket_id` | `200` reviewer ticket dict |
| `GET` | `/admin/conversations/{conversation_id}/messages` | Admin Bearer | Path: `conversation_id` | `200` list of message dicts |
| `PATCH` | `/admin/tickets/{ticket_id}/assign` | Admin Bearer | JSON: `reviewer_id` | `200` reviewer ticket dict |
| `PATCH` | `/admin/tickets/{ticket_id}` | Admin Bearer | JSON: `status` (opt), `decision` (opt), `published_reply` (opt, max 10000) | `200` reviewer ticket dict |
| `GET` | `/admin/tickets/{ticket_id}/audit` | Admin Bearer | Path: `ticket_id` | `200` chronological list of audit entries |
| `POST` | `/admin/faq-index` | Admin Bearer | Raw `text/csv` body (nonempty, <= 2 MB) | `200` ingestion summary dict |
| `POST` | `/admin/faq-index/reingest` | Admin Bearer | None | `200` ingestion summary dict |

### 4. Database Operations & Entities
SQLAlchemy models in `models/`:
1. `users` (`User`): `id`, `name` (unique), `email` (unique), `password_hash`, `role` (`"customer"` default, `"user"` on `/auth/register`, `"reviewer"`, `"admin"`), `is_active`, `created_at`.
2. `user_sessions` (`UserSession`): `id`, `user_id` (FK -> `users.id`), `token_hash` (unique SHA-256 of refresh token), `expires_at`, `revoked_at`, `created_at`.
3. `blacklisted_tokens` (`BlacklistedToken`): `token` (PK), `expires_at`.
4. `orders` (`Order`): `order_id` (PK), `customer_id` (FK -> `users.id`), `order_date`, `product_sku`, `product_name`, `quantity` (`> 0`), `unit_price` (`>= 0`), `order_total` (`>= 0`), `order_status`, `dispatched_date`, `estimated_delivery_date`, `delivered_date`.
5. `conversations` (`Conversation`): `id`, `customer_id` (FK -> `users.id`), `title`, `created_at`.
6. `messages` (`Message`): `id`, `conversation_id` (FK -> `conversations.id`), `sender` (`"customer"` / `"assistant"`), `content`, `intent`, `source_type`, `source_reference` (JSON list of FAQ article IDs), `thinking_json`, `created_at`.
7. `tickets` (`Ticket`): `id`, `customer_id` (FK -> `users.id`), `conversation_id` (FK -> `conversations.id`), `order_id` (FK -> `orders.order_id`, nullable), `assigned_reviewer_id` (FK -> `users.id`, nullable), `summary`, `status` (default `"queued"`), `decision`, `public_reply`, `reply_published_at`, `created_at`, `updated_at`, `resolved_at`.
8. `ticket_audit` (`TicketAudit`): `id`, `ticket_id` (FK -> `tickets.id`), `actor_id` (FK -> `users.id`), `action`, `changes` (JSON string), `created_at`.

### 5. Chatbot Workflow
1. Customer sends `POST /chat` or `POST /conversations/{id}/messages`.
2. `chat_service.py` validates active customer, strips message, loads conversation history (or creates `"New conversation"`), and runs LangGraph (`MemorySaver` in-process).
3. `input_route` checks:
   - `chat_closed` -> `"This chat has ended."`
   - `pending_ticket` -> `confirm_ticket` (accepts `yes`/`confirm` or `no`/`cancel`, ignoring `.! `). On `yes`/`confirm`, creates ticket + starts `review_graph` (which pauses at `interrupt` and is **not** resumed by any API route), sets `chat_closed = True`.
   - Otherwise -> `supervisor_node` (Gemini LLM with tool binding: `search_faq`, `lookup_order`, `list_orders`, `create_ticket`, or direct reply).
4. `format_result` formats tool output (using `format_with_llm` for FAQ matches, FAQ misses, and single order lookups; deterministic formatting for `list_orders` and lookup misses; appends `"Would you like human support?"` after `>= 2` consecutive lookup failures).
5. `chat_service.py` sets conversation title from the first customer message (truncated to 50 chars) and persists both `customer` and `assistant` messages in SQLite.

### 6. External Dependencies & Prerequisites
- **Google Gemini API (`GOOGLE_API_KEY`, `SUPPORT_LLM_MODEL`):** Required for `supervisor_node`, `format_with_llm`, and `gemini-embedding-001` in `semantic_retriever.py` / `faq_pipeline.py`.
- **ChromaDB (`App-Backend/data/faq_index`):** Vector store for semantic FAQ retrieval.
- **Environment Variables (`.env`):** `JWT_SECRET_KEY` (>= 32 chars, otherwise `RuntimeError`), `ADMIN_USERNAME` and `ADMIN_PASSWORD` (otherwise `503` on admin endpoints).

### 7. Implemented vs. Documented vs. Unverified Behavior
- **Implemented & Verified in Code:** All 37 routes listed above, Argon2 hashing, HS256 JWT + session/blacklist validation, role-based dependencies (`current_user`, `current_reviewer`, `current_admin`), least-busy reviewer assignment with SQLite writer lock, ticket draft/publish + audit trail, LangGraph chat + confirmation flow.
- **Documented Limitations (Confirmed in Code):**
  - `GET /admin/monitor` is a placeholder returning `{}`.
  - `review_graph` pauses at `interrupt()`, and no API route resumes it; reviewer workflow uses `/reviewer/tickets` instead.
  - `redact_message` in `agents/llm.py` exists but is not wired into `chat_service.py` or `graph.py`.
  - Admin `PATCH /admin/tickets/{ticket_id}` does not enforce a strict state transition graph.
- **Potential Edge Case / Unverified Behavior Observed:**
  - `DELETE /conversations/{conversation_id}` deletes `Message` rows and the `Conversation` row, but does **not** check for or delete referencing `Ticket` rows. With `PRAGMA foreign_keys=ON`, deleting a conversation that has a ticket will raise an unhandled `IntegrityError` (500).
  - `POST /chat` and `POST /conversations/{id}/messages` use `Field(min_length=1, max_length=4000)`, which passes `"   "` (whitespace-only) through Pydantic, then `chat_service` raises `ValueError("Message must not be empty")` -> mapped to HTTP `422`.
  - No explicit HTTP timeout is configured on `ChatGoogleGenerativeAI` in `config/genai.py` (relies on SDK defaults).

---

## PHASE 2: BLACK-BOX TESTING STRATEGY

All assertions in black-box testing focus strictly on **externally observable behavior** (HTTP status codes, JSON/NDJSON payloads, headers, and subsequent API reads) without inspecting internal functions or private variables.

| # | Technique | Brief Explanation | Project-Specific Example |
|---|---|---|---|
| 1 | **Equivalence Partitioning (EP)** | Divide inputs into valid and invalid classes where any member of a class should behave identically. | `POST /auth/register` `password`: Invalid class (`< 8` chars, e.g. `"abc1234"`) -> `422`; Valid class (`>= 8` chars, e.g. `"SecurePass1"`) -> `201`. |
| 2 | **Boundary Value Analysis (BVA)** | Test exact edges (min, min-1, max, max+1) of input constraints. | `POST /chat` `message` (`min_length=1, max_length=4000`): `0` chars (`""`) -> `422`, `1` char (`"a"`) -> `200`, `4000` chars -> `200`, `4001` chars -> `422`. |
| 3 | **Decision Table Testing** | Test combinations of conditions and their resulting actions. | `PATCH /reviewer/tickets/{id}`: (`assigned_reviewer_id == None` vs `self` vs `other`) × (`reply_published_at == None` vs `set`) × (`valid body` vs `empty/null`) -> `200`, `403`, `409`, or `422`. |
| 4 | **State Transition Testing** | Verify valid state changes and rejection of invalid transitions. | Ticket lifecycle: `queued`/`assigned` -> (reviewer `PATCH`) `in_review` -> (reviewer `POST /publish`) `pending_action`/`pending_customer`/`rejected` -> (subsequent `PATCH`) `409 Conflict`. |
| 5 | **Error Guessing** | Use QA experience to target likely failure modes. | Deleting a conversation (`DELETE /conversations/{id}`) that already has a linked support ticket (FK constraint risk), or passing whitespace-only strings `"   "` to `message` or `draft_reply`. |
| 6 | **Positive Testing** | Verify happy paths with valid credentials and payloads. | Register customer -> Login -> `POST /chat` -> `GET /orders` -> `POST /tickets` -> Reviewer claims & publishes -> Customer `GET /tickets/{id}` sees `reply`. |
| 7 | **Negative Testing** | Verify graceful rejection of malformed, unauthorized, or nonexistent inputs. | Customer token calling `GET /reviewer/tickets` -> `401`; missing `Authorization` header -> `401`; nonexistent `order_id` -> `404`. |
| 8 | **External Integration Testing** | Test API behavior with real SQLite persistence and external service boundaries (LLM/Chroma) via public endpoints. | Sending `POST /chat` with `stream: true` and verifying NDJSON `step` and `completed` events, then verifying persistence via `GET /conversations/{id}/messages`. |
| 9 | **End-to-End (E2E) Functional Testing** | Validate complete business journeys across roles from start to finish. | Customer asks chatbot for human support -> confirms `"yes"` -> ticket appears in `GET /reviewer/tickets` -> reviewer saves draft & publishes -> admin inspects `GET /admin/tickets/{id}/audit` -> customer sees published reply. |
