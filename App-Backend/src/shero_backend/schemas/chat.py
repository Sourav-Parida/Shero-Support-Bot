"""Request bodies for customer chat."""

from pydantic import BaseModel, Field


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=4000)
    conversation_id: str | None = None
    stream: bool = True
    order_id: str | None = None
