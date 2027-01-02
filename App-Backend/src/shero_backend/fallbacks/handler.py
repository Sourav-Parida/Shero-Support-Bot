"""Process offline turns with local retrieval and explicit conversation state."""

import re
from uuid import uuid4

from shero_backend.agents.nodes import _format_result, ticket_answer
from shero_backend.config.settings import KEYWORD_THRESHOLD, TOP_K
from shero_backend.fallbacks.vocabulary import COMPLAINTS
from shero_backend.fallbacks.greetings import greeting_reply
from shero_backend.fallbacks.classifier import LIST, ORDER_ID, classify
from shero_backend.rag.retrieval.keyword_retriever import keyword_search
from shero_backend.services.order_service import (
    get_customer_order,
    list_customer_orders,
)
from shero_backend.services.customer_ticket_service import create_ticket, ticket_category
from shero_backend.tools.create_ticket import prepare_ticket

CHANNEL = re.compile(r"\b(chat|email|phone)\b", re.IGNORECASE)


def _reply(text, intent, *, state=None, outcome="pending", failures=None, results=None):
    result = {"reply": text, "intent": intent, "outcome": outcome, "offline_flow": state}
    if failures is not None:
        result["failures"] = failures
    if results is not None:
        result["tool_results"] = results
    return result


def _result(name, value, intent, failures, state=None):
    item = {"name": name, "result": value}
    formatted = _format_result({"tool_results": [item], "failures": failures})
    return {**formatted, "intent": intent, "offline_flow": state, "tool_results": [item]}


def _ticket_flow(message, flow, db, customer_id, conversation_id):
    """Collect an issue and channel, then create a ticket only on confirmation."""
    stage = flow["stage"]
    answer = ticket_answer(message)
    if stage == "confirmation":
        if answer == "cancel" or answer == "no":
            return {**_reply("Ticket cancelled.", "human_handoff"), "pending_ticket": None, "ticket_id": None}
        if answer not in {"yes", "confirm"}:
            return _reply("Reply yes to submit the ticket or no to cancel.", "unknown", state=flow)
        draft = flow["draft"]
        ticket = create_ticket(db, customer_id=customer_id, conversation_id=conversation_id,
                               ticket_id=flow["ticket_id"], draft=draft)
        return {**_reply(f"Ticket {ticket.id} was forwarded for human review. This chat has ended.",
                         "human_handoff", outcome="escalated"),
                "pending_ticket": None, "ticket_id": None, "chat_closed": True}

    if message.strip().lower().strip(".! ") in {"cancel", "no"}:
        return _reply("Ticket request cancelled.", "human_handoff")
    if stage == "issue":
        if len(message.strip()) < 3 or message.strip().lower() in {"yes", "confirm", "help", "support"}:
            return _reply("Please briefly describe the issue so I can prepare a ticket.", "human_handoff", state=flow)
        flow = {**flow, "issue": message.strip(), "stage": "channel"}
    channel_match = CHANNEL.search(message) if stage == "channel" else None
    if channel_match is None:
        return _reply("Which contact channel do you prefer: chat, email, or phone?", "human_handoff", state=flow)
    draft = prepare_ticket({"category": ticket_category(flow["issue"]), "summary": flow["issue"],
                            "contact_channel": channel_match.group(1).lower(), "order_id": ""})
    flow = {"stage": "confirmation", "draft": draft, "ticket_id": f"tkt_{uuid4().hex}"}
    return {**_reply(f"{draft['category']}: {draft['description']}. Preferred channel: "
                     f"{draft['contact_channel']}. Reply yes to submit or no to cancel.",
                     "human_handoff", state=flow),
            "pending_ticket": draft, "ticket_id": flow["ticket_id"]}


def handle_turn(db, customer_id, conversation_id, message, history, saved_state, failures):
    """Return the same response fields as the online graph without model calls."""
    flow = saved_state.get("offline_flow") or {}
    if saved_state.get("chat_closed"):
        return _reply("This chat has ended.", "unknown", outcome="pending")
    if flow.get("stage") in {"issue", "channel", "confirmation"}:
        return _ticket_flow(message, flow, db, customer_id, conversation_id)

    # Continue an explicit pending order-ID question after a restart.
    order_pending = flow.get("stage") == "order_id"
    if order_pending and message.strip().lower().strip(".! ") in {"cancel", "no"}:
        return _reply("Order lookup cancelled.", "order_status")
    order_id = ORDER_ID.search(message)
    if order_pending and not order_id and classify(message) in {"human_handoff", "complaint"}:
        order_pending = False
    if order_pending and not order_id:
        return _reply("Please provide an order ID, such as ORD-0001.", "order_status", state=flow)
    intent = "order_status" if order_pending else classify(message)
    if (ticket_answer(message) in {"yes", "confirm"} and history
            and history[-1].sender == "assistant"
            and any(phrase in history[-1].content.lower() for phrase in ("human support", "creating a ticket"))):
        intent = "human_handoff"
    if intent == "order_status":
        if LIST.search(message) and not order_id:
            orders = list_customer_orders(db, customer_id)
            value = {"found": True, "orders": [{"order_id": o.order_id, "product_name": o.product_name,
                      "order_status": o.order_status, "order_date": o.order_date} for o in orders]}
            return _result("list_orders", value, intent, failures)
        if not order_id:
            return _reply("Please provide your order ID so I can check it.", intent, state={"stage": "order_id"})
        order = get_customer_order(db, customer_id, order_id.group().upper())
        if order is None:
            return _result("lookup_order", {"found": False, "message": "I couldn't find that order. Please check the ID."},
                           intent, failures, state={"stage": "order_id"})
        value = {"found": True, "order_id": order.order_id, "status": order.order_status,
                 "estimated_delivery_date": order.estimated_delivery_date, "last_event": order.last_event}
        return _result("lookup_order", value, intent, failures)

    if intent in {"complaint", "human_handoff"}:
        # Don't treat a bare request for a person as an issue description.
        has_issue = intent == "complaint" or bool(set(re.findall(r"[a-z]+", message.lower())) & COMPLAINTS)
        if has_issue and CHANNEL.search(message):
            result = _ticket_flow(message, {"stage": "channel", "issue": message}, db, customer_id, conversation_id)
            result["intent"] = intent
            return result
        if has_issue:
            return _reply("Which contact channel do you prefer: chat, email, or phone?", intent,
                          state={"stage": "channel", "issue": message})
        return _reply("Please briefly describe the issue so I can prepare a ticket.", intent,
                      state={"stage": "issue"})
    if intent == "greeting":
        return _reply(greeting_reply(), intent, outcome="answered")

    try:
        matches = [m for m in keyword_search(message, TOP_K)
                   if m.get("similarity", 0) >= KEYWORD_THRESHOLD and m.get("article_id")
                   and m.get("title") and m.get("answer")]
    except Exception:  # noqa: BLE001 - A failed local index must not fabricate an answer.
        matches = []
    value = {"found": bool(matches), "matches": matches}
    return _result("search_faq", value, intent, failures)
