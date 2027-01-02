import json
from typing import Any

import streamlit as st

from shero_frontend.auth_session import current_access_token

from shero_frontend.api_client import (
    admin_assign_ticket,
    admin_get_conversation_messages,
    admin_get_ticket,
    admin_get_ticket_audit,
    admin_list_reviewers,
    admin_list_tickets,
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

ADMIN_STATUSES = [
    "queued",
    "assigned",
    "reassigned",
    "pending_customer",
    "pending_action",
    "resolved",
    "rejected",
]

OPEN_STATUSES = {
    "queued",
    "assigned",
    "reassigned",
    "pending_customer",
    "pending_action",
}


def _reviewer_name_map(reviewers: list[dict[str, Any]]) -> dict[str, str]:
    mapping: dict[str, str] = {}
    for reviewer in reviewers:
        reviewer_id = str(reviewer.get("id", ""))
        reviewer_name = str(reviewer.get("name", reviewer_id))
        if reviewer_id:
            mapping[reviewer_id] = reviewer_name
    return mapping


def _compute_kpis(tickets: list[dict[str, Any]]) -> dict[str, int]:
    counts = {
        "total": len(tickets),
        "queued": 0,
        "open": 0,
        "resolved": 0,
        "rejected": 0,
    }
    for ticket in tickets:
        status = str(ticket.get("status", "")).lower()
        if status == "queued":
            counts["queued"] += 1
        if status in OPEN_STATUSES:
            counts["open"] += 1
        if status == "resolved":
            counts["resolved"] += 1
        if status == "rejected":
            counts["rejected"] += 1
    return counts


def _compute_reviewer_workload(
    reviewers: list[dict[str, Any]],
    tickets: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    open_counts: dict[str, int] = {}
    for reviewer in reviewers:
        reviewer_id = str(reviewer.get("id", ""))
        if reviewer_id:
            open_counts[reviewer_id] = 0

    for ticket in tickets:
        reviewer_id = str(ticket.get("assigned_reviewer_id") or "")
        status = str(ticket.get("status", "")).lower()
        if reviewer_id in open_counts and status in OPEN_STATUSES:
            open_counts[reviewer_id] += 1

    rows: list[dict[str, Any]] = []
    for reviewer in reviewers:
        reviewer_id = str(reviewer.get("id", ""))
        if not reviewer_id:
            continue
        rows.append(
            {
                "Reviewer": str(reviewer.get("name", reviewer_id)),
                "Reviewer ID": reviewer_id,
                "Open Tickets": open_counts.get(reviewer_id, 0),
            }
        )
    return rows


def _render_ticket_audit(access_token: str, ticket_id: str) -> None:
    response = admin_get_ticket_audit(access_token=access_token, ticket_id=ticket_id)
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to load audit trail")
        return

    entries = response.get("data", [])
    if not isinstance(entries, list) or not entries:
        st.caption("No audit events recorded for this ticket.")
        return

    rows: list[dict[str, str]] = []
    for entry in entries:
        changes = entry.get("changes", {})
        changes_text = json.dumps(changes)
        rows.append(
            {
                "Timestamp": format_timestamp(entry.get("created_at")),
                "Action": format_label(entry.get("action")),
                "Actor ID": str(entry.get("actor_id") or "—"),
                "Changes": changes_text,
            }
        )
    st.dataframe(rows, width="stretch", hide_index=True)


def _render_conversation_transcript(access_token: str, conversation_id: str) -> None:
    if not conversation_id:
        st.caption("No conversation linked to this ticket.")
        return

    response = admin_get_conversation_messages(
        access_token=access_token,
        conversation_id=conversation_id,
    )
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to load conversation messages")
        return

    messages = response.get("data", [])
    if not isinstance(messages, list) or not messages:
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


def _render_ticket_detail(
    access_token: str,
    ticket_id: str,
    reviewers: list[dict[str, Any]],
    reviewer_names: dict[str, str],
) -> None:
    response = admin_get_ticket(access_token=access_token, ticket_id=ticket_id)
    record_correlation_id(response)
    if not response.get("ok"):
        render_api_error(response, "Failed to load ticket details")
        return

    status = str(response.get("status", "unknown"))
    color, icon = status_badge_style(status)
    assigned_id = str(response.get("assigned_reviewer_id") or "")
    assigned_label = "Unassigned"
    if assigned_id:
        assigned_label = reviewer_names.get(assigned_id, assigned_id)

    st.subheader(f"Ticket `{ticket_id}`")
    meta1, meta2, meta3, meta4 = st.columns(4)
    with meta1:
        st.markdown(f"**Status:** :{color}[{icon} {format_label(status)}]")
    with meta2:
        st.markdown(f"**Reviewer:** {assigned_label}")
    with meta3:
        order_label = str(response.get("order_id") or "—")
        st.markdown(f"**Order ID:** `{order_label}`")
    with meta4:
        st.markdown(f"**Updated:** {format_timestamp(response.get('updated_at'))}")

    reply_text = str(response.get("public_reply") or response.get("reply") or "").strip()
    published_at = response.get("reply_published_at")
    if reply_text:
        if published_at:
            st.markdown(f"**Published Reply** · {format_timestamp(published_at)}")
            st.success(reply_text)
        else:
            st.markdown("**Reviewer Draft Reply (Unpublished)**")
            st.warning(reply_text)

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

    st.markdown("#### Change Reviewer")
    if not reviewers:
        st.warning("No active reviewers available for assignment.")
    else:
        reviewer_ids: list[str] = []
        for reviewer in reviewers:
            rid = str(reviewer.get("id", ""))
            if rid:
                reviewer_ids.append(rid)

        default_idx = 0
        if assigned_id in reviewer_ids:
            default_idx = reviewer_ids.index(assigned_id)

        def _format_reviewer(rid: str) -> str:
            return reviewer_names.get(rid, rid)

        with st.form(f"assign_ticket_form_{ticket_id}"):
            selected_reviewer = st.selectbox(
                "Assign to Reviewer",
                options=reviewer_ids,
                index=default_idx,
                format_func=_format_reviewer,
            )
            if assigned_id:
                st.caption("Reassigning changes status to reassigned and clears resolved_at.")
            assign_submitted = st.form_submit_button(
                "Save Reviewer Assignment",
                type="primary",
                width="stretch",
            )

        if assign_submitted and selected_reviewer:
            assign_res = admin_assign_ticket(
                access_token=access_token,
                ticket_id=ticket_id,
                reviewer_id=selected_reviewer,
            )
            record_correlation_id(assign_res)
            if not assign_res.get("ok"):
                render_api_error(assign_res, "Failed to assign reviewer")
            else:
                st.toast(f"Ticket {ticket_id} assigned.", icon=":material/check_circle:")
                st.rerun(scope="fragment")

    conversation_id = str(response.get("conversation_id") or "")
    with st.expander("Conversation Transcript"):
        _render_conversation_transcript(access_token, conversation_id)

    with st.expander("Audit Trail"):
        _render_ticket_audit(access_token, ticket_id)


@st.fragment
def render_admin_tickets_view() -> None:
    access_token = current_access_token()
    render_header_title("Ticket Overview")

    reviewers_res = admin_list_reviewers(access_token=access_token)
    record_correlation_id(reviewers_res)
    reviewers: list[dict[str, Any]] = []
    if reviewers_res.get("ok") and isinstance(reviewers_res.get("data"), list):
        reviewers = reviewers_res["data"]
    reviewer_names = _reviewer_name_map(reviewers)

    all_tickets_res = admin_list_tickets(access_token=access_token)
    record_correlation_id(all_tickets_res)
    if not all_tickets_res.get("ok"):
        render_api_error(all_tickets_res, "Failed to load admin tickets")
        return

    all_tickets = all_tickets_res.get("data", [])
    if not isinstance(all_tickets, list):
        all_tickets = []

    kpis = _compute_kpis(all_tickets)
    k1, k2, k3, k4, k5 = st.columns(5)
    k1.metric("Total Tickets", kpis["total"])
    k2.metric("Queued", kpis["queued"])
    k3.metric("Open", kpis["open"])
    k4.metric("Resolved", kpis["resolved"])
    k5.metric("Rejected", kpis["rejected"])

    st.divider()

    filter_col1, filter_col2, filter_col3 = st.columns(
        [2, 2, 1],
        vertical_alignment="bottom",
    )
    with filter_col1:
        status_options = ["all"] + ADMIN_STATUSES
        selected_status = st.selectbox(
            "Status",
            options=status_options,
            format_func=format_label,
            key="admin_status_filter",
        )
    with filter_col2:
        reviewer_filter_options = ["all"] + list(reviewer_names.keys())

        def _format_reviewer_filter(value: str) -> str:
            if value == "all":
                return "All reviewers"
            return reviewer_names.get(value, value)

        selected_reviewer_filter = st.selectbox(
            "Reviewer",
            options=reviewer_filter_options,
            format_func=_format_reviewer_filter,
            key="admin_reviewer_filter",
        )
    with filter_col3:
        if st.button("Refresh", icon=":material/refresh:", width="stretch", key="admin_refresh_tickets"):
            st.rerun(scope="fragment")

    filter_status: str | None = None
    if selected_status != "all":
        filter_status = selected_status

    filter_reviewer: str | None = None
    if selected_reviewer_filter != "all":
        filter_reviewer = selected_reviewer_filter

    filtered_tickets: list[dict[str, Any]] = []
    for ticket in all_tickets:
        if filter_status and str(ticket.get("status", "")) != filter_status:
            continue
        if filter_reviewer and str(ticket.get("assigned_reviewer_id") or "") != filter_reviewer:
            continue
        filtered_tickets.append(ticket)

    if not filtered_tickets:
        st.info("No tickets match the current filters.")
        return

    rows: list[dict[str, Any]] = []
    ticket_ids: list[str] = []
    for ticket in filtered_tickets:
        tid = str(ticket.get("id", ""))
        if not tid:
            continue
        ticket_ids.append(tid)
        reviewer_id = str(ticket.get("assigned_reviewer_id") or "")
        reviewer_label = "Unassigned"
        if reviewer_id:
            reviewer_label = reviewer_names.get(reviewer_id, reviewer_id)
        decision_val = "Pending"
        if ticket.get("decision"):
            decision_val = format_label(ticket.get("decision"))
        rows.append(
            {
                "Ticket ID": tid,
                "Status": format_label(ticket.get("status")),
                "Reviewer": reviewer_label,
                "Order ID": str(ticket.get("order_id") or "—"),
                "Decision": decision_val,
                "Updated At": format_timestamp(ticket.get("updated_at")),
            }
        )

    selection = st.dataframe(
        rows,
        width="stretch",
        hide_index=True,
        on_select="rerun",
        selection_mode="single-row",
        key="admin_tickets_table",
    )

    selected_rows = selection.selection.rows
    if not selected_rows:
        st.caption("Click a ticket row above to inspect its details.")
        return

    chosen_id = ticket_ids[selected_rows[0]]
    st.session_state["selected_admin_ticket_id"] = chosen_id

    st.divider()
    _render_ticket_detail(access_token, chosen_id, reviewers, reviewer_names)
