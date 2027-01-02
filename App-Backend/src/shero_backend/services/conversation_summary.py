"""Create a simple summary from a customer's conversation."""
from shero_backend.repositories.conversations import get_conversation, list_messages
from shero_backend.services.safety import redact


def summarize_conversation(db, conversation_id: str, customer_id: str) -> str:
    """Summarize the customer's substantive messages for a new ticket."""
    if not conversation_id or not get_conversation(db, conversation_id, customer_id):
        raise ValueError("Conversation not found for this customer")
    messages = list_messages(db, conversation_id)
    if not messages:
        raise ValueError("Cannot create a ticket for an empty conversation")
    customer_messages = [" ".join(message.content.split()) for message in messages
                        if message.sender == "customer" and message.content.strip().lower() not in {"yes", "confirm", "no", "cancel"}]
    if not customer_messages:
        raise ValueError("Cannot summarize a conversation without a customer request")
    return redact("Customer: " + " ".join(customer_messages[-2:])[:1000])[0]
