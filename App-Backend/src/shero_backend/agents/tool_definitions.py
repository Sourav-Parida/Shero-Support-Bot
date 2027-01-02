"""Supervisor-facing LangChain tools; LangGraph still controls execution.

The graph invokes its existing nodes, not these tools directly. If a tool is
invoked independently, customer identity must come from trusted runnable config,
never from a model-supplied argument.
"""

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from shero_backend.config.intent_labels import Intent
from shero_backend.models.ticket import TicketCategory
from shero_backend.tools.create_ticket import prepare_ticket
from shero_backend.tools.order_lookup import list_orders as list_customer_orders
from shero_backend.tools.order_lookup import lookup_order as lookup_customer_order
from shero_backend.tools.search_faq import search_faq as search_approved_faq


@tool
def search_faq(query: str, intent: Intent) -> dict:
    """Search approved store FAQs for the supplied question."""
    return search_approved_faq(query)


@tool
def lookup_order(order_id: str, intent: Intent, config: RunnableConfig) -> dict:
    """Get all available details of a specific order belonging to the signed-in customer."""
    customer_id = config.get("configurable", {}).get("customer_id")
    return lookup_customer_order(order_id, customer_id=customer_id)


@tool
def list_orders(
    intent: Intent,
    config: RunnableConfig,
    limit: int | None = None,
    oldest: bool = False,
    start: int | None = None,
    end: int | None = None,
) -> dict:
    """List all available order details for the signed-in customer.

    Pass limit (e.g. 5 for 'last 5 orders') to return only the most recent orders,
    or set oldest=True with limit to return the earliest orders. For an inclusive
    range, pass start and end: positive counts newest first, negative oldest first.
    For example, start=5,end=5 selects the fifth newest; start=-1,end=-5
    selects the five oldest. Omit start and end for the limit-based behavior.
    """
    customer_id = config.get("configurable", {}).get("customer_id")
    options = {"limit": limit, "oldest": oldest}
    if start is not None or end is not None:
        options.update(start=start, end=end)
    return list_customer_orders(customer_id=customer_id, **options)


@tool
def create_ticket(category: TicketCategory, summary: str, contact_channel: str,
                    intent: Intent, order_id: str = "") -> dict:
    """Prepare a ticket draft for customer confirmation, not a submitted ticket."""
    return prepare_ticket({"category": category, "summary": summary,
                            "contact_channel": contact_channel, "order_id": order_id})


TOOLS = [search_faq, lookup_order, list_orders, create_ticket]
