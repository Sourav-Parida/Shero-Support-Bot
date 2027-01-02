"""Read-only SQLAlchemy queries used by admin analytics."""

from datetime import date, datetime, time, timedelta

from sqlalchemy import and_, func, literal_column, or_, select
from sqlalchemy.orm import Session, aliased

from shero_backend.models.conversation import Conversation, Message
from shero_backend.models.ticket import Ticket


def _within_dates(query, column, start_date: date | None, end_date: date | None):
    """Filter creation timestamps by an inclusive UTC date range."""
    if start_date is not None:
        query = query.where(column >= datetime.combine(start_date, time.min))
    if end_date is not None and end_date != date.max:
        query = query.where(column < datetime.combine(end_date + timedelta(days=1), time.min))
    return query


def intent_counts(db: Session, start_date: date | None = None,
                end_date: date | None = None) -> dict[str, int]:
    """Count customer messages by normalized intent, including unknown labels."""
    intent = func.coalesce(func.nullif(func.trim(Message.intent), ""), "unknown")
    query = select(intent, func.count()).where(Message.sender == "customer").group_by(intent)
    return dict(db.execute(_within_dates(query, Message.created_at, start_date, end_date)).all())


def ticket_status_counts(db: Session, start_date: date | None = None,
                        end_date: date | None = None) -> dict[str, int]:
    """Count current ticket statuses for tickets created in the selected period."""
    query = select(Ticket.status, func.count()).group_by(Ticket.status)
    return dict(db.execute(_within_dates(query, Ticket.created_at, start_date, end_date)).all())



def monitor_counts(db: Session) -> dict:
    """Collect legacy per-turn monitor metrics from the database."""
    intents = dict(db.execute(select(Message.intent, func.count()).where(
        Message.sender == "customer", Message.intent.is_not(None)).group_by(Message.intent)).all())

    outcomes = dict(db.execute(select(Message.outcome, func.count()).where(
        Message.sender == "assistant", Message.outcome.is_not(None)).group_by(Message.outcome)).all())

    total_tickets = db.scalar(select(func.count()).select_from(Ticket)) or 0
    resolved = db.scalar(select(func.count()).select_from(Ticket).where(Ticket.status == "resolved")) or 0

    prior = aliased(Message, name="prior_message")

    if db.get_bind().dialect.name == "sqlite":
        prior_tie, current_tie = literal_column("prior_message.rowid"), literal_column("messages.rowid")
    else:
        prior_tie, current_tie = prior.id, Message.id

    previous_intent = (select(prior.intent).where(
        prior.conversation_id == Message.conversation_id, prior.sender == "customer",
        or_(prior.created_at < Message.created_at,
            and_(prior.created_at == Message.created_at, prior_tie < current_tie)),
    ).order_by(prior.created_at.desc(), prior_tie.desc()).limit(1).correlate(Message).scalar_subquery())

    intent_label = func.coalesce(func.nullif(previous_intent, ""), "unknown")
    unresolved = dict(db.execute(select(intent_label, func.count()).where(
        Message.sender == "assistant", Message.outcome.in_(("fallback", "pending", "handoff_offered")),
    ).group_by(intent_label)).all())

    return {"conversations": db.scalar(select(func.count()).select_from(Conversation)) or 0,
            "message_intents": intents, "outcomes": outcomes,
            "unresolved_message_intents": unresolved, "tickets": total_tickets,
            "resolved_tickets": resolved,
            "average_response_seconds": db.scalar(select(func.avg(Message.response_seconds)))}
