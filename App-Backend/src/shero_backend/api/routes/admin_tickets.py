"""Administrator ticket inspection, assignment, editing, and audit routes."""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from shero_backend.api.routes.admin import current_admin
from shero_backend.api.routes.auth import AuthContext, get_db
from shero_backend.api.routes.chat import _message_response
from shero_backend.api.routes.tickets import _reviewer_ticket
from shero_backend.schemas.admin_tickets import AssignRequest, Status
from shero_backend.services import admin_tickets_service

router = APIRouter(prefix="/admin", tags=["admin tickets"])
@router.get("/reviewers")
def admin_reviewers(auth: Annotated[AuthContext, Depends(current_admin)],
                    db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """List active reviewers available for ticket assignment."""
    return [{"id": reviewer.id, "name": reviewer.name}
            for reviewer in admin_tickets_service.list_reviewers(db)]


@router.get("/tickets")
def admin_tickets(auth: Annotated[AuthContext, Depends(current_admin)],
                  db: Annotated[Session, Depends(get_db)],
                  status: Status | None = None, reviewer_id: str | None = None) -> list[dict]:
    """List tickets, optionally filtering by status or assigned reviewer."""
    return [_reviewer_ticket(ticket) for ticket in admin_tickets_service.list_admin_tickets(db, status, reviewer_id)]


@router.get("/tickets/{ticket_id}")
def admin_ticket(ticket_id: str, auth: Annotated[AuthContext, Depends(current_admin)],
                 db: Annotated[Session, Depends(get_db)]) -> dict:
    """Inspect one ticket and its summary."""
    try:
        return _reviewer_ticket(admin_tickets_service.get_ticket(db, ticket_id))
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.get("/conversations/{conversation_id}/messages")
def admin_conversation_messages(conversation_id: str,
                                auth: Annotated[AuthContext, Depends(current_admin)],
                                db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """Inspect a customer's conversation messages as an admin."""
    try:
        return [_message_response(message) for message in admin_tickets_service.admin_conversation_messages(db, conversation_id)]
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.patch("/tickets/{ticket_id}/assign")
def assign_ticket(ticket_id: str, request: AssignRequest,
                  auth: Annotated[AuthContext, Depends(current_admin)],
                  db: Annotated[Session, Depends(get_db)]) -> dict:
    """Assign a ticket to an active reviewer and record the change."""
    try:
        ticket = admin_tickets_service.assign_ticket(db, ticket_id, request.reviewer_id, auth.user.id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return _reviewer_ticket(ticket)


@router.get("/tickets/{ticket_id}/audit")
def ticket_audit(ticket_id: str, auth: Annotated[AuthContext, Depends(current_admin)],
                 db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """Return a ticket's recorded changes in chronological order."""
    try:
        entries = admin_tickets_service.list_ticket_audit(db, ticket_id)
    except LookupError as exc:
        raise HTTPException(404, str(exc)) from exc
    return [{"id": entry.id, "actor_id": entry.actor_id, "action": entry.action,
             "changes": json.loads(entry.changes), "created_at": entry.created_at}
            for entry in entries]
