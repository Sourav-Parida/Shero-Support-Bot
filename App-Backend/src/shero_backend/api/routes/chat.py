"""Authenticated customer chat and conversation history routes."""

import json
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from shero_backend.api.routes.auth import AuthContext, current_user, get_db
from shero_backend.services.chat_service import handle_message, handle_message_stream
from shero_backend.services.conversation_service import (
    delete_conversation,
    get_messages,
    list_conversations,
)
from shero_backend.schemas.chat import ChatRequest

router = APIRouter(tags=["chat"])


def _send_stream(db: Session, user_id: str, message: str, conversation_id: str | None = None,
                 order_id: str | None = None) -> StreamingResponse:
    def event_stream():
        try:
            for event in handle_message_stream(db, user_id, message, conversation_id, order_id=order_id):
                yield json.dumps(event) + "\n"
        except LookupError:
            yield json.dumps({"event": "failed", "error_code": "NOT_FOUND", "error": "Conversation not found"}) + "\n"
        except ValueError as exc:
            yield json.dumps({"event": "failed", "error_code": "VALIDATION_ERROR", "error": str(exc)}) + "\n"
        except Exception:
            yield json.dumps({"event": "failed", "error_code": "INTERNAL_ERROR", "error": "Failed to process message"}) + "\n"

    return StreamingResponse(event_stream(), media_type="application/x-ndjson")


def _send(db: Session, user_id: str, message: str, conversation_id: str | None = None,
          order_id: str | None = None) -> dict:
    """Save one customer message and its answer in a transaction."""
    try:
        result = handle_message(db, user_id, message, conversation_id, order_id=order_id)
    except LookupError:
        raise HTTPException(404, "Conversation not found") from None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return result


def _message_response(message) -> dict:
    """Expose a message and all stored FAQ source IDs."""
    reference = message.source_reference
    if reference:
        try:
            sources = json.loads(reference)
            if not isinstance(sources, list):
                sources = [reference]
        except ValueError:
            sources = [reference]
    else:
        sources = []
    thinking = {}
    if getattr(message, "thinking_json", None):
        try:
            parsed = json.loads(message.thinking_json)
            if isinstance(parsed, dict):
                thinking = parsed
        except ValueError:
            thinking = {}
    return {"id": message.id, "sender": message.sender, "content": message.content,
            "intent": message.intent, "source_type": message.source_type,
            "sources": sources, "steps": thinking.get("steps", []),
            "seconds": thinking.get("seconds", 0), "mode": thinking.get("mode"), "fallback": thinking.get("fallback"),
            "ticket_confirmation": thinking.get("ticket_confirmation", False),
            "suggested_order_id": thinking.get("suggested_order_id"),
            "created_at": message.created_at}


@router.post("/chat")
def chat(request: ChatRequest, auth: Annotated[AuthContext, Depends(current_user)],
         db: Annotated[Session, Depends(get_db)]):
    """Start or continue a conversation and return the RAG answer."""
    if request.stream:
        return _send_stream(db, auth.user.id, request.message, request.conversation_id, request.order_id)
    return _send(db, auth.user.id, request.message, request.conversation_id, request.order_id)


@router.get("/conversations")
def conversations(auth: Annotated[AuthContext, Depends(current_user)],
                  db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """List conversations owned by the signed-in user."""
    return [{"id": item.id, "title": item.title, "created_at": item.created_at}
            for item in list_conversations(db, auth.user.id)]


@router.get("/conversations/{conversation_id}/messages")
def conversation_messages(conversation_id: str, auth: Annotated[AuthContext, Depends(current_user)],
                          db: Annotated[Session, Depends(get_db)]) -> list[dict]:
    """Return the signed-in user's conversation history."""
    try:
        messages = get_messages(db, auth.user.id, conversation_id)
    except LookupError:
        raise HTTPException(404, "Conversation not found") from None
    return [_message_response(message) for message in messages]


@router.delete("/conversations/{conversation_id}")
def remove_conversation(conversation_id: str,
                        auth: Annotated[AuthContext, Depends(current_user)],
                        db: Annotated[Session, Depends(get_db)]) -> dict:
    """Delete an owned conversation and its messages."""
    try:
        delete_conversation(db, auth.user.id, conversation_id)
    except LookupError:
        raise HTTPException(404, "Conversation not found") from None
    return {"deleted": True, "conversation_id": conversation_id}
