"""Administrator ticket management and audit tests."""

import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from shero_backend.api.main import app
from shero_backend.api.routes.admin import admin_login, current_admin
from shero_backend.api.routes.admin_tickets import (
    AssignRequest, UpdateTicketRequest, admin_conversation_messages, admin_reviewers,
    admin_ticket, admin_tickets, assign_ticket, ticket_audit, update_ticket,
)
from shero_backend.api.routes.auth import (
    LoginRequest, RegisterRequest, current_reviewer, current_user, hasher,
    login, register, reviewer_login,
)
from shero_backend.api.routes.tickets import (
    CreateTicketRequest, ReviewRequest, create_ticket, customer_ticket,
    publish_reply,
)
from shero_backend.models.user import User
from shero_backend.repositories import conversations
from shero_backend.repositories.database import init_db, make_engine


def test_admin_ticket_management_and_audit(tmp_path, monkeypatch):
    """Record customer, reviewer, and admin changes to a ticket."""
    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    monkeypatch.setenv("ADMIN_USERNAME", "operator")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret-123")
    engine = make_engine(tmp_path / "admin_tickets.db")
    init_db(engine)
    paths = app.openapi()["paths"]
    assert {"/admin/reviewers", "/admin/tickets", "/admin/tickets/{ticket_id}",
            "/admin/conversations/{conversation_id}/messages",
            "/admin/tickets/{ticket_id}/assign",
            "/admin/tickets/{ticket_id}/audit"}.issubset(paths)
    try:
        with Session(engine) as db:
            register(RegisterRequest(user_name="alice", user_email="alice@example.com",
                                     password="secret123"), db)
            reviewer = User(name="reviewer", email="reviewer@example.com", role="reviewer",
                            password_hash=hasher.hash("secret123"))
            db.add(reviewer)
            db.commit()

            def context(pair, role):
                """Validate a role's access token before calling a route."""
                credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=pair["access_token"])
                return {"user": current_user, "reviewer": current_reviewer,
                        "admin": current_admin}[role](credentials, db)

            alice = context(login(LoginRequest(user_name="alice", password="secret123"), db), "user")
            admin = context(admin_login(LoginRequest(user_name="operator", password="admin-secret-123"), db), "admin")
            db.add(User(name="inactive", email="inactive@example.com", role="reviewer",
                        password_hash=hasher.hash("secret123"), is_active=False))
            db.commit()
            assert admin_reviewers(admin, db) == [{"id": reviewer.id, "name": "reviewer"}]
            reviewer_auth = context(reviewer_login(LoginRequest(user_name="reviewer", password="secret123"), db), "reviewer")
            conversation = conversations.create_conversation(db, alice.user.id, "Help")
            conversations.add_message(db, conversation.id, "customer", "My item is damaged")
            db.commit()
            ticket_id = create_ticket(CreateTicketRequest(conversation_id=conversation.id), alice, db)["id"]

            assert [item["id"] for item in admin_tickets(admin, db, "assigned")] == [ticket_id]
            assert admin_ticket(ticket_id, admin, db)["summary"].startswith("Customer:")
            assert admin_conversation_messages(conversation.id, admin, db)[0]["content"] == "My item is damaged"
            with pytest.raises(HTTPException) as denied:
                assign_ticket(ticket_id, AssignRequest(reviewer_id=alice.user.id), admin, db)
            assert denied.value.status_code == 422

            assigned = assign_ticket(ticket_id, AssignRequest(reviewer_id=reviewer.id), admin, db)
            assert assigned["assigned_reviewer_id"] == reviewer.id
            assert [item["id"] for item in admin_tickets(admin, db, reviewer_id=reviewer.id)] == [ticket_id]
            with pytest.raises(HTTPException) as denied:
                update_ticket(ticket_id, UpdateTicketRequest(published_reply="Too early"), admin, db)
            assert denied.value.status_code == 409

            publish_reply(ticket_id, ReviewRequest(decision="replacement", reply="Replacement approved"), reviewer_auth, db)
            changed = update_ticket(ticket_id, UpdateTicketRequest(status="resolved",
                                published_reply="Replacement has shipped"), admin, db)
            assert changed["status"] == "resolved"
            assert customer_ticket(ticket_id, alice, db)["reply"] == "Replacement has shipped"
            actions = [entry["action"] for entry in ticket_audit(ticket_id, admin, db)]
            assert set(actions[:2]) == {"created", "assigned"}
            assert actions[2:] == ["published", "updated"]
            with pytest.raises(HTTPException) as missing:
                ticket_audit("missing", admin, db)
            assert missing.value.status_code == 404
    finally:
        engine.dispose()


def test_admin_reviewer_list_requires_admin(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from shero_backend.api.routes.auth import get_db

    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    monkeypatch.setenv("ADMIN_USERNAME", "operator")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret-123")
    engine = make_engine(tmp_path / "reviewers.db")
    init_db(engine)
    with Session(engine) as db:
        db.add_all([
            User(name="active", email="active@example.com", role="reviewer", password_hash="x", is_active=True),
            User(name="inactive", email="inactive@example.com", role="reviewer", password_hash="x", is_active=False),
        ])
        register(RegisterRequest(user_name="customer", user_email="customer@example.com", password="secret123"), db)
        db.commit()
        admin_token = admin_login(LoginRequest(user_name="operator", password="admin-secret-123"), db)["access_token"]
        customer_token = login(LoginRequest(user_name="customer", password="secret123"), db)["access_token"]
        def override_db():
            yield db
        app.dependency_overrides[get_db] = override_db
        try:
            with TestClient(app) as client:
                assert client.get("/admin/reviewers").status_code == 401
                assert client.get("/admin/reviewers", headers={"Authorization": f"Bearer {customer_token}"}).status_code == 401
                response = client.get("/admin/reviewers", headers={"Authorization": f"Bearer {admin_token}"})
                assert response.status_code == 200
                assert [item["name"] for item in response.json()] == ["active"]
                assert set(response.json()[0]) == {"id", "name"}
        finally:
            app.dependency_overrides.pop(get_db, None)
    engine.dispose()


def test_admin_assigns_queued_ticket_and_filters_assigned(tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from shero_backend.api.routes.auth import get_db
    from shero_backend.models.ticket import Ticket

    monkeypatch.setenv("JWT_SECRET_KEY", "test-secret-key-with-at-least-thirty-two-characters")
    monkeypatch.setenv("ADMIN_USERNAME", "operator")
    monkeypatch.setenv("ADMIN_PASSWORD", "admin-secret-123")
    engine = make_engine(tmp_path / "assign.db")
    init_db(engine)
    with Session(engine) as db:
        register(RegisterRequest(user_name="alice", user_email="alice@example.com", password="secret123"), db)
        customer = db.query(User).filter_by(name="alice").one()
        conversation = conversations.create_conversation(db, customer.id, "Help")
        reviewer = User(name="reviewer", email="reviewer@example.com", role="reviewer", password_hash="x")
        db.add(reviewer)
        db.flush()
        db.add(Ticket(id="queued-ticket", customer_id=customer.id, conversation_id=conversation.id,
                      summary="Help", status="queued"))
        db.commit()
        token = admin_login(LoginRequest(user_name="operator", password="admin-secret-123"), db)["access_token"]
        reviewer_id = reviewer.id
        def override_db():
            yield db
        app.dependency_overrides[get_db] = override_db
        try:
            with TestClient(app) as client:
                headers = {"Authorization": f"Bearer {token}"}
                assert client.get("/admin/tickets", params={"status": "assigned"}, headers=headers).json() == []
                response = client.patch("/admin/tickets/queued-ticket/assign", json={"reviewer_id": reviewer_id}, headers=headers)
                assert response.status_code == 200
                assert response.json()["status"] == "assigned"
                assert [item["id"] for item in client.get("/admin/tickets", params={"status": "assigned"}, headers=headers).json()] == ["queued-ticket"]
                audit = client.get("/admin/tickets/queued-ticket/audit", headers=headers).json()
                assert audit[-1]["changes"]["status_from"] == "queued"
                assert audit[-1]["changes"]["status_to"] == "assigned"
                # Changing the reviewer marks the ticket reassigned.
                db.get(Ticket, "queued-ticket").status = "assigned"
                second = User(name="other", email="other@example.com", role="reviewer", password_hash="x")
                db.add(second)
                db.commit()
                response = client.patch("/admin/tickets/queued-ticket/assign", json={"reviewer_id": second.id}, headers=headers)
                assert response.json()["status"] == "reassigned"
                assert [item["id"] for item in client.get("/admin/tickets", params={"status": "reassigned"}, headers=headers).json()] == ["queued-ticket"]
                audit = client.get("/admin/tickets/queued-ticket/audit", headers=headers).json()
                assert audit[-1]["changes"]["status_from"] == "assigned"
                assert audit[-1]["changes"]["status_to"] == "reassigned"
                before = len(audit)
                same = client.patch("/admin/tickets/queued-ticket/assign", json={"reviewer_id": second.id}, headers=headers)
                assert same.json()["status"] == "reassigned"
                assert len(client.get("/admin/tickets/queued-ticket/audit", headers=headers).json()) == before
                db.get(Ticket, "queued-ticket").status = "resolved"
                from datetime import datetime
                db.get(Ticket, "queued-ticket").resolved_at = datetime(2026, 1, 1)
                db.commit()
                reopened = client.patch("/admin/tickets/queued-ticket/assign", json={"reviewer_id": reviewer_id}, headers=headers)
                assert reopened.json()["status"] == "reassigned"
                db.expire_all()
                assert db.get(Ticket, "queued-ticket").resolved_at is None
        finally:
            app.dependency_overrides.pop(get_db, None)
    engine.dispose()
