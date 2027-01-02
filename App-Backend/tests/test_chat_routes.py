"""Conversation route behavior with an isolated SQLite database."""

from datetime import datetime, timezone

import json

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from shero_backend.api.main import app
from shero_backend.api.routes.auth import (
    LoginRequest,
    RegisterRequest,
    current_user,
    login,
    register,
)
from shero_backend.api.routes.chat import (
    ChatRequest,
    chat,
    conversation_messages,
    conversations,
)
from shero_backend.repositories.database import init_db, make_engine
from shero_backend.services import chat_service
from sqlalchemy.orm import Session


def test_authenticated_offline_stream_and_history(tmp_path, monkeypatch):
    """Exercise the merged routes through HTTP, including stored offline intent."""
    from shero_backend.agents import llm
    from shero_backend.api.routes import auth as auth_routes, chat as chat_routes
    from shero_backend.config.genai import ModelUnavailable

    class OfflineGraph:
        def stream(self, *args, **kwargs):
            raise ModelUnavailable("offline")

    def unavailable_model():
        raise ModelUnavailable("offline")

    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    monkeypatch.setattr(chat_service, "_get_chat_graph", OfflineGraph)
    monkeypatch.setattr(llm, "get_llm", unavailable_model)
    engine = make_engine(tmp_path / "offline-http.db")
    init_db(engine)
    api = FastAPI()
    api.include_router(auth_routes.router)
    api.include_router(chat_routes.router)

    def isolated_db():
        with Session(engine) as db:
            yield db

    api.dependency_overrides[auth_routes.get_db] = isolated_db
    credentials = {"user_name": "alice", "password": "secret123"}
    try:
        with TestClient(api) as client:
            assert client.post("/auth/register", json={**credentials, "user_email": "alice@example.com"}).status_code == 201
            login_response = client.post("/auth/login", json=credentials)
            assert login_response.status_code == 200
            headers = {"Authorization": f"Bearer {login_response.json()['access_token']}"}
            response = client.post("/chat", json={"message": "Hello"}, headers=headers)
            assert response.headers["content-type"].startswith("application/x-ndjson")
            events = [json.loads(line) for line in response.iter_lines()]
            assert events[-1]["event"] == "completed" and events[-1]["mode"] == "offline"
            path = f"/conversations/{events[-1]['conversation_id']}"
            history = client.get(f"{path}/messages", headers=headers)
            assert history.status_code == 200
            assert history.json()[0]["intent"] == "greetings"
    finally:
        engine.dispose()


def test_review_is_owned_by_reviewer_api(monkeypatch):
    """Ticket confirmation no longer starts an orphaned review graph."""
    monkeypatch.setattr(chat_service, "build_chat_graph", lambda checkpointer, start_review: start_review)
    start_review = chat_service._get_chat_graph.__wrapped__()
    start_review("tkt_123")
    assert start_review("tkt_456") is None


def test_chat_history_and_ownership(tmp_path, monkeypatch):
    """Save FAQ citations and keep each conversation private to its owner."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    class FakeGraph:
        def stream(self, state, config, stream_mode):
            yield {"format_result": {
                "reply": f"Approved answer: {state['messages'][-1]['content']}",
                "intent": "order_status" if "order" in state['messages'][-1]['content'] else "faq",
                "tool_results": [
                    {"name": "search_faq", "result": {"matches": [{"article_id": "FAQ-1", "answer": "Return within seven days.", "similarity": 0.85}]}},
                    {"name": "search_faq", "result": {"matches": [{"article_id": "FAQ-2", "answer": "Keep the packaging."}]}},
                ],
            }}

    monkeypatch.setattr(chat_service, "_get_chat_graph", lambda: FakeGraph())
    from shero_backend.agents import llm
    monkeypatch.setattr(llm, "get_llm", lambda: (_ for _ in ()).throw(RuntimeError("offline")))
    engine = make_engine(tmp_path / "chat.db")
    init_db(engine)
    assert {"/chat", "/conversations", "/conversations/{conversation_id}/messages"}.issubset(app.openapi()["paths"])
    try:
        with Session(engine) as db:
            for name in ("alice", "bob"):
                register(RegisterRequest(
                    user_name=name, user_email=f"{name}@example.com", password="secret123",
                ), db)

            def auth_for(name):
                """Create the caller's auth context through the real login code."""
                pair = login(LoginRequest(user_name=name, password="secret123"), db)
                credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=pair["access_token"])
                return current_user(credentials, db)

            alice, bob = auth_for("alice"), auth_for("bob")
            first = chat(ChatRequest(message="Where is my order ORD-123?", stream=False), alice, db)
            conversation_id = first["conversation_id"]
            expected_sources = [
                {"id": "FAQ-1", "title": "", "text": "Return within seven days.", "similarity": 0.85},
                {"id": "FAQ-2", "title": "", "text": "Keep the packaging.", "similarity": None},
            ]
            assert first["sources"] == expected_sources
            assert [item["id"] for item in conversations(alice, db)] == [conversation_id]
            created_at = conversations(alice, db)[0]["created_at"]
            utc_now = datetime.now(timezone.utc).replace(tzinfo=None)
            assert abs((utc_now - created_at).total_seconds()) < 30
            assert conversations(bob, db) == []

            second = chat(ChatRequest(message="And returns?", conversation_id=conversation_id, stream=False), alice, db)
            assert second["conversation_id"] == conversation_id
            history = conversation_messages(conversation_id, alice, db)
            assert [item["sender"] for item in history] == ["customer", "assistant", "customer", "assistant"]
            assert history[1]["sources"] == expected_sources
            assert history[3]["sources"] == expected_sources
            assert [item["intent"] for item in history] == ["order_status", None, "faq", None]

            with pytest.raises(HTTPException) as denied:
                conversation_messages(conversation_id, bob, db)
            assert denied.value.status_code == 404
            with pytest.raises(HTTPException) as denied:
                chat(ChatRequest(message="Hi", conversation_id=conversation_id, stream=False), bob, db)
            assert denied.value.status_code == 404
    finally:
        engine.dispose()


def test_secrets_are_redacted_before_graph_and_database(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    seen = []

    class FakeGraph:
        def stream(self, state, config, stream_mode):
            seen.append(state["messages"][-1]["content"])
            yield {"format_result": {"reply": "How can I help?", "intent": "unknown"}}

    monkeypatch.setattr(chat_service, "_get_chat_graph", lambda: FakeGraph())
    engine = make_engine(tmp_path / "redaction.db")
    init_db(engine)
    try:
        with Session(engine) as db:
            register(RegisterRequest(user_name="alice", user_email="alice@example.com", password="secret123"), db)
            pair = login(LoginRequest(user_name="alice", password="secret123"), db)
            auth = current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=pair["access_token"]), db)
            response = chat(ChatRequest(message="My OTP is 123456", stream=False), auth, db)
            history = conversation_messages(response["conversation_id"], auth, db)
            assert "123456" not in seen[0]
            assert all("123456" not in item["content"] for item in history)
            assert "don't share" in response["answer"]
            response = chat(ChatRequest(message="I will sue you", conversation_id=response["conversation_id"], stream=False), auth, db)
            assert "human support" in response["answer"].lower()
            assert len(seen) == 1
    finally:
        engine.dispose()


def test_ticket_context_survives_graph_restart(tmp_path, monkeypatch):
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")

    class FirstGraph:
        def stream(self, state, config, stream_mode):
            yield {"draft_ticket": {"reply": "Confirm?", "pending_ticket": {"summary": "Damaged"},
                                     "ticket_id": "tkt_1", "intent": "complaint"}}

    class RestartedGraph:
        def stream(self, state, config, stream_mode):
            assert state["pending_ticket"] == {"summary": "Damaged"}
            assert state["ticket_id"] == "tkt_1"
            yield {"confirm_ticket": {"reply": "Submitted", "chat_closed": True,
                                       "pending_ticket": None, "intent": "human_handoff"}}

    engine = make_engine(tmp_path / "restart.db")
    init_db(engine)
    try:
        with Session(engine) as db:
            register(RegisterRequest(user_name="alice", user_email="alice@example.com", password="secret123"), db)
            pair = login(LoginRequest(user_name="alice", password="secret123"), db)
            auth = current_user(HTTPAuthorizationCredentials(scheme="Bearer", credentials=pair["access_token"]), db)
            monkeypatch.setattr(chat_service, "_get_chat_graph", lambda: FirstGraph())
            first = chat(ChatRequest(message="My item is damaged", stream=False), auth, db)
            monkeypatch.setattr(chat_service, "_get_chat_graph", lambda: RestartedGraph())
            second = chat(ChatRequest(message="yes", conversation_id=first["conversation_id"], stream=False), auth, db)
            assert second["answer"] == "Submitted"
    finally:
        engine.dispose()
