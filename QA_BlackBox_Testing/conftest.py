"""Shared pytest fixtures for isolated black-box API tests.

What is tested:
    Provides an isolated temporary SQLite database, seeded demo users/orders,
    and FastAPI TestClient overrides so black-box tests never touch production data.
"""

import sys
from decimal import Decimal
from pathlib import Path

import pytest
from argon2 import PasswordHasher
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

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


def auth_header(token: str) -> dict[str, str]:
    """Build Bearer Authorization header."""
    return {"Authorization": f"Bearer {token}"}


def login(client: TestClient, path: str, username: str, password: str) -> dict:
    """Log in via the given auth endpoint and return the token payload."""
    resp = client.post(path, json={"user_name": username, "password": password})
    assert resp.status_code == 200, resp.text
    return resp.json()
