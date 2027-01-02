"""Dashboard metric definitions for cohorts created in an inclusive UTC date range."""
from datetime import date

from sqlalchemy.orm import Session

from . import queries

OPEN_STATUSES = ("queued", "assigned", "reassigned", "pending_customer", "pending_action")
ELIGIBLE_STATUSES = (*OPEN_STATUSES, "resolved", "rejected")


def dashboard_analytics(db: Session, start_date: date | None = None,
                        end_date: date | None = None) -> dict:
    """Assemble metrics from database aggregates for the selected cohort."""
    intents = queries.intent_counts(db, start_date, end_date)
    total_messages = sum(intents.values())
    statuses = queries.ticket_status_counts(db, start_date, end_date)
    eligible = sum(statuses.get(status, 0) for status in ELIGIBLE_STATUSES)
    resolved = statuses.get("resolved", 0)
    open_statuses = {status: statuses[status] for status in OPEN_STATUSES if statuses.get(status, 0)}
    return {
        "period": {"start_date": start_date.isoformat() if start_date else None,
                   "end_date": end_date.isoformat() if end_date else None, "timezone": "UTC"},
        "intent_distribution": {"total_messages": total_messages, "counts": intents,
                                "percentages": {key: round(count * 100 / total_messages, 2)
                                                for key, count in intents.items()}},
        "ticket_resolution": {"resolved": resolved, "eligible": eligible,
                              "rate": resolved / eligible if eligible else None},
        "escalation_count": sum(statuses.values()),
        "unresolved_requests": {"total": sum(open_statuses.values()), "by_status": open_statuses},
        "metric_notes": {
            "intent_distribution": "Customer messages by recorded intent; missing labels are unknown.",
            "ticket_resolution": "Current resolved status divided by tickets in recognized open, resolved, or rejected statuses; not confirmed chat resolution.",
            "escalation_count": "Tickets created for human support, counted once per ticket.",
            "unresolved_requests": "Tickets currently open; excludes chats without tickets.",
            "period": "Inclusive UTC creation dates; ticket status is current, not historical as of the end date.",
        },
    }


def monitor_analytics(db: Session, start_date: date | None = None,
                      end_date: date | None = None) -> dict:
    """Return existing all-time monitor fields and date-filtered dashboard metrics."""
    intents = queries.recorded_intent_counts(db)
    outcomes = queries.outcome_counts(db)
    statuses = queries.ticket_status_counts(db)
    turns = sum(outcomes.values())
    total_tickets = sum(statuses.values())
    resolved = statuses.get("resolved", 0)
    return {
        "conversations": queries.count_conversations(db),
        "message_intents": intents,
        "recorded_turns": turns,
        "outcomes": outcomes,
        "unresolved_message_intents": queries.unresolved_outcome_counts(db),
        "automated_answer_rate": outcomes.get("answered", 0) / turns if turns else None,
        "fallback_rate": outcomes.get("fallback", 0) / turns if turns else None,
        "tickets": total_tickets,
        "escalations": total_tickets,
        "resolved_tickets": resolved,
        "ticket_resolution_rate": resolved / total_tickets if total_tickets else None,
        "average_response_seconds": queries.average_response_seconds(db),
        **dashboard_analytics(db, start_date, end_date),
    }
