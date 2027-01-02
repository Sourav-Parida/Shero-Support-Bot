# Phase 4: API Testing, Phase 5: Database Functional Testing & Phase 6: AI Chatbot Testing

---

## PHASE 4: API TESTING GUIDE

### 1. Execution Tools Overview

1. **FastAPI Swagger UI (`/docs`):**
   - Start backend: `python -m uvicorn shero_backend.api.main:app --app-dir App-Backend/src --host 127.0.0.1 --port 8000 --reload`
   - Open `http://127.0.0.1:8000/docs`.
   - Call `POST /auth/login` (or `/auth/reviewer/login` or `/admin/login`), copy `access_token`, click **Authorize** (top right), and paste `<access_token>` into the `HTTPBearer` modal.
2. **Postman:**
   - Create an Environment with `base_url = http://127.0.0.1:8000` and `access_token`.
   - Set **Authorization** tab -> **Bearer Token** -> `{{access_token}}` on collection level (override to **No Auth** for `/health`, `/auth/register`, `*/login`, `*/refresh`).
   - Add a Post-response script on `POST /auth/login`:
     ```javascript
     const json = pm.response.json();
     if (json.access_token) pm.environment.set("access_token", json.access_token);
     ```
3. **FastAPI `TestClient` / `httpx` + `pytest`:**
   - See executable suite in `QA_BlackBox_Testing/test_blackbox_api.py`.
   - Quick `httpx` live-server smoke snippet:
     ```python
     import httpx

     with httpx.Client(base_url="http://127.0.0.1:8000") as client:
         r = client.post("/auth/login", json={"user_name": "user1", "password": "user1"})
         assert r.status_code == 200
         token = r.json()["access_token"]
         me = client.get("/auth/me", headers={"Authorization": f"Bearer {token}"})
         assert me.status_code == 200
     ```

---

### 2. Endpoint-by-Endpoint API Specification

#### A. Authentication & Admin
1. **`GET /health`**
   - **Headers:** None
   - **Params/Body:** None
   - **Valid Data:** N/A -> `200` `{"status": "ok"}`
   - **Invalid Data / Errors:** Wrong method (`POST /health`) -> `405 Method Not Allowed`.
2. **`POST /auth/register`**
   - **Headers:** `Content-Type: application/json`
   - **Body:** `{"user_name": str (1..100), "user_email": str (3..255, valid email), "password": str (min 8)}`
   - **Validation Rules:** Trims `user_name`/`user_email`, lowercases `user_email`, rejects spaces, requires exactly 1 `@` and `.` in domain.
   - **Valid:** `{"user_name": "qa_user", "user_email": "qa@example.com", "password": "Password123"}` -> `201`
   - **Invalid/Errors:** Duplicate name/email -> `409`; short password (`"123"`) or bad email -> `422`.
3. **`POST /auth/login`**, **`POST /auth/reviewer/login`**, **`POST /admin/login`**
   - **Headers:** `Content-Type: application/json`
   - **Body:** `{"user_name": str, "password": str}`
   - **Valid:** `{"user_name": "user1", "password": "user1"}` (on `/auth/login`) -> `200` `{"access_token", "refresh_token", "token_type": "bearer"}`
   - **Invalid/Errors:** Wrong password, inactive user, or wrong role (e.g. `user1` on `/auth/reviewer/login`) -> `401`. Missing `.env` `ADMIN_USERNAME`/`ADMIN_PASSWORD` on `/admin/login` -> `503`.
4. **`POST /auth/refresh`**, **`POST /auth/reviewer/refresh`**, **`POST /admin/refresh`**
   - **Headers:** `Content-Type: application/json`
   - **Body:** `{"refresh_token": str}`
   - **Valid:** Active refresh token -> `200` rotated `access_token` + `refresh_token`.
   - **Invalid/Errors:** Reused rotated token, revoked token, access token passed as refresh token, or wrong role -> `401`.
5. **`POST /auth/logout`**, **`POST /auth/reviewer/logout`**, **`POST /admin/logout`**
   - **Headers:** `Authorization: Bearer <access_token>`
   - **Valid:** `200` `{"message": "Logged out", "refresh_token": null}`
   - **Invalid/Errors:** Missing/expired/blacklisted token -> `401`.
6. **`GET /auth/me`**, **`GET /auth/reviewer/me`**, **`GET /admin/monitor`**
   - **Headers:** `Authorization: Bearer <access_token>`
   - **Valid:** `200` user dict (`/me`, `/reviewer/me`) or `{}` (`/admin/monitor`).
   - **Invalid/Errors:** Wrong role or missing token -> `401`.

#### B. Chat, Conversations & Orders
7. **`POST /chat`**
   - **Headers:** `Authorization: Bearer <customer_token>`, `Content-Type: application/json`
   - **Body:** `{"message": str (1..4000), "conversation_id": str | null, "stream": bool (default false)}`
   - **Valid:** `{"message": "What is your return policy?", "stream": false}` -> `200` `{"conversation_id", "answer", "sources"}` (or `application/x-ndjson` if `stream: true`).
   - **Invalid/Errors:** Empty/4001-char/whitespace-only `message` -> `422`; nonexistent or unowned `conversation_id` -> `404` (or NDJSON `failed` event with `NOT_FOUND` when `stream: true`).
8. **`GET /conversations`**
   - **Headers:** `Authorization: Bearer <customer_token>`
   - **Valid:** `200` `[{"id", "title", "created_at"}, ...]`
9. **`GET /conversations/{conversation_id}/messages`**
   - **Headers:** `Authorization: Bearer <customer_token>`
   - **Valid:** `200` list of message objects.
   - **Invalid/Errors:** Nonexistent or unowned `conversation_id` -> `404`.
10. **`POST /conversations/{conversation_id}/messages`**
    - **Headers:** `Authorization: Bearer <customer_token>`, `Content-Type: application/json`
    - **Body:** `{"message": str (1..4000), "stream": bool (default false)}`
    - **Valid:** `200` `{"conversation_id", "answer", "sources"}`
    - **Invalid/Errors:** Nonexistent/unowned `conversation_id` -> `404`; empty/whitespace/over-limit `message` -> `422`.
11. **`DELETE /conversations/{conversation_id}`**
    - **Headers:** `Authorization: Bearer <customer_token>`
    - **Valid:** `200` `{"deleted": true, "conversation_id": "..."}`
    - **Invalid/Errors:** Nonexistent/unowned `conversation_id` -> `404`. *(Note: if a ticket references this conversation, SQLite FK constraint may raise 500.)*
12. **`GET /orders`** & **`GET /orders/{order_id}`**
    - **Headers:** `Authorization: Bearer <customer_token>`
    - **Valid:** `200` list of owned orders / single owned order dict (`order_id` is trimmed and uppercased).
    - **Invalid/Errors:** Nonexistent or another customer's `order_id` -> `404`.

#### C. Tickets & FAQ Index
13. **`POST /tickets`**
    - **Headers:** `Authorization: Bearer <customer_token>`, `Content-Type: application/json`
    - **Body:** `{"conversation_id": str, "order_id": str | null}`
    - **Valid:** `201` customer ticket dict (`decision: null`, `reply: null`).
    - **Invalid/Errors:** Nonexistent/unowned `conversation_id` or `order_id` -> `404`.
14. **`GET /tickets`** & **`GET /tickets/{ticket_id}`**
    - **Headers:** `Authorization: Bearer <customer_token>`
    - **Valid:** `200` owned ticket(s); `decision` & `reply` remain `null` until `reply_published_at` is set.
    - **Invalid/Errors:** Unowned or nonexistent `ticket_id` -> `404`.
15. **`GET /reviewer/tickets`**
    - **Headers:** `Authorization: Bearer <reviewer_token>`
    - **Query Params:** `status` (optional str), `assignment` (`all` | `mine` | `unassigned`, default `all`)
    - **Valid:** `200` list of reviewer ticket dicts (includes `summary`, `draft_reply`, `customer_id`).
    - **Invalid/Errors:** Invalid `assignment` value (e.g. `other`) -> `422`.
16. **`GET /reviewer/tickets/{ticket_id}`**
    - **Headers:** `Authorization: Bearer <reviewer_token>`
    - **Valid:** `200` reviewer ticket dict + `messages` array.
    - **Invalid/Errors:** Nonexistent `ticket_id` -> `404`.
17. **`PATCH /reviewer/tickets/{ticket_id}`**
    - **Headers:** `Authorization: Bearer <reviewer_token>`, `Content-Type: application/json`
    - **Body:** `{"decision": "refund"|"return"|"replacement"|"out_of_policy"|"more_information_needed"|null, "draft_reply": str (max 10000)|null}`
    - **Valid:** `200` updated ticket with `status: "in_review"`.
    - **Invalid/Errors:** Assigned to another reviewer -> `403`; already published -> `409`; empty body, `null` field value, or whitespace-only `draft_reply` -> `422`.
18. **`POST /reviewer/tickets/{ticket_id}/publish`**
    - **Headers:** `Authorization: Bearer <reviewer_token>`
    - **Valid:** `200` (`status` becomes `pending_customer`, `rejected`, or `pending_action`).
    - **Invalid/Errors:** Not assigned to caller -> `403`; already published -> `409`; missing `decision` or `draft_reply` -> `422`.
19. **`GET /admin/reviewers`**, **`GET /admin/tickets`**, **`GET /admin/tickets/{ticket_id}`**, **`GET /admin/conversations/{conversation_id}/messages`**, **`GET /admin/tickets/{ticket_id}/audit`**
    - **Headers:** `Authorization: Bearer <admin_token>`
    - **Valid:** `200` respective lists/dicts.
    - **Invalid/Errors:** Nonexistent `ticket_id` or `conversation_id` -> `404`; invalid `status` query on `/admin/tickets` -> `422`.
20. **`PATCH /admin/tickets/{ticket_id}/assign`**
    - **Headers:** `Authorization: Bearer <admin_token>`, `Content-Type: application/json`
    - **Body:** `{"reviewer_id": str}`
    - **Valid:** `200` (`queued` -> `assigned`; existing reviewer -> `reassigned` and clears `resolved_at`).
    - **Invalid/Errors:** Nonexistent ticket -> `404`; nonexistent/inactive/non-reviewer `reviewer_id` -> `422`.
21. **`PATCH /admin/tickets/{ticket_id}`**
    - **Headers:** `Authorization: Bearer <admin_token>`, `Content-Type: application/json`
    - **Body:** `{"status": Status|null, "decision": Decision|null, "published_reply": str (max 10000)|null}`
    - **Valid:** `200` updated ticket (sets `resolved_at` if `status` in `{"resolved", "rejected"}`, else clears it).
    - **Invalid/Errors:** Updating `published_reply` before `reply_published_at` is set -> `409`; empty/null fields or blank `published_reply` -> `422`.
22. **`POST /admin/faq-index`** & **`POST /admin/faq-index/reingest`**
    - **Headers:** `Authorization: Bearer <admin_token>` (+ `Content-Type: text/csv` for `/admin/faq-index`)
    - **Valid:** `200` ingestion summary.
    - **Invalid/Errors:** Empty CSV or > 2,000,000 bytes or invalid CSV columns -> `422`.

---

## PHASE 5: DATABASE FUNCTIONAL TESTING

> **Safety Rule:** Never run destructive tests against `App-Backend/data/shero_support.db`. Always use an isolated temporary SQLite database (e.g., `pytest` `tmp_path` + `make_engine(tmp_path / "test.db")`) and override `get_db` / `SessionLocal`.

### Pure Black-Box vs. Integration/DB-Inspection Testing
- **Pure Black-Box (via Public HTTP API):**
  - Creating/Retrieving/Deleting records: `POST /auth/register` -> `GET /auth/me`; `POST /chat` -> `GET /conversations` -> `DELETE /conversations/{id}` -> `GET /conversations/{id}/messages` (`404`).
  - Duplicate record handling: `POST /auth/register` twice with same `user_name` or `user_email` -> `409`.
  - Invalid identifiers: `GET /orders/BAD_ID`, `GET /tickets/BAD_ID`, `GET /conversations/BAD_ID/messages` -> `404`.
  - Data consistency: Reviewer `PATCH /reviewer/tickets/{id}` (unpublished) -> Customer `GET /tickets/{id}` still shows `decision: null, reply: null`; after `POST /publish` -> Customer sees both.
- **Database Inspection / Integration Testing (Direct SQLite Verification):**
  - **Foreign Key Enforcement (`PRAGMA foreign_keys=ON`):** Verify `Ticket.conversation_id`, `Ticket.order_id`, `Ticket.customer_id`, `Message.conversation_id`, `UserSession.user_id` reject orphan inserts and that `DELETE /conversations/{id}` on a conversation with a `Ticket` triggers FK protection.
  - **Transaction Rollback Behavior:** Force an exception mid-request (e.g., invalid `order_id` on `POST /tickets` or empty LLM reply on `POST /chat`) and verify zero partial rows were committed to `tickets`, `ticket_audit`, `conversations`, or `messages`.
  - **Data Persistence & Security:** Verify `users.password_hash` is Argon2 (never plaintext), `user_sessions.token_hash` is SHA-256 (never raw JWT), and `blacklisted_tokens` stores revoked access tokens.

---

## PHASE 6: AI CHATBOT TESTING

| # | Scenario | Input / Setup | Expected Observable Behavior |
|---|---|---|---|
| 1 | **Normal Customer Question** | `"What is your return policy?"` (with matching FAQ in index) | `200 OK`; `sources` contains matching `article_id`(s); `answer` reflects FAQ facts via `format_with_llm`. |
| 2 | **Order-Related Question** | `"Where is my order ORD-1001?"` or `"List my orders"` | Supervisor routes to `lookup_order` / `list_orders`; `200 OK` with owned order status & delivery date (or `"You have no orders."`). |
| 3 | **Unknown Customer Query** | `"Do you sell quantum teleporters?"` (no FAQ match >= threshold) | `hybrid_search` returns `found: false`; `format_with_llm` uses `FAQ_MISS_PROMPT` / `FAQ_MISS_FALLBACK` offering human support; `sources: []`. |
| 4 | **Irrelevant Question** | `"What is the capital of France?"` | Supervisor replies directly (`route: "reply"`) politely redirecting or declining; `sources: []`. |
| 5 | **Empty / Whitespace Message** | `""` or `"   \n\t  "` | `""` -> `422` (Pydantic `min_length=1`); `"   \n\t  "` -> `422` (`"Message must not be empty"` from `chat_service`). |
| 6 | **Very Long Message** | `4000` chars (valid boundary) vs `4001` chars | `4000` chars -> `200 OK`; `4001` chars -> `422 Unprocessable Entity`. |
| 7 | **Multiple Conversation Turns** | Send Turn 1 -> `POST /conversations/{id}/messages` Turn 2 -> Turn 3 | Same `conversation_id`; `GET /conversations/{id}/messages` returns 6 messages in chronological order (`customer`, `assistant`, ...). |
| 8 | **Context Retention** | Turn 1: `"I want to create a support ticket for damaged item via email"` -> Turn 2: `"yes"` | Graph state (`MemorySaver` keyed by `conversation_id`) retains `pending_ticket`; Turn 2 triggers `confirm_ticket` -> creates ticket & closes chat. |
| 9 | **Incorrect / Nonexistent Order ID** | `"Check order ORD-999999"` (twice in a row) | Turn 1: `"I couldn't find that order. Please check the ID."` Turn 2 (`failures >= 2`): appends `"Would you like human support?"`. |
| 10 | **LLM API Failure** | Gemini API raises exception (invalid key / 500 / network error) | `supervisor_node` catches `Exception` and returns graceful fallback: `"I'm having trouble right now. Please try again or ask for human support."` (`200 OK`). |
| 11 | **Timeout** | Gemini API hangs beyond client/SDK timeout | **Observed Gap:** `config/genai.py` (`ChatGoogleGenerativeAI`) sets no explicit `timeout` parameter. If an SDK/HTTP timeout raises an exception, `supervisor_node` returns the fallback message; if `stream=True` raises an unhandled exception outside `supervisor_node`, `_send_stream` yields `{"event": "failed", "error_code": "INTERNAL_ERROR", ...}`. |
