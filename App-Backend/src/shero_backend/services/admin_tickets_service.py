"""Administrator ticket management."""

from sqlalchemy.orm import Session

from shero_backend.repositories import conversations, database, tickets, users
from shero_backend.services.reviewer_ticket_service import get_ticket as get_ticket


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


def list_ticket_audit(db: Session, ticket_id: str):
    """Return the history of an existing ticket."""
    get_ticket(db, ticket_id)
    return tickets.list_audit(db, ticket_id)
