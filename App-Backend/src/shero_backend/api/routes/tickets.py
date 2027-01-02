"""Customer tickets and reviewer workflow routes."""

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from shero_backend.api.routes.auth import AuthContext, current_reviewer, current_user, get_db
from shero_backend.models.ticket import Ticket
from shero_backend.services import customer_ticket_service, reviewer_ticket_service
from shero_backend.schemas.tickets import CreateTicketRequest, Decision, ReviewRequest

customer_router = APIRouter(prefix="/tickets", tags=["tickets"])
reviewer_router = APIRouter(prefix="/reviewer/tickets", tags=["reviewer tickets"])
def _customer_ticket(ticket: Ticket) -> dict:
    """Show only information already published to the customer."""
    published = ticket.reply_published_at is not None
    return {"id": ticket.id, "conversation_id": ticket.conversation_id,
            "order_id": ticket.order_id, "status": ticket.status,
            "category": ticket.category, "summary": ticket.summary,
            "description": ticket.description,
            "decision": ticket.decision if published else None,
            "reply": ticket.public_reply if published else None,
            "reply_published_at": ticket.reply_published_at,
            "created_at": ticket.created_at, "updated_at": ticket.updated_at}


def _reviewer_ticket(ticket: Ticket) -> dict:
    """Show the ticket to a reviewer."""
    return {**_customer_ticket(ticket), "customer_id": ticket.customer_id,
            "assigned_reviewer_id": ticket.assigned_reviewer_id,
            "summary": ticket.summary, "decision": ticket.decision}


def _ticket_for_reviewer(db: Session, ticket_id: str) -> Ticket:
    """Find a ticket or return a 404 response."""
    try:
        return reviewer_ticket_service.get_ticket(db, ticket_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@customer_router.post("", status_code=201)
def create_ticket(request: CreateTicketRequest, auth: Annotated[AuthContext, Depends(current_user)],
                  db: Annotated[Session, Depends(get_db)]) -> dict:
    """Create a ticket from the caller's conversation and optional order."""
    try:
        ticket = customer_ticket_service.submit_ticket(
            db, customer_id=auth.user.id, conversation_id=request.conversation_id,
            order_id=request.order_id, category=request.category, description=request.description,
        )
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _customer_ticket(ticket)


@customer_router.get("")
def list_customer_tickets(auth: Annotated[AuthContext, Depends(current_user)],
                          db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """List tickets owned by the signed-in user."""
    return [_customer_ticket(ticket) for ticket in customer_ticket_service.list_customer_tickets(db, auth.user.id)]


@customer_router.get("/{ticket_id}")
def customer_ticket(ticket_id: str, auth: Annotated[AuthContext, Depends(current_user)],
                    db: Annotated[Session, Depends(get_db)]) -> dict:
    """Return one owned ticket with only its published reply."""
    try:
        ticket = customer_ticket_service.get_customer_ticket(db, ticket_id, auth.user.id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return _customer_ticket(ticket)


@reviewer_router.get("")
def list_reviewer_tickets(auth: Annotated[AuthContext, Depends(current_reviewer)],
                          db: Annotated[Session, Depends(get_db)],
                          status: str | None = None,
                          assignment: Literal["all", "mine", "unassigned"] = "all") -> list[dict]:
    """Filter the review queue by status and assignment."""
    return [_reviewer_ticket(ticket) for ticket in reviewer_ticket_service.list_review_queue(
        db, status, assignment, auth.user.id)]


@reviewer_router.get("/{ticket_id}")
def reviewer_ticket(ticket_id: str, auth: Annotated[AuthContext, Depends(current_reviewer)],
                    db: Annotated[Session, Depends(get_db)]) -> dict:
    """Inspect a ticket and the conversation that produced it."""
    try:
        ticket, messages = reviewer_ticket_service.reviewer_messages(db, ticket_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return {**_reviewer_ticket(ticket), "messages": [
        {"id": message.id, "sender": message.sender, "content": message.content,
         "created_at": message.created_at} for message in messages]}


@reviewer_router.post("/{ticket_id}/publish")
def publish_reply(ticket_id: str, request: ReviewRequest, auth: Annotated[AuthContext, Depends(current_reviewer)],
                  db: Annotated[Session, Depends(get_db)]) -> dict:
    """Atomically submit and publish a final decision and reply."""
    try:
        ticket = reviewer_ticket_service.publish_review(db, ticket_id, auth.user.id, request.decision, request.reply)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(403, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(409, str(exc)) from exc
    return _reviewer_ticket(ticket)
