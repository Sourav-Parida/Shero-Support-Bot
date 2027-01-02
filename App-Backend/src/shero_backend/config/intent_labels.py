"""Allowed message intent labels for chat and agent tools."""

from typing import Literal, get_args

Intent = Literal[
    "faq", "order_status", "complaint", "human_handoff", "greeting", "unsupported", "unknown",
    "orders", "draft_ticket", "human_escalation", "greetings",
]
INTENTS = frozenset(get_args(Intent))
