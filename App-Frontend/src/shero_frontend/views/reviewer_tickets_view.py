from typing import Any

import streamlit as st

from shero_frontend.auth_session import current_access_token

from shero_frontend.api_client import (
    reviewer_get_ticket,
    reviewer_list_tickets,
    reviewer_publish_reply,
    reviewer_save_draft,
)
from shero_frontend.components.chat_messages import inject_chat_styles
from shero_frontend.helpers import (
    format_label,
    format_timestamp,
    record_correlation_id,
    render_api_error,
    render_header_title,
    status_badge_style,
)

REVIEWER_STATUSES = [
    "assigned",
    "reassigned",
    "pending_customer",
    "pending_action",
    "resolved",
    "rejected",
]

DECISIONS = [
    "refund",
    "return",
    "replacement",
    "out_of_policy",
    "more_information_needed",
]


def _compute_kpis(tickets: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "total": len(tickets),
        "pending": 0,
        "published": 0,
    }
    for ticket in tickets:
        status = str(ticket.get("status", "")).lower()
        if status in ("pending_customer", "pending_action"):
            counts["pending"] += 1
        if ticket.get("reply_published_at"):
            counts["published"] += 1
    return counts


def _get_reviewer_drafts() -> dict[str, dict[str, str]]:
    drafts = st.session_state.get("reviewer_drafts")
    if not isinstance(drafts, dict):
        drafts = {}
        st.session_state["reviewer_drafts"] = drafts
    return drafts


def _render_conversation_transcript(messages: list[dict[str, Any]]) -> None:
    if not messages:
        st.caption("No messages found in this conversation.")
        return

    inject_chat_styles()
    for message in messages:
        sender = str(message.get("sender", "assistant")).lower()
        role = "user"
        if sender == "assistant":
            role = "assistant"
        with st.chat_message(role):
            st.write(str(message.get("content", "")))


def _render_ticket_detail(access_token: str, ticket_id: str) -> None:
    response = reviewer_get_ticket(access_token=access_token, ticket_id=ticket_id)
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to load ticket details")
        return

    status = str(response.get("status", "unknown"))
    color, icon = status_badge_style(status)
    order_label = str(response.get("order_id") or "—")

    st.subheader(f"Ticket `{ticket_id}`")
    meta1, meta2, meta3 = st.columns(3)
    with meta1:
        st.markdown(f"**Status:** :{color}[{icon} {format_label(status)}]")
    with meta2:
        st.markdown(f"**Order ID:** `{order_label}`")
    with meta3:
        st.markdown(f"**Updated:** {format_timestamp(response.get('updated_at'))}")

    summary = str(response.get("summary") or "").strip()
    if summary:
        st.markdown("**Conversation Summary**")
        summary_lines = []
        for part in summary.split(" | "):
            cleaned = part.strip()
            if cleaned:
                summary_lines.append(cleaned)
        if summary_lines:
            st.info("\n\n".join(summary_lines))

    messages = response.get("messages", [])
    if not isinstance(messages, list):
        messages = []
    with st.expander("Conversation Transcript", expanded=False):
        _render_conversation_transcript(messages)

    st.markdown("#### Assessment & Reply")
    published_at = response.get("reply_published_at")
    if published_at:
        decision = response.get("decision")
        reply_text = str(response.get("reply") or response.get("draft_reply") or "").strip()
        if decision:
            st.markdown(f"**Decision:** {format_label(decision)}")
        st.success(reply_text or "No reply text available.")
        st.caption(f"Published at {format_timestamp(published_at)}")
        return

    drafts = _get_reviewer_drafts()
    local_draft = drafts.get(ticket_id, {})

    initial_decision = str(local_draft.get("decision") or response.get("decision") or DECISIONS[0])
    if initial_decision not in DECISIONS:
        initial_decision = DECISIONS[0]
    initial_reply = str(local_draft.get("draft_reply") or response.get("draft_reply") or "")

    with st.form(f"reviewer_assessment_form_{ticket_id}"):
        selected_decision = st.selectbox(
            "Decision",
            options=DECISIONS,
            index=DECISIONS.index(initial_decision),
            format_func=format_label,
        )
        reply_input = st.text_area(
            "Reply Message",
            value=initial_reply,
            height=160,
            placeholder="Write the reply to send to the customer...",
        )
        col_draft, col_publish = st.columns(2)
        with col_draft:
            save_draft_clicked = st.form_submit_button(
                "Save as Draft",
                width="stretch",
            )
        with col_publish:
            publish_clicked = st.form_submit_button(
                "Publish Reply",
                type="primary",
                width="stretch",
            )

    if save_draft_clicked:
        drafts[ticket_id] = {
            "decision": selected_decision,
            "draft_reply": reply_input,
        }
        st.toast(f"Draft saved locally for {ticket_id}.", icon=":material/save:")
        return

    if publish_clicked:
        cleaned_reply = reply_input.strip()
        if not cleaned_reply:
            st.warning("Reply message cannot be empty before publishing.")
            return

        save_res = reviewer_save_draft(
            access_token=access_token,
            ticket_id=ticket_id,
            decision=selected_decision,
            draft_reply=cleaned_reply,
        )
        record_correlation_id(save_res)
        if not save_res.get("ok"):
            render_api_error(save_res, "Failed to save ticket decision and reply")
            return

        publish_res = reviewer_publish_reply(
            access_token=access_token,
            ticket_id=ticket_id,
        )
        record_correlation_id(publish_res)
        if not publish_res.get("ok"):
            render_api_error(publish_res, "Failed to publish reply")
            return

        drafts.pop(ticket_id, None)
        st.toast(f"Reply published for {ticket_id}.", icon=":material/check_circle:")
        st.rerun(scope="fragment")


@st.fragment
def render_reviewer_tickets_view() -> None:
    access_token = current_access_token()
    render_header_title("My Assigned Tickets")

    all_tickets_res = reviewer_list_tickets(
        access_token=access_token,
        assignment="mine",
    )
    record_correlation_id(all_tickets_res)
    if not all_tickets_res.get("ok"):
        render_api_error(all_tickets_res, "Failed to load assigned tickets")
        return

    all_tickets = all_tickets_res.get("data", [])
    if not isinstance(all_tickets, list):
        all_tickets = []

    kpis = _compute_kpis(all_tickets)
    k1, k2, k3 = st.columns(3)
    k1.metric("Assigned Total", kpis["total"])
    k2.metric("Pending", kpis["pending"])
    k3.metric("Published", kpis["published"])

    st.divider()

    filter_col, refresh_col = st.columns([4, 1], vertical_alignment="bottom")
    with filter_col:
        status_options = ["all"] + REVIEWER_STATUSES
        selected_status = st.selectbox(
            "Status",
            options=status_options,
            format_func=format_label,
            key="reviewer_status_filter",
        )
    with refresh_col:
        if st.button(
            "Refresh",
            icon=":material/refresh:",
            width="stretch",
            key="reviewer_refresh_tickets",
        ):
            st.rerun(scope="fragment")

    filter_status: str | None = None
    if selected_status != "all":
        filter_status = selected_status

    filtered_tickets: list[dict[str, Any]] = []
    for ticket in all_tickets:
        if filter_status and str(ticket.get("status", "")) != filter_status:
            continue
        filtered_tickets.append(ticket)

    if not filtered_tickets:
        st.info("No assigned tickets match the current filter.")
        return

    drafts = _get_reviewer_drafts()
    rows: list[dict[str, Any]] = []
    ticket_ids: list[str] = []
    for ticket in filtered_tickets:
        tid = str(ticket.get("id", ""))
        if not tid:
            continue
        ticket_ids.append(tid)
        decision_val = "Pending"
        if ticket.get("decision"):
            decision_val = format_label(ticket.get("decision"))
        published_val = "No"
        if ticket.get("reply_published_at"):
            published_val = "Yes"
        elif tid in drafts:
            published_val = "Draft"
        rows.append(
            {
                "Ticket ID": tid,
                "Status": format_label(ticket.get("status")),
                "Order ID": str(ticket.get("order_id") or "—"),
                "Decision": decision_val,
                "Published": published_val,
                "Updated At": format_timestamp(ticket.get("updated_at")),
            }
        )

    selection = st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="reviewer_tickets_table",
    )

    selected_rows = selection.selection.rows
    if not selected_rows:
        st.caption("Click a ticket row above to inspect and review it.")
        return

    chosen_id = ticket_ids[selected_rows[0]]
    st.session_state["selected_reviewer_ticket_id"] = chosen_id

    st.divider()
    _render_ticket_detail(access_token, chosen_id)
