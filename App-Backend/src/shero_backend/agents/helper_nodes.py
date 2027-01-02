"""Formatting and ticket-parsing helpers for chat graph nodes."""

from datetime import date

from shero_backend.agents.constants import (
    CANCEL,
    CONFIRM,
    DATE_FIELDS,
    ORDER_LABELS,
)
from shero_backend.agents.prompts import FAQ_MISS_FALLBACK


def _display_order_value(key, value):
    if value is None:
        return "unavailable"

    if key in DATE_FIELDS:
        try:
            return date.fromisoformat(str(value)).strftime("%d %b %Y")
        except ValueError:
            pass

    return value


def _format_order(order):
    return "  \n".join(
        f"{label}: {_display_order_value(key, order[key])}"
        for key, label in ORDER_LABELS.items()
        if key in order
    )


def _format_one_result(item):
    name, result = item["name"], item["result"]

    if not result["found"]:
        return FAQ_MISS_FALLBACK if name == "search_faq" else result["message"]

    if name == "list_orders":
        return "\n\n".join(
            _format_order(order) for order in result["orders"]
        ) or "You have no orders."

    if name == "search_faq":
        matches = result.get("matches") or [result]

        return "\n\n".join(
            f"{match['answer']}\n"
            f"Source: {match['article_id']} - {match['title']} "
            f"({match['source']}, similarity {match['similarity']:.3f})"
            for match in matches
        )

    if "product_name" in result and "order_status" in result:
        return _format_order(result)

    status = result.get("status") or "unavailable"

    delivery_date = _display_order_value(
        "estimated_delivery_date",
        result.get("estimated_delivery_date"),
    )

    event = result.get("last_event") or "unavailable"

    return (
        f"{result['order_id']}: {status}. "
        f"Estimated delivery: {delivery_date}. Last event: {event}."
    )


def ticket_answer(message):
    answer = message.lower().strip(".! ")
    return answer if answer in CONFIRM | CANCEL else None
