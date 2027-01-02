"""Supervisor-facing tools keep identity outside the model's schema."""

from langchain_core.utils.function_calling import convert_to_openai_tool
from shero_backend.agents import tool_definitions
from shero_backend.config.intent_labels import INTENTS


def test_schemas_include_valid_intents_and_hide_customer_context():
    schemas = {item.name: convert_to_openai_tool(item)["function"]["parameters"]
               for item in tool_definitions.TOOLS}
    assert set(schemas) == {"search_faq", "lookup_order", "list_orders", "create_ticket"}
    for schema in schemas.values():
        assert "intent" in schema["required"]
        assert set(schema["properties"]["intent"]["enum"]) == INTENTS
        assert "customer_id" not in schema["properties"]
        assert "config" not in schema["properties"]
    assert "category" in schemas["create_ticket"]["required"]
    assert "Product issue" in schemas["create_ticket"]["properties"]["category"]["enum"]


def test_order_tools_use_only_trusted_config(monkeypatch):
    calls = []
    monkeypatch.setattr(tool_definitions, "lookup_customer_order", lambda order_id, customer_id: (
        calls.append((order_id, customer_id)) or {"found": True}
    ))
    result = tool_definitions.lookup_order.invoke(
        {"order_id": "ORD-1", "intent": "order_status", "customer_id": "attacker"},
        config={"configurable": {"customer_id": "owner"}},
    )
    assert result == {"found": True}
    assert calls == [("ORD-1", "owner")]

    monkeypatch.setattr(tool_definitions, "list_customer_orders", lambda customer_id, **kwargs: {"customer": customer_id})
    assert tool_definitions.list_orders.invoke({"intent": "order_status"}, config={}) == {"customer": None}


def test_ticket_tool_only_prepares_validated_draft():
    draft = tool_definitions.create_ticket.invoke({
        "category": "Product issue", "summary": "The item arrived damaged",
        "contact_channel": "chat", "intent": "human_handoff",
    })
    assert draft["category"] == "Product issue"
    assert draft["order_id"] == ""
