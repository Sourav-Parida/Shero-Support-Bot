"""Ticket creation and customer ticket reads."""

from typing import get_args

from sqlalchemy.orm import Session

from shero_backend.config.ids import new_ticket_id
from shero_backend.models.ticket import TicketCategory
from shero_backend.repositories import conversations, database, tickets, users
from shero_backend.fallbacks.chat import conversation_history
from shero_backend.services.conversation_service import _validate_customer
from shero_backend.services.conversation_summary import summarize_conversation
from shero_backend.services.order_service import get_customer_order
from shero_backend.services.safety import redact

OPEN_STATUSES = ("queued", "assigned", "reassigned", "pending_customer", "pending_action")


def normalize_summary(summary: str) -> str:
    """Keep the summary longer than its short description."""
    summary = " ".join(summary.split())
    if len(summary.removeprefix("Customer: ").split()) < 9:
        summary += " Customer requests assistance with this support issue."
    return summary


def ticket_description(summary: str) -> str:
    """Make a six to eight word description from the summary."""
    words = summary.removeprefix("Customer: ").split()
    return " ".join(words[:8])


def ticket_category(summary: str) -> TicketCategory:
    """Choose a category for tickets created without an agent draft."""
    text = summary.lower()
    for category, words in (
        ("Product issue", ("damaged", "defective", "broken", "wrong product", "not working")),
        ("Return or refund issue", ("return", "refund")),
        ("Delivery issue", ("delivery", "delayed", "shipping", "tracking", "dispatch", "late")),
        ("Payment or account issue", ("payment", "invoice", "account")),
        ("Order or cancellation issue", ("cancel", "order")),
    ):
        if any(word in text for word in words):
            return category
    return "Support or other issue"


def create_ticket(db: Session, *, customer_id: str, conversation_id: str,
                    order_id: str | None = None, ticket_id: str | None = None,
                    draft: dict | None = None):
    """Create or retrieve a ticket in the caller's transaction; never commit it."""
    ticket_id = ticket_id or new_ticket_id()
    order_id = order_id.strip().upper() if order_id else None
    # Lock before any reads, so concurrent creations see the latest assigned workload.
    users.lock_reviewer_assignment(db)
    _validate_customer(db, customer_id)
    if conversations.get_conversation(db, conversation_id, customer_id) is None:
        raise LookupError("Conversation not found")
    if order_id and get_customer_order(db, customer_id, order_id) is None:
        raise LookupError("Order not found")
    existing = tickets.get_ticket(db, ticket_id)
    if existing is not None:
        if (existing.customer_id != customer_id or existing.conversation_id != conversation_id
                or existing.order_id != order_id):
            raise ValueError("Ticket ID is already in use")
        return existing

    if draft and not conversations.list_messages(db, conversation_id):
        conversations.add_message(
            db, conversation_id, "customer",
            f"{draft['category']}: {draft['summary']} "
            f"(preferred channel: {draft['contact_channel']})", intent="create_ticket",
        )
    summary = (redact(draft["summary"])[0] if draft and draft.get("full_history") else
               normalize_summary(redact(draft["summary"])[0] if draft else summarize_conversation(db, conversation_id, customer_id)))
    category = draft["category"] if draft else ticket_category(summary)
    if category not in get_args(TicketCategory):
        raise ValueError("Invalid ticket category")
    description = draft.get("description", "").strip() if draft else ticket_description(summary)
    if not description:
        description = ticket_description(summary)
    if not 6 <= len(description.split()) <= 8:
        raise ValueError("Description must be 6 to 8 words")
    reviewer = users.least_busy_reviewer(db, OPEN_STATUSES)

    status = "assigned" if reviewer else "queued"
    record = tickets.create_ticket(
        db, id=ticket_id, customer_id=customer_id, conversation_id=conversation_id,
        order_id=order_id, status=status, summary=summary,
        category=category, description=description,
        assigned_reviewer_id=reviewer.id if reviewer else None,
    )

    tickets.record_audit(db, record.id, customer_id, "created", {"status": status})

    if reviewer:
        tickets.record_audit(db, record.id, customer_id, "assigned",
                                {"reviewer_id": reviewer.id, "method": "automatic"})
    else:
        tickets.record_audit(db, record.id, customer_id, "assignment_unavailable",
                                {"reason": "no_active_reviewer"})
    database.flush(db)
    return record


def submit_ticket(db: Session, *, customer_id: str, conversation_id: str,
                  order_id: str | None = None, category: str | None = None,
                  description: str | None = None):
    """Validate a customer request, create its ticket, and commit it."""
    try:
        if (category is None) != (description is None):
            raise ValueError("Provide both category and description")
        draft = None
        if category:
            draft = {"category": category, "description": description,
                     "summary": conversation_history(db, customer_id, conversation_id),
                     "contact_channel": "chat", "full_history": True}
        ticket = create_ticket(db, customer_id=customer_id, conversation_id=conversation_id,
                               order_id=order_id, draft=draft)
        database.commit(db)
        return ticket
    except Exception:
        database.rollback(db)
        raise


def get_customer_ticket(db: Session, ticket_id: str, customer_id: str):
    """Find a ticket belonging to one customer."""
    ticket = tickets.get_customer_ticket(db, ticket_id, customer_id)
    if ticket is None:
        raise LookupError("Ticket not found")
    return ticket


def list_customer_tickets(db: Session, customer_id: str):
    """List one customer's tickets."""
    return tickets.list_customer_tickets(db, customer_id)
