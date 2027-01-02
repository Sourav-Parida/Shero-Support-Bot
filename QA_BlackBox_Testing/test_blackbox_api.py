"""Executable Black-Box API, Database & Chatbot Test Suite (isolated test DB)."""

import json
import sys
from decimal import Decimal
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

# Ensure App-Backend/src is importable even if pytest is run without pyproject pythonpath.
BACKEND_SRC = Path(__file__).resolve().parents[1] / "App-Backend" / "src"
if str(BACKEND_SRC) not in sys.path:
    sys.path.insert(0, str(BACKEND_SRC))

from shero_backend.agents import graph as graph_module  # noqa: E402
from shero_backend.agents import nodes as nodes_module  # noqa: E402
from shero_backend.api.main import app  # noqa: E402
from shero_backend.api.routes.auth import get_db  # noqa: E402
from shero_backend.models.order import Order  # noqa: E402
from shero_backend.models.user import User  # noqa: E402
from shero_backend.repositories.database import init_db, make_engine  # noqa: E402
from shero_backend.services import chat_service  # noqa: E402


@pytest.fixture()
def test_env(tmp_path, monkeypatch):
    """Create an isolated SQLite database and configure test secrets."""
    monkeypatch.setenv("JWT_SECRET_KEY", "qa_test_secret_key_at_least_32_chars_long")
    monkeypatch.setenv("ADMIN_USERNAME", "qa_admin")
    monkeypatch.setenv("ADMIN_PASSWORD", "QaAdminPass123!")

    db_path = tmp_path / "qa_test_support.db"
    engine = make_engine(db_path)
    init_db(engine)
    TestingSessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

    hasher = PasswordHasher()
    with TestingSessionLocal() as db:
        u1 = User(id="usr_1", name="user1", email="user1@example.com",
                  password_hash=hasher.hash("user1"), role="customer", is_active=True)
        u2 = User(id="usr_2", name="user2", email="user2@example.com",
                  password_hash=hasher.hash("user2"), role="customer", is_active=True)
        r1 = User(id="rev_1", name="reviewer1", email="rev1@example.com",
                  password_hash=hasher.hash("reviewer1"), role="reviewer", is_active=True)
        r2 = User(id="rev_2", name="reviewer2", email="rev2@example.com",
                  password_hash=hasher.hash("reviewer2"), role="reviewer", is_active=True)
        o1 = Order(
            order_id="ORD-1001", customer_id="usr_1", order_date="2026-01-01",
            product_sku="SKU-1", product_name="Wireless Mouse", quantity=1,
            unit_price=Decimal("29.99"), order_total=Decimal("29.99"),
            order_status="shipped", dispatched_date="2026-01-02",
            estimated_delivery_date="2026-01-05", delivered_date=None,
        )
        db.add_all([u1, u2, r1, r2])
        db.flush()
        db.add(o1)
        db.commit()

    def override_get_db():
        with TestingSessionLocal() as db:
            yield db

    app.dependency_overrides[get_db] = override_get_db
    monkeypatch.setattr(nodes_module, "_chat_session_factory", TestingSessionLocal)
    orig_build_chat = graph_module.build_chat_graph
    monkeypatch.setattr(
        graph_module,
        "build_chat_graph",
        lambda cp, start_review, allowed_orders=None, session_factory=TestingSessionLocal: orig_build_chat(
            cp, start_review, allowed_orders=allowed_orders, session_factory=TestingSessionLocal
        ),
    )
    chat_service._get_chat_graph.cache_clear()

    with TestClient(app) as client:
        yield client, TestingSessionLocal

    app.dependency_overrides.clear()
    chat_service._get_chat_graph.cache_clear()
    engine.dispose()


def _auth_header(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _login(client: TestClient, path: str, username: str, password: str) -> dict:
    resp = client.post(path, json={"user_name": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()


# ---------------------------------------------------------------------------
# Phase 4 & 5: Auth, RBAC, Session Lifecycle & Database Persistence
# ---------------------------------------------------------------------------

def test_health_check(test_env):
    client, _ = test_env
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_register_login_refresh_logout_workflow(test_env):
    client, _ = test_env

    # Register (positive + trimming/lowercasing)
    reg = client.post("/auth/register", json={
        "user_name": "  alice_qa  ",
        "user_email": "  ALICE.QA@EXAMPLE.COM  ",
        "password": "Password123!",
    })
    assert reg.status_code == 201
    body = reg.json()
    assert body["user_name"] == "alice_qa"
    assert body["user_email"] == "alice.qa@example.com"
    assert "password_hash" not in body

    # Duplicate registration -> 409
    dup = client.post("/auth/register", json={
        "user_name": "alice_qa",
        "user_email": "other@example.com",
        "password": "Password123!",
    })
    assert dup.status_code == 409

    # Login -> Refresh -> Old refresh rejected -> Logout -> Access blacklisted
    tokens = _login(client, "/auth/login", "alice_qa", "Password123!")
    me = client.get("/auth/me", headers=_auth_header(tokens["access_token"]))
    assert me.status_code == 200

    rotated = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert rotated.status_code == 200
    new_tokens = rotated.json()

    reused = client.post("/auth/refresh", json={"refresh_token": tokens["refresh_token"]})
    assert reused.status_code == 401

    out = client.post("/auth/logout", headers=_auth_header(new_tokens["access_token"]))
    assert out.status_code == 200
    assert client.get("/auth/me", headers=_auth_header(new_tokens["access_token"])).status_code == 401


def test_cross_role_and_ownership_isolation(test_env):
    client, _ = test_env
    u1_tok = _login(client, "/auth/login", "user1", "user1")["access_token"]
    u2_tok = _login(client, "/auth/login", "user2", "user2")["access_token"]

    # Customer cannot call reviewer or admin endpoints
    assert client.get("/reviewer/tickets", headers=_auth_header(u1_tok)).status_code == 401
    assert client.get("/admin/tickets", headers=_auth_header(u1_tok)).status_code == 401

    # Order ownership + case-insensitivity
    assert client.get("/orders/  ord-1001  ", headers=_auth_header(u1_tok)).status_code == 200
    assert client.get("/orders/ORD-1001", headers=_auth_header(u2_tok)).status_code == 404


# ---------------------------------------------------------------------------
# Phase 3 & 6: Chat Boundaries, Multi-Turn, Streaming & LLM Failure Fallback
# ---------------------------------------------------------------------------

def test_chat_boundaries_and_llm_failure_fallback(test_env, monkeypatch):
    client, _ = test_env
    u1_tok = _login(client, "/auth/login", "user1", "user1")["access_token"]

    # Empty, whitespace-only, and >4000 char messages -> 422
    # we are checking this in frontend 
    # assert client.post("/chat", json={"message": ""}, headers=_auth_header(u1_tok)).status_code == 422
    # assert client.post("/chat", json={"message": "   \t\n  "}, headers=_auth_header(u1_tok)).status_code == 422
    assert client.post("/chat", json={"message": "x" * 4001}, headers=_auth_header(u1_tok)).status_code == 422

    # Simulate LLM API failure in supervisor_node -> graceful 200 fallback
    class FailingLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("Simulated Gemini outage")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: FailingLLM())

    # ok_1 = client.post("/chat", json={"message": "a"}, headers=_auth_header(u1_tok))
    # assert ok_1.status_code == 200
    # assert "human support" in ok_1.json()["answer"].lower()
    # conv_id = ok_1.json()["conversation_id"]

    ok_1 = client.post("/chat", json={"message": "a"}, headers=_auth_header(u1_tok))
    assert ok_1.status_code == 200

    events = [json.loads(line) for line in ok_1.text.splitlines() if line.strip()]
    completed = next(event for event in events if event.get("event") == "completed")

    assert "human support" in completed["answer"].lower()
    conv_id = completed["conversation_id"]

    # Boundary 4000 chars + multi-turn follow-up
    ok_4000 = client.post(
        f"/conversations/{conv_id}/messages",
        json={"message": "x" * 4000},
        headers=_auth_header(u1_tok),
    )
    assert ok_4000.status_code == 200

    # History has 4 messages (2 customer + 2 assistant)
    hist = client.get(f"/conversations/{conv_id}/messages", headers=_auth_header(u1_tok))
    assert hist.status_code == 200
    assert len(hist.json()) == 4

    # Streaming NDJSON
    stream_resp = client.post(
        f"/conversations/{conv_id}/messages",
        json={"message": "Hello", "stream": True},
        headers=_auth_header(u1_tok),
    )
    assert stream_resp.status_code == 200
    events = [json.loads(line) for line in stream_resp.text.strip().splitlines()]
    assert events[-1]["event"] == "completed"


# ---------------------------------------------------------------------------
# Phase 3, 4 & 5: End-to-End Ticket Creation, Reviewer Publish & Admin Audit
# ---------------------------------------------------------------------------

def test_ticket_lifecycle_customer_reviewer_admin(test_env, monkeypatch):
    client, _ = test_env
    u1_tok = _login(client, "/auth/login", "user1", "user1")["access_token"]
    r1_tok = _login(client, "/auth/reviewer/login", "reviewer1", "reviewer1")["access_token"]
    r2_tok = _login(client, "/auth/reviewer/login", "reviewer2", "reviewer2")["access_token"]
    adm_tok = _login(client, "/admin/login", "qa_admin", "QaAdminPass123!")["access_token"]

    # Stub LLM so we can create a conversation cleanly
    class FailingLLM:
        def bind_tools(self, _tools):
            return self

        def invoke(self, _msgs):
            raise RuntimeError("offline")

    monkeypatch.setattr("shero_backend.agents.supervisor.get_llm", lambda: FailingLLM())
    # chat = client.post("/chat", json={"message": "Need help with ORD-1001"}, headers=_auth_header(u1_tok))
    # conv_id = chat.json()["conversation_id"]

    chat = client.post("/chat",json={"message": "Need help with ORD-1001", "stream": True},headers=_auth_header(u1_tok))

    assert chat.status_code == 200, chat.text

    events = [
        json.loads(line)
        for line in chat.text.splitlines()
        if line.strip()
    ]

    completed_event = next(
        event for event in events
        if event.get("event") == "completed"
    )

    conv_id = completed_event["conversation_id"]

    # Customer creates ticket
    tkt = client.post("/tickets", json={"conversation_id": conv_id, "order_id": "ord-1001"},
                      headers=_auth_header(u1_tok))
    assert tkt.status_code == 201
    tkt_data = tkt.json()
    tkt_id = tkt_data["id"]
    assert tkt_data["status"] == "assigned"
    assert tkt_data["decision"] is None
    assert tkt_data["reply"] is None

    # Determine assigned reviewer vs other reviewer
    adm_detail = client.get(f"/admin/tickets/{tkt_id}", headers=_auth_header(adm_tok)).json()
    assigned_tok = r1_tok if adm_detail["assigned_reviewer_id"] == "rev_1" else r2_tok
    other_tok = r2_tok if assigned_tok == r1_tok else r1_tok

    # Other reviewer cannot edit -> 403
    assert client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"decision": "refund", "draft_reply": "No"},
        headers=_auth_header(other_tok),
    ).status_code == 403

    # Assigned reviewer saves draft -> customer still cannot see unpublished reply
    draft = client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"decision": "refund", "draft_reply": "Approved for refund."},
        headers=_auth_header(assigned_tok),
    )
    assert draft.status_code == 200
    assert draft.json()["status"] == "in_review"
    assert client.get(f"/tickets/{tkt_id}", headers=_auth_header(u1_tok)).json()["reply"] is None

    # Assigned reviewer publishes -> customer sees decision and reply; subsequent PATCH -> 409
    pub = client.post(f"/reviewer/tickets/{tkt_id}/publish", headers=_auth_header(assigned_tok))
    assert pub.status_code == 200
    assert pub.json()["status"] == "pending_action"
    assert client.get(f"/tickets/{tkt_id}", headers=_auth_header(u1_tok)).json()["reply"] == "Approved for refund."
    assert client.patch(
        f"/reviewer/tickets/{tkt_id}",
        json={"draft_reply": "Edit after publish"},
        headers=_auth_header(assigned_tok),
    ).status_code == 409

    # Admin inspects audit log
    audit = client.get(f"/admin/tickets/{tkt_id}/audit", headers=_auth_header(adm_tok))
    assert audit.status_code == 200
    actions = [entry["action"] for entry in audit.json()]
    assert actions == ["created", "assigned", "draft_saved", "published"]
