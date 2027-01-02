"""Positive Black-Box Test Cases (TC-POS-001 to TC-POS-006).

Section Description:
    Verifies happy-path API behavior across authentication, health check,
    order lookup, ticket creation, and reviewer draft/publish workflows.
"""

from conftest import auth_header, login


def test_tc_pos_001_register_customer(test_env):
    """TC-POS-001: Register a new customer account.

    What we are testing:
        POST /auth/register with valid, padded username and uppercase email.
    Input:
        user_name="  alice_qa  ", user_email="  ALICE.QA@EXAMPLE.COM  ", password="Password123!"
    Expected Result:
        HTTP 201; trimmed user_name="alice_qa", lowercased user_email="alice.qa@example.com",
        role="user", is_active=True, and no password_hash in response.
    """
    client, _ = test_env
    resp = client.post("/auth/register", json={
        "user_name": "  alice_qa  ",
        "user_email": "  ALICE.QA@EXAMPLE.COM  ",
        "password": "Password123!",
    })
    assert resp.status_code == 201
    data = resp.json()
    assert data["user_name"] == "alice_qa"
    assert data["user_email"] == "alice.qa@example.com"
    assert data["role"] == "user"
    assert data["is_active"] is True
    assert "password_hash" not in data


def test_tc_pos_002_login_and_profile(test_env):
    """TC-POS-002: Customer login and profile retrieval.

    What we are testing:
        POST /auth/login followed by GET /auth/me using the returned access token.
    Input:
        user_name="user1", password="user1"
    Expected Result:
        HTTP 200 on both; login returns access_token, refresh_token, token_type="bearer";
        /auth/me returns user1 profile without password_hash.
    """
    client, _ = test_env
    tokens = login(client, "/auth/login", "user1", "user1")
    assert tokens["token_type"] == "bearer"
    assert tokens["access_token"]
    assert tokens["refresh_token"]

    me = client.get("/auth/me", headers=auth_header(tokens["access_token"]))
    assert me.status_code == 200
    profile = me.json()
    assert profile["user_name"] == "user1"
    assert "password_hash" not in profile


def test_tc_pos_003_health_check(test_env):
    """TC-POS-003: Public health check endpoint.

    What we are testing:
        GET /health without authentication.
    Input:
        No headers or body.
    Expected Result:
        HTTP 200 with {"status": "ok"}.
    """
    client, _ = test_env
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_tc_pos_004_list_and_read_owned_order(test_env):
    """TC-POS-004: List owned orders and read one order case-insensitively.

    What we are testing:
        GET /orders and GET /orders/{order_id} with whitespace and lowercase ID.
    Input:
        Customer user1 token; order_id="  ord-1001  "
    Expected Result:
        HTTP 200 on both; list contains ORD-1001; detail returns ORD-1001.
    """
    client, _ = test_env
    tok = login(client, "/auth/login", "user1", "user1")["access_token"]

    orders = client.get("/orders", headers=auth_header(tok))
    assert orders.status_code == 200
    assert any(o["order_id"] == "ORD-1001" for o in orders.json())

    detail = client.get("/orders/  ord-1001  ", headers=auth_header(tok))
    assert detail.status_code == 200
    assert detail.json()["order_id"] == "ORD-1001"


def test_tc_pos_005_create_support_ticket(test_env, monkeypatch):
    """TC-POS-005: Create a support ticket from an owned conversation.

    What we are testing:
        POST /tickets with an owned conversation_id and null order_id.
    Input:
        conversation_id from POST /chat, order_id=None
    Expected Result:
        HTTP 201; status="assigned" (active reviewers exist), decision=None, reply=None,
        reply_published_at=None.
    """
    client, _ = test_env
    tok = login(client, "/auth/login", "user1", "user1")["access_token"]

    class StubLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("offline")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: StubLLM())
    conv_id = client.post("/chat", json={"message": "Need help"}, headers=auth_header(tok)).json()["conversation_id"]

    tkt = client.post("/tickets", json={"conversation_id": conv_id, "order_id": None}, headers=auth_header(tok))
    assert tkt.status_code == 201
    body = tkt.json()
    assert body["status"] == "assigned"
    assert body["decision"] is None
    assert body["reply"] is None
    assert body["reply_published_at"] is None


def test_tc_pos_006_reviewer_claim_draft_publish(test_env, monkeypatch):
    """TC-POS-006: Reviewer saves draft and publishes reply; customer sees published reply.

    What we are testing:
        PATCH /reviewer/tickets/{id}, POST /reviewer/tickets/{id}/publish, and GET /tickets/{id}.
    Input:
        decision="refund", draft_reply="Approved for full refund."
    Expected Result:
        PATCH -> HTTP 200 (status="in_review");
        POST /publish -> HTTP 200 (status="pending_action", reply_published_at set);
        Customer GET /tickets/{id} -> HTTP 200 with decision="refund" and reply="Approved for full refund.".
    """
    client, _ = test_env
    u1_tok = login(client, "/auth/login", "user1", "user1")["access_token"]
    r1_tok = login(client, "/auth/reviewer/login", "reviewer1", "reviewer1")["access_token"]
    r2_tok = login(client, "/auth/reviewer/login", "reviewer2", "reviewer2")["access_token"]
    adm_tok = login(client, "/admin/login", "qa_admin", "QaAdminPass123!")["access_token"]

    class StubLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("offline")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: StubLLM())
    conv_id = client.post("/chat", json={"message": "Refund request"}, headers=auth_header(u1_tok)).json()["conversation_id"]
    tkt_id = client.post("/tickets", json={"conversation_id": conv_id, "order_id": None}, headers=auth_header(u1_tok)).json()["id"]

    assigned_id = client.get(f"/admin/tickets/{tkt_id}", headers=auth_header(adm_tok)).json()["assigned_reviewer_id"]
    rev_tok = r1_tok if assigned_id == "rev_1" else r2_tok

    draft = client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"decision": "refund", "draft_reply": "Approved for full refund."},
        headers=auth_header(rev_tok),
    )
    assert draft.status_code == 200
    assert draft.json()["status"] == "in_review"

    pub = client.post(f"/reviewer/tickets/{tkt_id}/publish", headers=auth_header(rev_tok))
    assert pub.status_code == 200
    assert pub.json()["status"] == "pending_action"
    assert pub.json()["reply_published_at"] is not None

    cust_view = client.get(f"/tickets/{tkt_id}", headers=auth_header(u1_tok))
    assert cust_view.status_code == 200
    assert cust_view.json()["decision"] == "refund"
    assert cust_view.json()["reply"] == "Approved for full refund."
