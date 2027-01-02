from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from shero_backend.agents import graph, nodes, supervisor
from shero_backend.models.order import Order
from shero_backend.models.user import User
from shero_backend.services.safety import redact
from shero_backend.tools.order_lookup import list_orders


def test_list_orders_is_customer_scoped_and_contains_details(monkeypatch):
    engine = create_engine("sqlite:///:memory:")
    User.__table__.create(engine)
    Order.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as db:
        for identifier in ("one", "two", "empty"):
            db.add(User(id=identifier, name=identifier, email=f"{identifier}@example.com",
                        password_hash="x", role="customer", is_active=True))
        db.flush()
        for identifier in ("one", "two"):
            db.add(Order(order_id=identifier, customer_id=identifier, order_date="2026-01-01",
                         product_sku="SKU", product_name="Mug", quantity=2,
                         unit_price=Decimal("10"), order_total=Decimal("20"),
                         order_status="shipped", estimated_delivery_date="2026-01-05"))

    assert not list_orders(session_factory=sessions)["found"]
    assert list_orders(customer_id="empty", session_factory=sessions) == {"found": True, "orders": []}
    result = list_orders(customer_id="one", session_factory=sessions)
    assert result["orders"] == [{
        "order_id": "one", "order_date": "2026-01-01",
        "product_name": "Mug", "quantity": 2,
        "unit_price": "10", "order_total": "20", "order_status": "shipped",
        "dispatched_date": None, "estimated_delivery_date": "2026-01-05",
        "delivered_date": None, "last_event": None,
    }]
    with pytest.raises(PermissionError):
        list_orders(customer_id="unknown", session_factory=sessions)

    monkeypatch.setattr(nodes, "_chat_session_factory", sessions)
    monkeypatch.setattr(nodes, "_allowed_orders", set())
    assert graph.list_orders_node({"customer_id": "one"})["tool_results"][0]["result"]["orders"] == []
    reply = graph.format_result({"tool_results": [{"name": "list_orders", "result": result}]})["reply"]
    reply, _ = redact(reply)
    assert "Customer ID:" not in reply and "Product SKU:" not in reply
    assert "Order number: one  \nOrdered date: 01 Jan 2026" in reply
    assert "Quantity: 2" in reply
    assert "Order total: 20" in reply
    assert "Estimated delivery: 05 Jan 2026" in reply
    engine.dispose()


def test_supervisor_routes_listing_to_graph(monkeypatch):
    class FakeLLM:
        def bind_tools(self, tools):
            assert any(tool.name == "list_orders" for tool in tools)
            return self

        def invoke(self, messages):
            return SimpleNamespace(tool_calls=[{"name": "list_orders", "args": {}}])

    monkeypatch.setattr(supervisor, "get_llm", lambda: FakeLLM())
    state = supervisor.supervisor_node({"messages": []})
    assert state["tool_calls"] == [{"name": "list_orders", "arguments": {}}]
    from langgraph.checkpoint.memory import MemorySaver
    chat = graph.build_chat_graph(MemorySaver(), start_review=lambda _: None)
    assert "list_orders" in chat.nodes


def test_order_ranges_are_chronological_and_customer_scoped():
    engine = create_engine("sqlite:///:memory:")
    User.__table__.create(engine)
    Order.__table__.create(engine)
    sessions = sessionmaker(bind=engine)
    with sessions.begin() as db:
        for owner in ("one", "two"):
            db.add(User(id=owner, name=owner, email=f"{owner}@example.com",
                        password_hash="x", role="customer", is_active=True))
        db.flush()
        for n in range(1, 7):
            db.add(Order(order_id=f"ORD-{n}", customer_id="one", order_date=f"2026-01-0{n}",
                         product_sku="SKU", product_name="Mug", quantity=1,
                         unit_price=Decimal("10"), order_total=Decimal("10"), order_status="shipped"))
        db.add(Order(order_id="OTHER", customer_id="two", order_date="2027-01-01",
                     product_sku="SKU", product_name="Other", quantity=1,
                     unit_price=Decimal("10"), order_total=Decimal("10"), order_status="shipped"))
    def ids(start, end):
        return [order["order_id"] for order in list_orders(customer_id="one", start=start, end=end, session_factory=sessions)["orders"]]
    assert ids(5, 5) == ["ORD-2"]
    assert ids(1, 5) == ["ORD-6", "ORD-5", "ORD-4", "ORD-3", "ORD-2"]
    assert ids(-3, -3) == ["ORD-3"]
    assert ids(-1, -3) == ["ORD-1", "ORD-2", "ORD-3"]
    for start, end in [(0, 1), (1, -1), (3, 1), (-3, -1), (1, None), (99, 99)]:
        assert not list_orders(customer_id="one", start=start, end=end, session_factory=sessions)["found"]
    engine.dispose()


def test_position_arguments_reach_list_node(monkeypatch):
    calls = []
    monkeypatch.setattr(nodes, "_allowed_orders", None)
    monkeypatch.setattr(nodes, "list_orders", lambda **kwargs: calls.append(kwargs) or {"found": True, "orders": []})
    state = supervisor._prepare_tools({"messages": []}, [{"name": "list_orders", "args": {"intent": "order_status", "start": 5, "end": 5}}])
    assert state["tool_calls"][0]["arguments"] == {"start": 5, "end": 5}
    nodes.list_orders_node({"customer_id": "one", "tool_call": state["tool_calls"][0]})
    assert calls[0]["start"] == calls[0]["end"] == 5
