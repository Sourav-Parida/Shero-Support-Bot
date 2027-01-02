"""Exercise local fallback through chat persistence without external model calls."""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from langgraph.checkpoint.memory import MemorySaver
from shero_backend.agents import graph, supervisor
from shero_backend.models.order import Order
from shero_backend.models.ticket import Ticket
from shero_backend.models.user import User
from shero_backend.fallbacks.classifier import classify
from shero_backend.rag.retrieval import keyword_retriever
from shero_backend.repositories import conversations
from shero_backend.repositories.database import init_db, make_engine
from shero_backend.config.genai import ModelUnavailable
from shero_backend.services.customer_ticket_service import submit_ticket
from shero_backend.services.chat_service import handle_message
from sqlalchemy.orm import Session


@pytest.fixture
def offline(tmp_path, monkeypatch):
    engine = make_engine(tmp_path / "offline.db")
    init_db(engine)
    faq = tmp_path / "faq.csv"
    faq.write_text("faq_id,question,answer\nFAQ-1,What is your return policy?,Return within seven days.\n", encoding="utf-8")
    monkeypatch.setattr(keyword_retriever, "FAQ_CSV_PATH", faq)
    monkeypatch.setattr(keyword_retriever, "CHROMA_DIR", tmp_path / "missing")
    monkeypatch.setattr("shero_backend.rag.retrieval.semantic_retriever.embed_texts",
                        lambda *args, **kwargs: (_ for _ in ()).throw(AssertionError("offline requested embeddings")))
    monkeypatch.setattr(supervisor, "get_llm", lambda: (_ for _ in ()).throw(ModelUnavailable("unavailable")))
    with Session(engine) as db:
        db.add_all([
            User(id="alice", name="Alice", email="alice@example.com", password_hash="x", role="customer", is_active=True),
            User(id="bob", name="Bob", email="bob@example.com", password_hash="x", role="customer", is_active=True),
        ])
        db.flush()
        db.add_all([
            Order(order_id="ORD-0001", customer_id="alice", order_date="2026-01-01", product_sku="A",
                  product_name="Mug", quantity=1, unit_price=Decimal(10), order_total=Decimal(10),
                  order_status="shipped", estimated_delivery_date="2026-01-05", last_event="Dispatched"),
            Order(order_id="ORD-0002", customer_id="bob", order_date="2026-01-01", product_sku="B",
                  product_name="Secret", quantity=1, unit_price=Decimal(10), order_total=Decimal(10),
                  order_status="delivered"),
        ])
        db.commit()
        yield db, lambda: graph.build_chat_graph(MemorySaver(), start_review=lambda _: None)
    engine.dispose()


def send(db, chat, message, conversation_id=None):
    result = handle_message(db, "alice", message, conversation_id, graph=chat)
    db.commit()
    return result


@pytest.mark.parametrize(("text", "intent"), [
    ("hello", "greeting"), ("show my orders", "order_status"),
    ("where is my order?", "order_status"), ("ORD-0001", "order_status"),
    ("my item arrived damaged", "complaint"), ("I need a human agent", "human_handoff"),
    ("my order arrived damaged", "complaint"),
    ("what is the return policy?", "faq"),
])
def test_intent_classification(text, intent):
    assert classify(text) == intent


def test_faq_fallback_is_local_and_records_mode(offline):
    db, new_graph = offline
    response = send(db, new_graph(), "What is your return policy?")
    assert response["mode"] == "offline"
    assert "Return within seven days" in response["answer"]
    assert response["sources"][0]["id"] == "FAQ-1"
    messages = conversations.list_messages(db, response["conversation_id"])
    assert messages[0].intent == "faq" and '"mode": "offline"' in messages[1].thinking_json


def test_order_followup_survives_restart_and_enforces_ownership(offline):
    db, new_graph = offline
    first = send(db, new_graph(), "Where is my order?")
    assert "order ID" in first["answer"]
    cid = first["conversation_id"]
    denied = send(db, new_graph(), "ORD-0002", cid)
    assert "couldn't find" in denied["answer"] and "Secret" not in denied["answer"]
    answer = send(db, new_graph(), "ORD-0001", cid)
    assert answer["fallback"]["orders"][0]["order_status"] == "shipped"
    assert answer["fallback"]["orders"][0]["order_id"] == "ORD-0001"


def test_auto_mode_retries_supervisor_after_an_independent_fallback(offline, monkeypatch):
    db, new_graph = offline
    first = send(db, new_graph(), "What is your return policy?")
    assert first["mode"] == "offline"
    class OnlineModel:
        def bind_tools(self, tools):
            return self
        def invoke(self, messages):
            return SimpleNamespace(tool_calls=[], content='{"intent":"greeting","reply":"Hello"}')
    monkeypatch.setattr(supervisor, "get_llm", OnlineModel)
    next_turn = send(db, new_graph(), "Hello", first["conversation_id"])
    assert next_turn["mode"] == "supervisor"
    assert next_turn["answer"].startswith("Hello")


def test_order_list_and_unknown_faq(offline):
    db, new_graph = offline
    listing = send(db, new_graph(), "Show my orders")
    assert listing["fallback"]["order_list"] is True
    assert [order["order_id"] for order in listing["fallback"]["orders"]] == ["ORD-0001"]
    missing = send(db, new_graph(), "How do I build a spaceship?")
    assert "unable to process your request" in missing["answer"].lower()
    assert not missing["sources"]


def test_offline_ticket_requires_explicit_form_submission(offline):
    db, new_graph = offline
    first = send(db, new_graph(), "My item arrived damaged")
    cid = first["conversation_id"]
    assert first["fallback"]["ticket_details"] is True
    assert db.query(Ticket).count() == 0

    send(db, new_graph(), "no", cid)
    assert db.query(Ticket).count() == 0

    ticket = submit_ticket(
        db, customer_id="alice", conversation_id=cid, order_id="ORD-0001",
        category="Product issue", description="My mug arrived with a broken handle",
    )
    assert db.query(Ticket).count() == 1
    assert ticket.customer_id == "alice" and ticket.order_id == "ORD-0001"
    assert "Customer: My item arrived damaged" in ticket.summary


def test_customer_can_leave_pending_order_for_human_support(offline):
    db, new_graph = offline
    first = send(db, new_graph(), "Where is my order?")
    second = send(db, new_graph(), "I need a human agent", first["conversation_id"])
    assert second["fallback"]["intent"] == "human_escalation"
    assert second["fallback"]["ticket_details"] is True
