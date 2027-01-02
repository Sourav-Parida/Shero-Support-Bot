"""Dashboard metric definitions for cohorts created in an inclusive UTC date range."""
from datetime import date

from sqlalchemy.orm import Session

from . import monitor_queries as queries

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
    }



def report(db: Session, start_date: date | None = None, end_date: date | None = None) -> dict:
    """Return the legacy and dashboard metrics for a valid date range."""
    if start_date and end_date and start_date > end_date:
        raise ValueError("start_date must not be after end_date")
    counts = queries.monitor_counts(db)
    outcomes = counts["outcomes"]
    turns = sum(outcomes.values())
    tickets = counts["tickets"]
    return {**counts, "recorded_turns": turns,
            "automated_answer_rate": outcomes.get("answered", 0) / turns if turns else None,
            "fallback_rate": outcomes.get("fallback", 0) / turns if turns else None,
            "escalations": tickets,
            "ticket_resolution_rate": counts["resolved_tickets"] / tickets if tickets else None,
            **dashboard_analytics(db, start_date, end_date)}
