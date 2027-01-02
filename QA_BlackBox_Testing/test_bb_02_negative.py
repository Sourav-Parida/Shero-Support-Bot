"""Negative Black-Box Test Cases (TC-NEG-001 to TC-NEG-006).

Section Description:
    Verifies error handling, validation rejections, role-based access control,
    cross-customer isolation, reviewer conflict rules, and token blacklisting.
"""

from conftest import auth_header, login


def test_tc_neg_001_duplicate_registration(test_env):
    """TC-NEG-001: Reject registration with an existing username.

    What we are testing:
        POST /auth/register duplicate username conflict handling.
    Input:
        user_name="user1", user_email="new_unique@example.com", password="Password123!"
    Expected Result:
        HTTP 409 with detail="User name or email already registered".
    """
    client, _ = test_env
    resp = client.post("/auth/register", json={
        "user_name": "user1",
        "user_email": "new_unique@example.com",
        "password": "Password123!",
    })
    assert resp.status_code == 409
    assert resp.json()["detail"] == "User name or email already registered"


def test_tc_neg_002_invalid_email_and_missing_fields(test_env):
    """TC-NEG-002: Reject invalid email format and missing mandatory fields.

    What we are testing:
        POST /auth/register Pydantic schema and email validator.
    Input:
        (a) user_email="not-an-email"; (b) missing password field.
    Expected Result:
        HTTP 422 Unprocessable Entity on both.
    """
    client, _ = test_env
    bad_email = client.post("/auth/register", json={
        "user_name": "bob",
        "user_email": "not-an-email",
        "password": "Password123!",
    })
    assert bad_email.status_code == 422

    missing_pw = client.post("/auth/register", json={
        "user_name": "bob",
        "user_email": "bob@example.com",
    })
    assert missing_pw.status_code == 422


def test_tc_neg_003_cross_role_authorization_rejection(test_env):
    """TC-NEG-003: Reject customer token on reviewer and admin endpoints.

    What we are testing:
        Role isolation on GET /reviewer/tickets and GET /admin/tickets.
    Input:
        Valid customer (user1) Bearer access_token.
    Expected Result:
        HTTP 401 Unauthorized on both endpoints.
    """
    client, _ = test_env
    u1_tok = login(client, "/auth/login", "user1", "user1")["access_token"]
    assert client.get("/reviewer/tickets", headers=auth_header(u1_tok)).status_code == 401
    assert client.get("/admin/tickets", headers=auth_header(u1_tok)).status_code == 401


def test_tc_neg_004_cross_customer_ownership_isolation(test_env, monkeypatch):
    """TC-NEG-004: Prevent user2 from reading user1's conversation or order.

    What we are testing:
        Ownership scoping on GET /conversations/{id}/messages and GET /orders/{id}.
    Input:
        user2 token requesting user1's conversation_id and ORD-1001.
    Expected Result:
        HTTP 404 Not Found on both.
    """
    client, _ = test_env
    u1_tok = login(client, "/auth/login", "user1", "user1")["access_token"]
    u2_tok = login(client, "/auth/login", "user2", "user2")["access_token"]

    class StubLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("offline")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: StubLLM())
    conv_id = client.post("/chat", json={"message": "Hi"}, headers=auth_header(u1_tok)).json()["conversation_id"]

    assert client.get(f"/conversations/{conv_id}/messages", headers=auth_header(u2_tok)).status_code == 404
    assert client.get("/orders/ORD-1001", headers=auth_header(u2_tok)).status_code == 404


def test_tc_neg_005_reviewer_edit_other_or_published_ticket(test_env, monkeypatch):
    """TC-NEG-005: Reject edits by unassigned reviewer or after ticket is published.

    What we are testing:
        PATCH /reviewer/tickets/{id} ownership check (403) and post-publish lock (409).
    Input:
        (a) Other reviewer PATCHes assigned ticket; (b) Assigned reviewer PATCHes published ticket.
    Expected Result:
        (a) HTTP 403 Forbidden; (b) HTTP 409 Conflict.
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
    conv_id = client.post("/chat", json={"message": "Help"}, headers=auth_header(u1_tok)).json()["conversation_id"]
    tkt_id = client.post("/tickets", json={"conversation_id": conv_id, "order_id": None}, headers=auth_header(u1_tok)).json()["id"]

    assigned_id = client.get(f"/admin/tickets/{tkt_id}", headers=auth_header(adm_tok)).json()["assigned_reviewer_id"]
    assigned_tok = r1_tok if assigned_id == "rev_1" else r2_tok
    other_tok = r2_tok if assigned_tok == r1_tok else r1_tok

    # (a) Other reviewer -> 403
    other_edit = client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"decision": "out_of_policy", "draft_reply": "No"},
        headers=auth_header(other_tok),
    )
    assert other_edit.status_code == 403

    # Save and publish as assigned reviewer
    assert client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"decision": "refund", "draft_reply": "Approved"},
        headers=auth_header(assigned_tok),
    ).status_code == 200
    assert client.post(f"/reviewer/tickets/{tkt_id}/publish", headers=auth_header(assigned_tok)).status_code == 200

    # (b) Edit after publish -> 409
    post_pub_edit = client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"draft_reply": "Updated text"},
        headers=auth_header(assigned_tok),
    )
    assert post_pub_edit.status_code == 409


def test_tc_neg_006_blacklisted_token_after_logout(test_env):
    """TC-NEG-006: Reject access and refresh tokens after logout.

    What we are testing:
        POST /auth/logout token blacklisting and session revocation.
    Input:
        Valid access_token and refresh_token used after POST /auth/logout.
    Expected Result:
        Logout -> HTTP 200; subsequent GET /auth/me -> HTTP 401;
        subsequent POST /auth/refresh -> HTTP 401.
    """
    client, _ = test_env
    tokens = login(client, "/auth/login", "user1", "user1")

    out = client.post("/auth/logout", headers=auth_header(tokens["access_token"]))
    assert out.status_code == 200
    assert out.json() == {"message": "Logged out", "refresh_token": None}

    assert client.get("/auth/me", headers=auth_header(tokens["access_token"])).status_code == 401
    assert client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]}).status_code == 401
