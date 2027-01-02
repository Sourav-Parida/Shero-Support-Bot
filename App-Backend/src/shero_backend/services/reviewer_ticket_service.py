"""Reviewer ticket queue, transcripts, and reply publishing."""

from datetime import datetime, timezone

from sqlalchemy.orm import Session

from shero_backend.repositories import conversations, database, tickets


def get_ticket(db: Session, ticket_id: str):
    """Find a ticket or signal that it does not exist."""
    ticket = tickets.get_ticket(db, ticket_id)
    if ticket is None:
        raise LookupError("Ticket not found")
    return ticket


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
