import threading
from typing import Any

import streamlit as st

from shero_frontend.auth_session import current_access_token, refresh_after_unauthorized

from shero_frontend.api_client import (
    create_ticket,
    get_conversation_messages,
    list_conversations,
    list_customer_orders,
    stream_chat_message,
)
from shero_frontend.cache import get_chat_executor
from shero_frontend.components.chat_messages import inject_chat_styles
from shero_frontend.helpers import (
    record_correlation_id,
    render_api_error,
    render_header_title,
)


def _resolve_future_result(future: Any) -> dict[str, Any]:
    try:
        return dict(future.result())
    except Exception:
        return {
            "ok": False,
            "error_code": "QUERY_ERROR",
            "message": "Something went wrong while processing your message.",
        }


def _run_streaming_chat_job(
    access_token: str,
    message: str,
    conversation_id: str | None,
    steps: list[dict[str, str]],
    steps_lock: threading.Lock,
    order_id: str | None = None,
) -> dict[str, Any]:
    final_response: dict[str, Any] | None = None
    for event in stream_chat_message(
        access_token=access_token,
        message=message,
        conversation_id=conversation_id,
        order_id=order_id,
    ):
        event_name = str(event.get("event", ""))
        if event_name == "step":
            step_entry = {
                "label": str(event.get("label", "Working")),
                "detail": str(event.get("detail", "")),
            }
            with steps_lock:
                steps.append(step_entry)
        elif event_name == "failed":
            return {
                "ok": False,
                "status_code": event.get("status_code"),
                "error_code": str(event.get("error_code", "ERROR")),
                "message": str(event.get("error", "Request failed")),
                "correlation_id": str(event.get("correlation_id", "")),
            }
        elif event_name == "completed":
            final_response = {
                "ok": True,
                "conversation_id": str(event.get("conversation_id", "")),
                "answer": str(event.get("answer", "")),
                "sources": event.get("sources", []),
                "correlation_id": str(event.get("correlation_id", "")),
            }

    if final_response is not None:
        return final_response
    return {
        "ok": False,
        "error_code": "STREAM_ERROR",
        "message": "Response stream ended before completion.",
    }


def _render_thinking_steps(steps: list[dict[str, str]]) -> None:
    thinking = st.status(":shimmer[Thinking]", type="compact", expanded=True)
    for idx, step in enumerate(steps):
        step_state = "complete"
        if idx == len(steps) - 1:
            step_state = "running"
        step_box = thinking.status(step["label"], type="step", state=step_state)
        if step.get("detail"):
            step_box.markdown(step["detail"])


@st.fragment(run_every="0.3s")
def _poll_pending_chat() -> None:
    pending_job = st.session_state.get("pending_chat_job")
    if not pending_job:
        return

    future = pending_job["future"]
    if not future.done():
        with pending_job["steps_lock"]:
            current_steps = list(pending_job["steps"])
        with st.chat_message("assistant"):
            _render_thinking_steps(current_steps)
        return

    st.session_state.pop("pending_chat_job", None)
    reply = _resolve_future_result(future)
    record_correlation_id(reply)
    if not reply.get("ok"):
        if reply.get("status_code") == 401:
            if not pending_job.get("retried") and (args := pending_job.get("request")):
                if token := refresh_after_unauthorized(args["access_token"]):
                    args = {**args, "access_token": token}
                    pending_job.update(request=args, retried=True,
                                       future=get_chat_executor().submit(_run_streaming_chat_job, **args))
                    st.session_state["pending_chat_job"] = pending_job
                    st.rerun(scope="app")
                    return
            reply["message"] = "The session could not authorize this request."
        st.session_state["pending_chat_error"] = reply
        st.rerun(scope="app")
        return

    new_conversation_id = str(reply.get("conversation_id", ""))
    previous_conversation_id = str(pending_job.get("conversation_id", ""))
    if new_conversation_id and new_conversation_id != previous_conversation_id:
        st.session_state["active_conversation_id"] = new_conversation_id
    st.rerun(scope="app")


def _render_sources(sources: list[Any], direct: bool = False) -> None:
    """Display saved FAQ citations and similarity scores."""
    if not sources:
        return
    if direct:
        st.caption(f"FAQ citations ({len(sources)})")
    container = st.container() if direct else st.expander(f"Sources ({len(sources)})", expanded=False)
    with container:
        for source in sources:
            if isinstance(source, dict):
                st.markdown(f"**{source.get('id', '')}**")
                if isinstance(source.get("similarity"), (int, float)):
                    st.caption(f"Confidence score (retrieval similarity): {source['similarity']:.0%}")
                if source.get("text"):
                    st.write(source["text"])
            else:
                st.markdown(f"- `{source}`")


def _render_fallback_orders(fallback: dict, message_id: str) -> None:
    """Show an owned order or a sortable, filterable list of owned orders."""
    orders = fallback.get("orders")
    if not isinstance(orders, list) or not orders:
        return
    labels = {
        "order_id": "Order ID", "order_date": "Order date", "product_name": "Product",
        "quantity": "Quantity", "unit_price": "Unit price", "order_total": "Order total",
        "order_status": "Status", "dispatched_date": "Dispatched",
        "estimated_delivery_date": "Estimated delivery", "delivered_date": "Delivered",
    }
    if not fallback.get("order_list"):
        st.table({"Field": list(labels.values()),
                  "Value": [orders[0].get(field) or "—" for field in labels]})
        return
    filter_field = st.selectbox("Filter by", ["order_status", "product_name"],
                                format_func=lambda field: labels[field], key=f"order_filter_field_{message_id}")
    filter_value = st.selectbox("Filter value", ["All", *sorted({str(row.get(filter_field) or "—") for row in orders})],
                                key=f"order_filter_value_{message_id}_{filter_field}")
    sort_field = st.selectbox("Sort orders", ["order_date", "product_name", "order_status", "order_total"],
                              format_func=lambda field: labels[field], key=f"order_sort_{message_id}")
    direction = st.selectbox("Sort direction", ["Descending", "Ascending"], key=f"order_direction_{message_id}")
    visible = [row for row in orders if filter_value == "All" or str(row.get(filter_field) or "—") == filter_value]
    visible.sort(key=lambda row: float(row.get(sort_field) or 0) if sort_field == "order_total"
                 else str(row.get(sort_field) or ""), reverse=direction == "Descending")
    st.dataframe([{label: row.get(field) or "—" for field, label in labels.items()}
                  for row in visible], hide_index=True, width="stretch")


def _select_ticket_order(access_token: str, key: str, default_order_id: str | None = None) -> str | None:
    """Offer only the signed-in customer's order IDs, plus no order."""
    response = list_customer_orders(access_token=access_token)
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to load orders")
    orders = response.get("data", []) if response.get("ok") else []
    if not isinstance(orders, list):
        orders = []
    names = {str(order["order_id"]): str(order.get("product_name") or "")
             for order in orders if isinstance(order, dict) and order.get("order_id")}
    options = [None, *sorted(names)]
    return st.selectbox(
        "Order ID (optional)", options, key=key,
        index=options.index(default_order_id) if default_order_id in options else 0,
        format_func=lambda order_id: "No order" if order_id is None
        else f"{order_id} — {names[order_id]}",
    )


def _render_fallback_ticket_form(access_token: str, conversation_id: str, message_id: str) -> None:
    """Ask for ticket details only after the model-free route requests them."""
    categories = (
        "Product issue", "Delivery issue", "Return or refund issue",
        "Order or cancellation issue", "Payment or account issue", "Support or other issue",
    )
    with st.form(f"fallback_ticket_{message_id}"):
        category = st.selectbox("Complaint category", categories)
        description = st.text_input("Description", help="Describe the issue in 6 to 8 words.")
        order_id = _select_ticket_order(access_token, f"fallback_order_{message_id}")
        submitted = st.form_submit_button("Create support ticket", type="primary")
    if not submitted:
        return
    if not 6 <= len(description.split()) <= 8:
        st.error("Please enter a 6 to 8 word description.")
        return
    response = create_ticket(access_token=access_token, conversation_id=conversation_id,
                             category=category, description=description, order_id=order_id)
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to create support ticket")
        return
    ticket_id = str(response.get("id", ""))
    st.session_state["selected_ticket_id"] = ticket_id
    st.session_state["active_view"] = "tickets"
    st.toast(f"Support ticket {ticket_id} created.", icon=":material/check_circle:")
    st.rerun()


def _render_chat_ticket_confirmation(access_token: str, message_id: str,
                                     suggested_order_id: str | None = None) -> tuple[str, str | None] | None:
    """Let the customer choose an order before confirming a chat-drafted ticket."""
    with st.form(f"confirm_ticket_{message_id}"):
        order_id = _select_ticket_order(access_token, f"confirm_order_{message_id}", suggested_order_id)
        submit = st.form_submit_button("Submit ticket", type="primary")
        cancel = st.form_submit_button("Cancel ticket")
    if submit:
        return "yes", order_id or ""
    if cancel:
        return "no", None
    return None


@st.dialog("Escalate to Support Ticket")
def _open_escalate_dialog(conversation_id: str) -> None:
    access_token = current_access_token()
    st.caption(f"Conversation: `{conversation_id}`")
    with st.form("escalate_ticket_form"):
        order_id = _select_ticket_order(access_token, f"escalate_order_{conversation_id}")
        submitted = st.form_submit_button("Create Ticket", type="primary", width="stretch")
    if not submitted:
        return
    response = create_ticket(
        access_token=access_token,
        conversation_id=conversation_id,
        order_id=order_id,
    )
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to create support ticket")
        return
    ticket_id = str(response.get("id", ""))
    st.session_state["selected_ticket_id"] = ticket_id
    st.session_state["active_view"] = "tickets"
    st.toast(f"Support ticket {ticket_id} created.", icon=":material/check_circle:")
    st.rerun()


def _render_empty_state(placeholder_text: str) -> str | None:
    st.markdown("<div style='height: 20vh;'></div>", unsafe_allow_html=True)
    _, center_col, _ = st.columns([1, 2.5, 1])
    with center_col:
        st.markdown(
            "<h2 style='text-align: center; margin-bottom: 1rem;'>How can we help you today?</h2>",
            unsafe_allow_html=True,
        )
        return st.chat_input(placeholder_text)


def _render_history(messages: list[dict[str, Any]]) -> None:
    inject_chat_styles()
    for msg in messages:
        sender = str(msg.get("sender", "assistant"))
        role = "user"
        if sender == "assistant":
            role = "assistant"
        content = str(msg.get("content", ""))
        sources = msg.get("sources", [])
        fallback = msg.get("fallback") or {}
        with st.chat_message(role):
            if role == "assistant":
                saved_steps = msg.get("steps", [])
                if saved_steps:
                    seconds = int(msg.get("seconds", 0))
                    unit = "seconds"
                    if seconds == 1:
                        unit = "second"
                    thinking = st.status(
                        f"Thought for {seconds} {unit}",
                        type="compact",
                        state="complete",
                        expanded=False,
                    )
                    for step in saved_steps:
                        step_box = thinking.status(step["label"], type="step", state="complete")
                        if step.get("detail"):
                            step_box.markdown(step["detail"])
            st.markdown(content)
            if role == "assistant" and isinstance(sources, list):
                _render_sources(sources, direct=fallback.get("mode") == "fallback")
            if role == "assistant" and isinstance(fallback, dict):
                _render_fallback_orders(fallback, str(msg.get("id", "")))


def _get_conversation_title(access_token: str, conversation_id: str) -> str:
    if not conversation_id:
        return "Shero Support Chat"
    response = list_conversations(access_token=access_token)
    if not response.get("ok"):
        return "Shero Support Chat"
    raw_items = response.get("data", [])
    if not isinstance(raw_items, list):
        return "Shero Support Chat"
    for item in raw_items:
        if str(item.get("id", "")) == conversation_id:
            title = str(item.get("title") or "").strip()
            if title:
                return title
    return "Shero Support Chat"


def render_chat_view() -> None:
    access_token = str(st.session_state.get("access_token", ""))
    conversation_id = str(st.session_state.get("active_conversation_id", ""))
    if conversation_id:
        title = _get_conversation_title(access_token, conversation_id)
        render_header_title(title)

    messages: list[dict[str, Any]] = []
    if conversation_id:
        response = get_conversation_messages(
            access_token=access_token,
            conversation_id=conversation_id,
        )
        record_correlation_id(response)
        if response.get("ok"):
            raw_messages = response.get("data", [])
            if isinstance(raw_messages, list):
                messages = raw_messages
        else:
            render_api_error(response, "Failed to load conversation messages")

    pending_error = st.session_state.pop("pending_chat_error", None)
    if isinstance(pending_error, dict):
        render_api_error(pending_error, "Failed to send message")

    placeholder_text = "Ask about orders, returns, refunds, or FAQs..."
    pending_job = st.session_state.get("pending_chat_job")
    has_activity = bool(messages) or bool(pending_job)
    prompt: str | None = None
    if not has_activity:
        prompt = _render_empty_state(placeholder_text)
    else:
        _render_history(messages)
        latest = messages[-1] if messages else {}
        latest_fallback = latest.get("fallback") or {}
        chat_ticket_confirmation = latest.get("sender") == "assistant" and latest.get("ticket_confirmation")
        needs_ticket_details = (latest.get("sender") == "assistant" and
                                latest_fallback.get("mode") == "fallback" and
                                latest_fallback.get("ticket_details"))
        if needs_ticket_details and conversation_id and not pending_job:
            _render_fallback_ticket_form(access_token, conversation_id, str(latest.get("id", "")))
        ticket_action = None
        if chat_ticket_confirmation and conversation_id and not pending_job:
            ticket_action = _render_chat_ticket_confirmation(
                access_token, str(latest.get("id", "")), latest.get("suggested_order_id"))
        if pending_job:
            with st.chat_message("user"):
                st.markdown(str(pending_job.get("prompt", "")))
            _poll_pending_chat()
        if conversation_id and not needs_ticket_details and not chat_ticket_confirmation:
            with st.bottom:
                if st.button(
                    "Escalate to Support Ticket",
                    icon=":material/support_agent:",
                    key="escalate_chat_btn",
                ):
                    _open_escalate_dialog(conversation_id)
        prompt = st.chat_input(placeholder_text, disabled=bool(pending_job))
        selected_order_id = None
        if ticket_action:
            prompt, selected_order_id = ticket_action

    if prompt:
        steps: list[dict[str, str]] = []
        steps_lock = threading.Lock()
        request = {"access_token": current_access_token(), "message": prompt,
                   "conversation_id": conversation_id or None, "steps": steps, "steps_lock": steps_lock,
                   "order_id": selected_order_id if has_activity else None}
        future = get_chat_executor().submit(_run_streaming_chat_job, **request)
        st.session_state["pending_chat_job"] = {
            "prompt": prompt,
            "conversation_id": conversation_id,
            "future": future,
            "request": request,
            "steps": steps,
            "steps_lock": steps_lock,
        }
        st.rerun()
