# Phase 3: Detailed Black-Box Test Cases

All test cases below are derived strictly from the implemented routes, Pydantic schemas, SQLAlchemy models, and LangGraph workflows.

---

## A. Positive Test Cases

### TC-POS-001: Register New Customer Account
- **Test Case ID:** TC-POS-001
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Customer Registration (`POST /auth/register`)
- **Test Scenario:** Register a new customer with valid `user_name`, `user_email`, and `password`.
- **Testing Technique:** Positive Testing, Equivalence Partitioning
- **Priority:** High
- **Preconditions:** Server is running; `alice_qa` and `alice.qa@example.com` do not exist.
- **Test Data:** `{"user_name": "  alice_qa  ", "user_email": "  ALICE.QA@EXAMPLE.COM  ", "password": "Password123!"}`
- **Execution Steps:** Send `POST /auth/register` with JSON body.
- **Expected HTTP Status:** `201 Created`
- **Expected Response:** JSON with `id`, `user_name: "alice_qa"`, `user_email: "alice.qa@example.com"`, `role: "user"`, `is_active: true`, `created_at` (no `password_hash`).
- **Expected Database/Business Outcome:** New row created in `users` with trimmed name, lowercased email, Argon2 password hash, and `role="user"`.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-POS-002: Customer Login & Profile Retrieval
- **Test Case ID:** TC-POS-002
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Customer Login & Profile (`POST /auth/login`, `GET /auth/me`)
- **Test Scenario:** Log in with valid customer credentials and fetch own profile using access token.
- **Testing Technique:** Positive Testing
- **Priority:** High
- **Preconditions:** Active customer `user1` exists with password `user1`.
- **Test Data:** `{"user_name": "user1", "password": "user1"}`
- **Execution Steps:**
  1. Send `POST /auth/login` with credentials.
  2. Send `GET /auth/me` with `Authorization: Bearer <access_token>`.
- **Expected HTTP Status:** `200 OK` for both requests.
- **Expected Response:** Step 1 returns `{"access_token", "refresh_token", "token_type": "bearer"}`. Step 2 returns `user1` profile without `password_hash`.
- **Expected Database/Business Outcome:** Active `user_sessions` row created with SHA-256 `token_hash` of `refresh_token`.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-POS-003: Health Check Endpoint
- **Test Case ID:** TC-POS-003
- **Module Name:** Core API (`main.py`)
- **Feature:** Health Check (`GET /health`)
- **Test Scenario:** Verify unauthenticated health check returns service status.
- **Testing Technique:** Positive Testing
- **Priority:** High
- **Preconditions:** FastAPI backend is running.
- **Test Data:** None
- **Execution Steps:** Send `GET /health`.
- **Expected HTTP Status:** `200 OK`
- **Expected Response:** `{"status": "ok"}`
- **Expected Database/Business Outcome:** None (read-only).
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-POS-004: List and Read Owned Orders (Case-Insensitive ID)
- **Test Case ID:** TC-POS-004
- **Module Name:** Orders (`main.py`, `order_service.py`)
- **Feature:** Order Lookup (`GET /orders`, `GET /orders/{order_id}`)
- **Test Scenario:** Authenticated customer lists orders and reads one owned order using lowercase/spaced ID.
- **Testing Technique:** Positive Testing, Equivalence Partitioning
- **Priority:** High
- **Preconditions:** Customer `user1` is logged in and owns at least one order (e.g., `ORD-1001`).
- **Test Data:** `order_id = "  ord-1001  "` (adjust to an actual seeded order ID owned by `user1`).
- **Execution Steps:**
  1. Send `GET /orders` with Bearer token.
  2. Pick an owned `order_id` from step 1, send `GET /orders/<lowercase_order_id>` with Bearer token.
- **Expected HTTP Status:** `200 OK`
- **Expected Response:** Step 1 returns list of owned orders. Step 2 returns matching order JSON.
- **Expected Database/Business Outcome:** No database mutations.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-POS-005: Create Support Ticket via API
- **Test Case ID:** TC-POS-005
- **Module Name:** Tickets (`tickets.py`, `customer_ticket_service.py`)
- **Feature:** Customer Ticket Creation (`POST /tickets`)
- **Test Scenario:** Customer creates a ticket from an owned conversation and optional owned order.
- **Testing Technique:** Positive Testing
- **Priority:** High
- **Preconditions:** Customer logged in, owns a conversation with >= 1 message, and (optionally) an owned `order_id`.
- **Test Data:** `{"conversation_id": "<owned_conv_id>", "order_id": null}`
- **Execution Steps:** Send `POST /tickets` with Bearer token and JSON body.
- **Expected HTTP Status:** `201 Created`
- **Expected Response:** Ticket JSON with `status` (`"assigned"` if active reviewer exists, else `"queued"`), `decision: null`, `reply: null`, `reply_published_at: null`.
- **Expected Database/Business Outcome:** Row inserted in `tickets` with generated summary and least-busy active reviewer (if any); `"created"` and `"assigned"` (or `"assignment_unavailable"`) rows inserted in `ticket_audit`.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-POS-006: Reviewer Claims, Drafts, and Publishes Ticket Reply
- **Test Case ID:** TC-POS-006
- **Module Name:** Reviewer Tickets (`tickets.py`)
- **Feature:** Reviewer Draft & Publish (`PATCH /reviewer/tickets/{id}`, `POST /reviewer/tickets/{id}/publish`)
- **Test Scenario:** Assigned (or claiming) reviewer saves decision + draft reply, then publishes it.
- **Testing Technique:** Positive Testing, State Transition Testing
- **Priority:** High
- **Preconditions:** Reviewer logged in via `POST /auth/reviewer/login`; ticket is unassigned or assigned to this reviewer and unpublished.
- **Test Data:** `PATCH`: `{"decision": "refund", "draft_reply": "Approved for full refund."}`
- **Execution Steps:**
  1. `PATCH /reviewer/tickets/{ticket_id}` with reviewer Bearer token.
  2. `POST /reviewer/tickets/{ticket_id}/publish` with reviewer Bearer token.
  3. Customer calls `GET /tickets/{ticket_id}`.
- **Expected HTTP Status:** `200 OK` for all three.
- **Expected Response:** Step 1: `status: "in_review"`, `decision: "refund"`, `draft_reply: "Approved for full refund."`. Step 2: `status: "pending_action"`, `reply_published_at` populated. Step 3: Customer now sees `decision: "refund"` and `reply: "Approved for full refund."`.
- **Expected Database/Business Outcome:** `tickets` updated; `ticket_audit` records `draft_saved` and `published`.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

---

## B. Negative Test Cases

### TC-NEG-001: Duplicate Registration (Username or Email)
- **Test Case ID:** TC-NEG-001
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Customer Registration (`POST /auth/register`)
- **Test Scenario:** Attempt to register with an already-registered `user_name` or `user_email`.
- **Testing Technique:** Negative Testing
- **Priority:** High
- **Preconditions:** `user1` already exists in `users`.
- **Test Data:** `{"user_name": "user1", "user_email": "new_unique@example.com", "password": "Password123!"}`
- **Execution Steps:** Send `POST /auth/register`.
- **Expected HTTP Status:** `409 Conflict`
- **Expected Response:** `{"detail": "User name or email already registered"}`
- **Expected Database/Business Outcome:** No duplicate user created.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-NEG-002: Missing Mandatory Fields & Invalid Email Format
- **Test Case ID:** TC-NEG-002
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Customer Registration (`POST /auth/register`)
- **Test Scenario:** Submit registration with invalid email (no `@` or `.` or contains space) or missing `password`.
- **Testing Technique:** Negative Testing, Equivalence Partitioning
- **Priority:** Medium
- **Preconditions:** Server is running.
- **Test Data:** `{"user_name": "bob", "user_email": "not-an-email", "password": "Password123!"}`
- **Execution Steps:** Send `POST /auth/register`.
- **Expected HTTP Status:** `422 Unprocessable Entity`
- **Expected Response:** Pydantic validation error detailing `Invalid email address`.
- **Expected Database/Business Outcome:** No user created.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-NEG-003: Cross-Role Authorization Rejection
- **Test Case ID:** TC-NEG-003
- **Module Name:** Authentication & Authorization (`auth.py`, `tickets.py`, `admin_tickets.py`)
- **Feature:** Role-Based Access Control
- **Test Scenario:** Customer bearer token used on reviewer/admin endpoints; reviewer token used on customer endpoints.
- **Testing Technique:** Negative Testing, Error Guessing
- **Priority:** High
- **Preconditions:** Valid customer token and valid reviewer token obtained.
- **Test Data:** Customer Bearer token -> `GET /reviewer/tickets`, `GET /admin/tickets`.
- **Execution Steps:** Send `GET /reviewer/tickets` and `GET /admin/tickets` with customer Bearer token.
- **Expected HTTP Status:** `401 Unauthorized`
- **Expected Response:** `{"detail": "Invalid or expired credentials"}` with `WWW-Authenticate: Bearer`.
- **Expected Database/Business Outcome:** No data exposed or modified.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-NEG-004: Access Another Customer's Conversation or Order
- **Test Case ID:** TC-NEG-004
- **Module Name:** Chat & Orders (`chat.py`, `main.py`)
- **Feature:** Ownership Isolation
- **Test Scenario:** `user2` attempts to read `user1`'s conversation messages or order.
- **Testing Technique:** Negative Testing
- **Priority:** High
- **Preconditions:** `user1` owns `<conv_id_1>` and `<order_id_1>`; `user2` is logged in.
- **Test Data:** `user2` Bearer token, `conv_id_1`, `order_id_1`.
- **Execution Steps:**
  1. `GET /conversations/<conv_id_1>/messages` as `user2`.
  2. `GET /orders/<order_id_1>` as `user2`.
- **Expected HTTP Status:** `404 Not Found`
- **Expected Response:** `{"detail": "Conversation not found"}` / `{"detail": "Order not found"}`
- **Expected Database/Business Outcome:** No cross-tenant data leakage.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-NEG-005: Reviewer Edits Ticket Assigned to Another Reviewer or Already Published
- **Test Case ID:** TC-NEG-005
- **Module Name:** Reviewer Tickets (`tickets.py`)
- **Feature:** Reviewer Draft Protection (`PATCH /reviewer/tickets/{id}`)
- **Test Scenario:** (a) `reviewer2` tries to `PATCH` a ticket assigned to `reviewer1`; (b) `reviewer1` tries to `PATCH` after publishing.
- **Testing Technique:** Negative Testing, Decision Table Testing
- **Priority:** High
- **Preconditions:** Ticket assigned to `reviewer1`; for (b), ticket is already published.
- **Test Data:** `{"decision": "out_of_policy", "draft_reply": "Updated text"}`
- **Execution Steps:**
  - (a) `PATCH /reviewer/tickets/{id}` as `reviewer2`.
  - (b) `PATCH /reviewer/tickets/{id}` as `reviewer1` after `POST /publish`.
- **Expected HTTP Status:** (a) `403 Forbidden`; (b) `409 Conflict`
- **Expected Response:** (a) `{"detail": "Ticket is assigned to another reviewer"}`; (b) `{"detail": "Reply is already published"}`
- **Expected Database/Business Outcome:** Ticket remains unchanged.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-NEG-006: Use Blacklisted Access Token After Logout
- **Test Case ID:** TC-NEG-006
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Session Revocation (`POST /auth/logout`)
- **Test Scenario:** Customer logs out, then reuses the old `access_token` on `GET /auth/me` and old `refresh_token` on `POST /auth/refresh`.
- **Testing Technique:** Negative Testing, State Transition Testing
- **Priority:** High
- **Preconditions:** Customer logged in with `access_token` and `refresh_token`.
- **Test Data:** Revoked `access_token` and `refresh_token`.
- **Execution Steps:**
  1. `POST /auth/logout` with `access_token`.
  2. `GET /auth/me` with same `access_token`.
  3. `POST /auth/refresh` with same `refresh_token`.
- **Expected HTTP Status:** Step 1: `200 OK`; Steps 2 & 3: `401 Unauthorized`
- **Expected Response:** Step 1: `{"message": "Logged out", "refresh_token": null}`. Steps 2 & 3: `{"detail": "Invalid or expired credentials"}`.
- **Expected Database/Business Outcome:** `blacklisted_tokens` contains `access_token`; `user_sessions.revoked_at` is set.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

---

## C. Boundary Test Cases

### TC-BND-001: Chat Message Length Boundaries (0, 1, Whitespace, 4000, 4001)
- **Test Case ID:** TC-BND-001
- **Module Name:** Chat (`chat.py`)
- **Feature:** Message Validation (`POST /chat`)
- **Test Scenario:** Test exact boundaries of `ChatRequest.message` (`min_length=1, max_length=4000`) and whitespace-only input.
- **Testing Technique:** Boundary Value Analysis
- **Priority:** High
- **Preconditions:** Customer logged in.
- **Test Data:**
  - Case A: `""` (0 chars)
  - Case B: `"   "` (3 spaces)
  - Case C: `"a"` (1 char)
  - Case D: `"x" * 4000` (4000 chars)
  - Case E: `"x" * 4001` (4001 chars)
- **Execution Steps:** Send `POST /chat` for each case.
- **Expected HTTP Status:**
  - Cases A, B, E: `422 Unprocessable Entity`
  - Cases C, D: `200 OK`
- **Expected Response:** A & E: Pydantic validation error. B: `{"detail": "Message must not be empty"}`. C & D: `{"conversation_id", "answer", "sources"}`.
- **Expected Database/Business Outcome:** Invalid requests do not create conversations or messages.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** We are perfroming the blank space validation only from frontend

### TC-BND-002: Registration Password & Username Boundaries
- **Test Case ID:** TC-BND-002
- **Module Name:** Authentication (`auth.py`)
- **Feature:** Registration Validation (`POST /auth/register`)
- **Test Scenario:** Test `password` length 7 vs 8, and `user_name` length 100 vs 101.
- **Testing Technique:** Boundary Value Analysis
- **Priority:** Medium
- **Preconditions:** Server is running.
- **Test Data:**
  - Password 7 chars: `"1234567"` -> `422`
  - Password 8 chars: `"12345678"` -> `201`
  - Username 101 chars: `"u" * 101` -> `422`
- **Execution Steps:** Send `POST /auth/register` for each case.
- **Expected HTTP Status:** `422` for 7-char password and 101-char username; `201` for 8-char password.
- **Expected Response:** Pydantic validation error for invalid cases; user JSON for valid case.
- **Expected Database/Business Outcome:** Only valid boundary user persisted.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-BND-003: FAQ CSV Upload Size & Empty Content Boundary
- **Test Case ID:** TC-BND-003
- **Module Name:** FAQ Index (`faq_index.py`)
- **Feature:** Admin FAQ Ingestion (`POST /admin/faq-index`)
- **Test Scenario:** Test empty/whitespace CSV and payload > 2,000,000 bytes.
- **Testing Technique:** Boundary Value Analysis
- **Priority:** Medium
- **Preconditions:** Admin logged in.
- **Test Data:**
  - Case A: `"   "` (`Content-Type: text/csv`)
  - Case B: `"a" * 2_000_001` (`Content-Type: text/csv`)
- **Execution Steps:** Send `POST /admin/faq-index` with admin Bearer token.
- **Expected HTTP Status:** `422 Unprocessable Entity`
- **Expected Response:** `{"detail": "Provide a nonempty CSV under 2 MB"}`
- **Expected Database/Business Outcome:** Existing Chroma FAQ index remains untouched.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

---

## D. Workflow Test Cases

### TC-WFL-001: End-to-End Customer Registration, Session Rotation & Logout
- **Test Case ID:** TC-WFL-001
- **Module Name:** Authentication (`auth.py`)
- **Feature:** User Creation & Session Management
- **Test Scenario:** Register -> Login -> Refresh Token Rotation -> Verify old refresh token rejected -> Logout.
- **Testing Technique:** End-to-End Functional Testing, State Transition Testing
- **Priority:** High
- **Preconditions:** Clean test user credentials.
- **Test Data:** `user_name: "wf_user"`, `user_email: "wf@example.com"`, `password: "WfPass123!"`
- **Execution Steps:**
  1. `POST /auth/register`
  2. `POST /auth/login` -> capture `access_1`, `refresh_1`
  3. `POST /auth/refresh` with `refresh_1` -> capture `access_2`, `refresh_2`
  4. `POST /auth/refresh` with old `refresh_1` (expect `401`)
  5. `POST /auth/logout` with `access_2`
- **Expected HTTP Status:** Steps 1: `201`; Steps 2, 3, 5: `200`; Step 4: `401`
- **Expected Response:** Valid tokens on login/refresh; `401` on reused rotated refresh token; `"Logged out"` on logout.
- **Expected Database/Business Outcome:** `user_sessions.token_hash` updated on refresh, `revoked_at` set on logout.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-WFL-002: End-to-End Conversation Creation, Multi-Turn Chat & History Retrieval
- **Test Case ID:** TC-WFL-002
- **Module Name:** Chat (`chat.py`, `chat_service.py`)
- **Feature:** Conversation Creation, Messaging & History
- **Test Scenario:** Start chat without `conversation_id`, send a follow-up to `POST /chat` with `conversation_id`, verify conversation list and message history order.
- **Testing Technique:** End-to-End Functional Testing
- **Priority:** High
- **Preconditions:** Customer logged in; LLM/FAQ available (or mocked in test env).
- **Test Data:** Turn 1: `"What is your return policy?"`; Turn 2: `"How many days do I have?"`
- **Execution Steps:**
  1. `POST /chat` with Turn 1 -> capture `conversation_id`.
  2. `POST /chat` with `conversation_id` with Turn 2.
  3. `GET /conversations` -> verify conversation appears with title derived from Turn 1.
  4. `GET /conversations/{conversation_id}/messages` -> verify 4 messages in chronological order (`customer`, `assistant`, `customer`, `assistant`).
- **Expected HTTP Status:** `200 OK` for all steps.
- **Expected Response:** Assistant answers returned; history contains all 4 messages with `steps` and `seconds`.
- **Expected Database/Business Outcome:** 1 `conversations` row and 4 `messages` rows persisted.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A

### TC-WFL-003: Chatbot Ticket Escalation & Confirmation Workflow
- **Test Case ID:** TC-WFL-003
- **Module Name:** Chat & Tickets (`graph.py`, `tickets.py`)
- **Feature:** In-Chat Ticket Creation & Closure
- **Test Scenario:** Customer asks chatbot for human support -> chatbot drafts ticket -> customer replies `"yes"` -> chat closes -> ticket visible in `GET /tickets` -> follow-up message gets `"This chat has ended."`.
- **Testing Technique:** End-to-End Functional Testing, State Transition Testing
- **Priority:** High
- **Preconditions:** Customer logged in; active reviewer exists (or none for `queued`).
- **Test Data:** Turn 1: `"I want to open a support ticket for a damaged item via email"`; Turn 2: `"yes"`; Turn 3: `"Hello?"`
- **Execution Steps:**
  1. `POST /chat` with Turn 1 -> verify prompt asks to reply `yes` or `no`.
  2. `POST /chat` with `conversation_id` with `"yes"`.
  3. `GET /tickets` -> verify newly created ticket appears.
  4. `POST /chat` with `conversation_id` with `"Hello?"`.
- **Expected HTTP Status:** `200 OK`
- **Expected Response:** Step 2: `"Ticket tkt_... was forwarded for human review. This chat has ended."` Step 4: `"This chat has ended."`
- **Expected Database/Business Outcome:** Ticket created in `tickets` with `ticket_audit` entries.
- **Actual Result:** Not executed
- **Status (Pass/Fail/Blocked/Not Run):** Not Run
- **Defect ID:** N/A
