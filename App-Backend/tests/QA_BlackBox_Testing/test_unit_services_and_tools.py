"""Unit Tests for Services, Chatbot Nodes, LLM Helpers, Tools & Hybrid Retrieval.

Section Description:
    Tests business-logic units in isolation with temporary SQLite DBs or stubs:
    - tools/create_ticket.py (prepare_ticket)
    - tools/order_lookup.py (lookup_order, list_orders)
    - agents/nodes.py (ticket_answer) & agents/graph.py (input_route)
    - agents/llm.py (extract_text, format_with_llm)
    - rag/retrieval/hybrid_retriever.py (hybrid_search)
    - services/customer_ticket_service.py (create_ticket least-busy & queued assignment)
"""

from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy.orm import sessionmaker

from shero_backend.agents.graph import input_route
from shero_backend.agents.llm import extract_text, format_with_llm
from shero_backend.agents.nodes import ticket_answer
from shero_backend.models.conversation import Conversation
from shero_backend.models.order import Order
from shero_backend.models.ticket import Ticket
from shero_backend.models.user import User
from shero_backend.rag.retrieval import hybrid_retriever
from shero_backend.repositories.database import init_db, make_engine
from shero_backend.services.customer_ticket_service import create_ticket
from shero_backend.tools.create_ticket import prepare_ticket
from shero_backend.tools.order_lookup import list_orders, lookup_order


def test_unit_prepare_ticket_validation():
    """Unit: prepare_ticket validates fields, channel, and uppercases order_id.

    What we are testing:
        tools/create_ticket.py prepare_ticket().
    Input:
        Valid draft with lowercase order_id; invalid channel; missing description; non-string field.
    Expected Result:
        Valid draft normalizes order_id to uppercase; invalid channel/missing fields raise ValueError;
        non-string field raises TypeError.
    """
    valid = prepare_ticket({
        "category": " billing ",
        "description": " Double charged ",
        "contact_channel": "email",
        "order_id": " ord-9 ",
    })
    assert valid == {
        "category": "billing",
        "description": "Double charged",
        "contact_channel": "email",
        "order_id": "ORD-9",
    }

    with pytest.raises(ValueError):
        prepare_ticket({"category": "billing", "description": "x", "contact_channel": "sms"})
    with pytest.raises(ValueError):
        prepare_ticket({"category": "billing", "description": "  ", "contact_channel": "chat"})
    with pytest.raises(TypeError):
        prepare_ticket({"category": 123, "description": "x", "contact_channel": "chat"})


def test_unit_order_lookup_and_list_orders(tmp_path):
    """Unit: lookup_order and list_orders with isolated SQLite DB.

    What we are testing:
        tools/order_lookup.py lookup_order() and list_orders().
    Input:
        (a) Empty order_id; (b) Missing customer_id; (c) Valid owned order; (d) Nonexistent order.
    Expected Result:
        Returns found=False with appropriate prompt for (a), (b), (d); found=True with order details for (c).
    """
    engine = make_engine(tmp_path / "unit_orders.db")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(User(id="u1", name="u1", email="u1@e.com", password_hash="h", role="customer"))
        db.flush()
        db.add(Order(
            order_id="ORD-55", customer_id="u1", order_date="2026-01-01",
            product_sku="SKU-5", product_name="Keyboard", quantity=2,
            unit_price=Decimal("50.00"), order_total=Decimal("100.00"),
            order_status="delivered", estimated_delivery_date="2026-01-04",
        ))
        db.commit()

    assert lookup_order("  ", customer_id="u1", session_factory=Session)["found"] is False
    assert lookup_order("ORD-55", customer_id=None, session_factory=Session)["found"] is False
    hit = lookup_order(" ord-55 ", customer_id="u1", session_factory=Session)
    assert hit["found"] is True
    assert hit["order_id"] == "ORD-55"
    assert lookup_order("ORD-999", customer_id="u1", session_factory=Session)["found"] is False

    listed = list_orders(customer_id="u1", session_factory=Session)
    assert listed["found"] is True
    assert len(listed["orders"]) == 1
    engine.dispose()


def test_unit_ticket_answer_and_input_route():
    """Unit: ticket_answer confirmation parser and LangGraph input_route.

    What we are testing:
        agents/nodes.py ticket_answer() and agents/graph.py input_route().
    Input:
        "Yes!", "CONFIRM.", "no", "maybe"; states with chat_closed / pending_ticket / default.
    Expected Result:
        ticket_answer returns normalized confirm/cancel word or None;
        input_route returns "closed", "confirm_ticket", or "supervisor".
    """
    assert ticket_answer("Yes!") == "yes"
    assert ticket_answer("CONFIRM.") == "confirm"
    assert ticket_answer(" no ") == "no"
    assert ticket_answer("maybe") is None

    assert input_route({"chat_closed": True}) == "closed"
    assert input_route({"pending_ticket": {"category": "x"}}) == "confirm_ticket"
    assert input_route({}) == "supervisor"


def test_unit_extract_text_and_format_with_llm_fallback(monkeypatch):
    """Unit: extract_text handles string/list content; format_with_llm falls back on error.

    What we are testing:
        agents/llm.py extract_text() and format_with_llm().
    Input:
        AI message with list-of-dicts content; get_llm() raising RuntimeError.
    Expected Result:
        extract_text joins text parts; format_with_llm returns fallback string on exception.
    """
    msg = SimpleNamespace(content=[{"text": "Hello "}, {"text": "world"}])
    assert extract_text(msg) == "Hello world"

    monkeypatch.setattr("shero_backend.agents.llm.get_llm", lambda: (_ for _ in ()).throw(RuntimeError("down")))
    out = format_with_llm("raw context", [{"role": "user", "content": "hi"}], fallback="Safe fallback")
    assert out == "Safe fallback"


def test_unit_hybrid_search_fallback_chain(monkeypatch):
    """Unit: hybrid_search tries semantic -> keyword -> escalation miss.

    What we are testing:
        rag/retrieval/hybrid_retriever.py hybrid_search().
    Input:
        (a) Empty query; (b) Semantic fails, keyword returns match; (c) Both empty.
    Expected Result:
        (a) found=False; (b) found=True with keyword match; (c) found=False offering human support.
    """
    assert hybrid_retriever.hybrid_search("   ")["found"] is False

    monkeypatch.setattr(hybrid_retriever, "semantic_search", lambda _q, _k: [])
    monkeypatch.setattr(
        hybrid_retriever,
        "keyword_search",
        lambda _q, _k: [{"article_id": "FAQ-1", "title": "Returns", "answer": "30 days", "source": "faq.csv", "similarity": 0.5}],
    )
    kw_hit = hybrid_retriever.hybrid_search("return policy")
    assert kw_hit["found"] is True
    assert kw_hit["article_id"] == "FAQ-1"

    monkeypatch.setattr(hybrid_retriever, "keyword_search", lambda _q, _k: [])
    miss = hybrid_retriever.hybrid_search("unknown topic")
    assert miss["found"] is False
    assert "human support" in miss["message"].lower()


def test_unit_ticket_service_queued_when_no_reviewer(tmp_path):
    """Unit: customer_ticket_service.create_ticket queues ticket when no active reviewer exists.

    What we are testing:
        services/customer_ticket_service.py create_ticket() fallback to status="queued".
    Input:
        Customer + Conversation in DB with zero active reviewers.
    Expected Result:
        Ticket created with status="queued" and assigned_reviewer_id=None.
    """
    engine = make_engine(tmp_path / "unit_tkt.db")
    init_db(engine)
    Session = sessionmaker(bind=engine)
    with Session() as db:
        db.add(User(id="u1", name="u1", email="u1@e.com", password_hash="h", role="customer", is_active=True))
        db.flush()
        db.add(Conversation(id="cnv_1", customer_id="u1", title="Help"))
        db.commit()

        ticket = create_ticket(db, customer_id="u1", conversation_id="cnv_1")
        db.commit()
        assert isinstance(ticket, Ticket)
        assert ticket.status == "queued"
        assert ticket.assigned_reviewer_id is None
    engine.dispose()
