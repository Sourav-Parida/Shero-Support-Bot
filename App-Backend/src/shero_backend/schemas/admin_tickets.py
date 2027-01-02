"""Request bodies and allowed values for admin ticket changes."""

from typing import Literal

from pydantic import BaseModel

Status = Literal["queued", "assigned", "reassigned", "in_review", "pending_customer", "pending_action", "resolved", "rejected"]


class AssignRequest(BaseModel):
    reviewer_id: str
