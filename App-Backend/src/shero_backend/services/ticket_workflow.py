"""Customer, reviewer, and admin ticket workflows."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from shero_backend.repositories import conversations, database, tickets, users


def get_ticket(db: Session, ticket_id: str):
    """Find a ticket or signal that it does not exist."""
    ticket = tickets.get_ticket(db, ticket_id)
    if ticket is None:
        raise LookupError("Ticket not found")
    return ticket


def get_customer_ticket(db: Session, ticket_id: str, customer_id: str):
    """Find a ticket belonging to one customer."""
    ticket = tickets.get_customer_ticket(db, ticket_id, customer_id)
    if ticket is None:
        raise LookupError("Ticket not found")
    return ticket


def list_customer_tickets(db: Session, customer_id: str):
    """List one customer's tickets."""
    return tickets.list_customer_tickets(db, customer_id)


def list_review_queue(db: Session, status: str | None, assignment: str, reviewer_id: str):
    """List reviewer tickets with the requested filters."""
    return tickets.list_review_queue(db, status, assignment, reviewer_id)


def reviewer_messages(db: Session, ticket_id: str):
    """Return a ticket and the conversation that produced it."""
    ticket = get_ticket(db, ticket_id)
    return ticket, conversations.list_messages(db, ticket.conversation_id)


def publish_review(db: Session, ticket_id: str, reviewer_id: str, decision: str, reply: str):
    """Atomically publish a reviewer's decision and commit its audit history."""
    ticket = get_ticket(db, ticket_id)
    if ticket.assigned_reviewer_id not in (None, reviewer_id):
        raise PermissionError("Ticket is not assigned to you")
    if ticket.reply_published_at is not None:
        raise RuntimeError("Reply is already published")
    reply = reply.strip()
    if not reply:
        raise ValueError("Reply cannot be empty")
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    status = {"refund": "resolved", "return": "resolved", "replacement": "resolved",
              "more_information_needed": "pending_customer", "out_of_policy": "rejected"}.get(decision, "pending_action")
    claimed = ticket.assigned_reviewer_id is None
    if not tickets.publish_atomic(db, ticket_id, reviewer_id, decision=decision, public_reply=reply,
                                  reply_published_at=now, status=status,
                                  resolved_at=now if status in {"rejected", "resolved"} else None):
        database.rollback(db)
        raise RuntimeError("Ticket was assigned or reviewed by another reviewer")
    database.refresh(db, ticket)
    if claimed:
        tickets.record_audit(db, ticket.id, reviewer_id, "assigned", {"reviewer_id": reviewer_id})
    tickets.record_audit(db, ticket.id, reviewer_id, "published",
                         {"status": ticket.status, "decision": ticket.decision, "reply": ticket.public_reply})
    database.commit(db)
    return ticket


def list_reviewers(db: Session):
    """List active reviewers for administrator assignment."""
    return users.list_active_reviewers(db)


def list_admin_tickets(db: Session, status: str | None, reviewer_id: str | None):
    """List tickets visible to an administrator."""
    return tickets.list_admin_queue(db, status, reviewer_id)


def admin_conversation_messages(db: Session, conversation_id: str):
    """List messages in an existing conversation for an administrator."""
    if conversations.get_any_conversation(db, conversation_id) is None:
        raise LookupError("Conversation not found")
    return conversations.list_messages(db, conversation_id)


def assign_ticket(db: Session, ticket_id: str, reviewer_id: str, actor_id: str):
    """Assign an active reviewer and record the change."""
    ticket = get_ticket(db, ticket_id)
    reviewer = users.get_user(db, reviewer_id)
    if reviewer is None or reviewer.role != "reviewer" or not reviewer.is_active:
        raise ValueError("Choose an active reviewer")
    old_reviewer_id, old_status = ticket.assigned_reviewer_id, ticket.status
    if old_reviewer_id != reviewer.id:
        changes = {"assigned_reviewer_id": reviewer.id}
        if old_reviewer_id is not None:
            changes.update(status="reassigned", resolved_at=None)
        elif old_status == "queued":
            changes["status"] = "assigned"
        tickets.update_ticket(db, ticket, **changes)
        audit = {"from": old_reviewer_id, "to": reviewer.id}
        if old_status != ticket.status:
            audit.update(status_from=old_status, status_to=ticket.status)
        tickets.record_audit(db, ticket.id, actor_id, "assigned", audit)
        database.commit(db)
    return ticket


def update_admin_ticket(db: Session, ticket_id: str, actor_id: str, changes: dict):
    """Update status, decision, or a published reply and commit its audit."""
    ticket = get_ticket(db, ticket_id)
    if not changes or any(value is None for value in changes.values()):
        raise ValueError("Provide a status, decision, or published_reply")
    if "status" in changes and changes["status"] not in {
        "queued", "assigned", "reassigned", "pending_customer",
        "pending_action", "resolved", "rejected",
    }:
        raise ValueError("Invalid ticket status")
    if "published_reply" in changes:
        if ticket.reply_published_at is None:
            raise RuntimeError("Reply has not been published")
        changes["published_reply"] = changes["published_reply"].strip()
        if not changes["published_reply"]:
            raise ValueError("Published reply cannot be empty")
    field_names = {"published_reply": "public_reply", "status": "status", "decision": "decision"}
    old = {key: getattr(ticket, field_names[key]) for key in changes}
    values = {field_names[key]: value for key, value in changes.items()}
    if "status" in changes:
        values["resolved_at"] = (datetime.now(timezone.utc).replace(tzinfo=None)
                                  if changes["status"] in {"resolved", "rejected"} else None)
    tickets.update_ticket(db, ticket, **values)
    tickets.record_audit(db, ticket.id, actor_id, "updated", {"old": old, "new": changes})
    database.commit(db)
    return ticket


def list_ticket_audit(db: Session, ticket_id: str):
    """Return the history of an existing ticket."""
    get_ticket(db, ticket_id)
    return tickets.list_audit(db, ticket_id)
