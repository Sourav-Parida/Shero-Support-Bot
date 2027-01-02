from typing import Any, Literal

import streamlit as st

from shero_frontend.auth_session import current_access_token

from shero_frontend.api_client import (
    check_health,
    delete_conversation,
    list_conversations,
    logout_user,
)
from shero_frontend.config import ROLE_LABELS


def _render_conversation_list_styles() -> None:
    st.html(
        """
        <style>
        [class*="st-key-conv_row_"] {
            border-radius: 0.5rem;
            padding: 0 0.625rem;
            margin: 0 -0.625rem 0.25rem -0.625rem;
            transition: background-color 0.15s ease;
        }
        [class*="st-key-conv_row_"]:hover {
            background-color: rgba(255, 255, 255, 0.06);
        }
        [class*="st-key-conv_row_active_"] {
            background-color: rgba(255, 255, 255, 0.08);
        }
        [class*="st-key-open_conv_"] button,
        [class*="st-key-open_conv_"] button:hover,
        [class*="st-key-open_conv_"] button:focus,
        [class*="st-key-open_conv_"] button:active {
            background: transparent;
            border: none;
            color: inherit;
            justify-content: flex-start;
            text-align: left;
            padding-left: 0;
            overflow: hidden;
        }
        [class*="st-key-open_conv_"] button > div {
            justify-content: flex-start;
            text-align: left;
            min-width: 0;
            max-width: 100%;
            overflow: hidden;
        }
        [class*="st-key-open_conv_"] button p {
            overflow: hidden;
            text-overflow: ellipsis;
            white-space: nowrap;
            font-size: 0.95rem;
        }
        [class*="st-key-del_conv_"] {
            opacity: 0;
            transition: opacity 0.15s ease;
        }
        [class*="st-key-conv_row_"]:hover [class*="st-key-del_conv_"],
        [class*="st-key-conv_row_"]:focus-within [class*="st-key-del_conv_"] {
            opacity: 1;
        }
        [class*="st-key-del_conv_"] button,
        [class*="st-key-del_conv_"] button:hover,
        [class*="st-key-del_conv_"] button:focus,
        [class*="st-key-del_conv_"] button:active {
            background: transparent;
            border: none;
            color: inherit;
        }
        </style>
        """
    )


def _nav_button_type(active_view: str, target_view: str) -> Literal["primary", "secondary"]:
    if active_view == target_view:
        return "primary"
    return "secondary"


def _select_conversation(conversation_id: str) -> None:
    st.session_state["active_conversation_id"] = conversation_id
    st.session_state["active_view"] = "chat"


def _open_new_chat() -> None:
    st.session_state["active_conversation_id"] = ""
    st.session_state["active_view"] = "chat"


def _set_active_view(view: str) -> None:
    st.session_state["active_view"] = view


def _delete_conversation_action(conversation_id: str, access_token: str) -> None:
    active_conversation_id = str(st.session_state.get("active_conversation_id", ""))
    delete_conversation(access_token=access_token, conversation_id=conversation_id)
    if conversation_id == active_conversation_id:
        st.session_state["active_conversation_id"] = ""
        st.session_state["active_view"] = "chat"


@st.fragment(run_every="10s")
def render_health_status() -> None:
    health = check_health()
    if health.get("ok") and health.get("status") == "ok":
        st.success("Server: Online")
    elif health.get("ok"):
        st.warning(f"Server: {health.get('status', 'degraded')}")
    else:
        st.error("Server: Offline")


def _clear_auth_session() -> None:
    st.session_state.pop("_previous_access_token", None)
    st.session_state.pop("pending_chat_job", None)
    st.session_state["portal"] = ""
    st.session_state["access_token"] = ""
    st.session_state["refresh_token"] = ""
    st.session_state["user"] = {}
    st.session_state["active_view"] = "login"
    st.session_state["active_conversation_id"] = ""
    st.session_state["selected_ticket_id"] = ""
    st.session_state["selected_reviewer_ticket_id"] = ""
    st.session_state["reviewer_drafts"] = {}


@st.fragment
def render_conversations_list() -> None:
    access_token = current_access_token()
    active_view = str(st.session_state.get("active_view", "chat"))
    active_conversation_id = str(st.session_state.get("active_conversation_id", ""))
    if not access_token:
        return

    response = list_conversations(access_token=access_token)
    with st.container(gap=None):
        if not response.get("ok"):
            st.caption("Unable to load conversations.")
            return

        raw_items = response.get("data", [])
        if not isinstance(raw_items, list) or not raw_items:
            st.caption("No saved conversations yet.")
            return

        _render_conversation_list_styles()
        st.html(
            '<div style="font-size: 0.85rem; font-weight: 600; color: rgba(250, 250, 250, 0.55); '
            'padding: 0.5rem 0 0.3rem 0;">Recents</div>'
        )
        for item in raw_items:
            conversation: dict[str, Any] = item
            conv_id = str(conversation.get("id", ""))
            title = str(conversation.get("title") or "New conversation")
            if not conv_id:
                continue
            is_active = conv_id == active_conversation_id and active_view == "chat"
            row_key = f"conv_row_{conv_id}"
            if is_active:
                row_key = f"conv_row_active_{conv_id}"

            with st.container(key=row_key):
                col_open, col_del = st.columns([5, 1], vertical_alignment="center")
                if col_open.button(
                    title,
                    key=f"open_conv_{conv_id}",
                    width="stretch",
                    type="tertiary",
                ):
                    _select_conversation(conv_id)
                    st.rerun()
                if col_del.button(
                    "",
                    icon=":material/close:",
                    key=f"del_conv_{conv_id}",
                    width="stretch",
                    type="tertiary",
                ):
                    _delete_conversation_action(conv_id, access_token)
                    st.rerun()


@st.fragment
def render_customer_nav() -> None:
    active_view = str(st.session_state.get("active_view", "chat"))
    col_chat, col_tickets = st.columns(2)
    with col_chat:
        if st.button(
            "Chat",
            icon=":material/chat:",
            width="stretch",
            type=_nav_button_type(active_view, "chat"),
            key="nav_customer_chat",
        ):
            _open_new_chat()
            st.rerun()
    with col_tickets:
        if st.button(
            "Tickets",
            icon=":material/confirmation_number:",
            width="stretch",
            type=_nav_button_type(active_view, "tickets"),
            key="nav_customer_tickets",
        ):
            _set_active_view("tickets")
            st.rerun()

    render_conversations_list()


@st.fragment
def render_admin_nav() -> None:
    active_view = str(st.session_state.get("active_view", "admin_tickets"))
    if st.button(
        "Tickets",
        icon=":material/confirmation_number:",
        width="stretch",
        type=_nav_button_type(active_view, "admin_tickets"),
        key="nav_admin_tickets",
    ):
        _set_active_view("admin_tickets")
        st.rerun()
    if st.button(
        "Reviewers",
        icon=":material/group:",
        width="stretch",
        type=_nav_button_type(active_view, "admin_workload"),
        key="nav_admin_workload",
    ):
        _set_active_view("admin_workload")
        st.rerun()
    if st.button(
        "Re-ingestion",
        icon=":material/sync:",
        width="stretch",
        type=_nav_button_type(active_view, "admin_reingest"),
        key="nav_admin_reingest",
    ):
        _set_active_view("admin_reingest")
        st.rerun()
    if st.button(
        "Evaluation",
        icon=":material/analytics:",
        width="stretch",
        type=_nav_button_type(active_view, "admin_eval"),
        key="nav_admin_eval",
    ):
        _set_active_view("admin_eval")
        st.rerun()


@st.fragment
def render_reviewer_nav() -> None:
    active_view = str(st.session_state.get("active_view", "reviewer_tickets"))
    if st.button(
        "My Tickets",
        icon=":material/assignment_ind:",
        width="stretch",
        type=_nav_button_type(active_view, "reviewer_tickets"),
        key="nav_reviewer_tickets",
    ):
        _set_active_view("reviewer_tickets")
        st.rerun()


@st.fragment
def render_user_footer() -> None:
    user = st.session_state.get("user", {})
    portal = str(st.session_state.get("portal", "customer"))
    display_name = str(user.get("user_name", "User"))
    role_key = str(user.get("role", portal))
    role_label = ROLE_LABELS.get(role_key, role_key.capitalize())

    st.html('<hr style="border: none; border-top: 1px solid rgba(128, 128, 128, 0.25); margin: 0.35rem 0;" />')
    st.caption(f"Signed in as **{display_name}** ({role_label})")
    if st.button("Logout", icon=":material/logout:", width="stretch", key="sidebar_logout"):
        token = current_access_token()
        if token:
            logout_user(access_token=token, portal=portal)
        st.session_state["_pending_clear_cookie"] = True
        _clear_auth_session()
        st.rerun()


def render_sidebar() -> None:
    portal = str(st.session_state.get("portal", "customer"))
    with st.sidebar:
        st.html(
            """
            <style>
            section[data-testid="stSidebar"][data-collapsed="false"] {
                min-width: 312px;
            }
            [data-testid="stSidebarHeader"] {
                display: flex;
                align-items: center;
                justify-content: space-between;
            }
            [data-testid="stSidebarHeader"]::before {
                content: "Shero Support Bot";
                font-size: 1.45rem;
                font-weight: 700;
                color: var(--text-color, inherit);
                white-space: nowrap;
            }
            [data-testid="stSidebarContent"] {
                display: flex;
                flex-direction: column;
                height: 100vh;
            }
            [data-testid="stSidebarUserContent"] {
                flex: 1 1 auto;
                display: flex;
                flex-direction: column;
                padding-bottom: 1rem;
            }
            [data-testid="stSidebarUserContent"] > div,
            [data-testid="stSidebarUserContent"] > div > [data-testid="stVerticalBlock"] {
                flex: 1 1 auto;
                display: flex;
                flex-direction: column;
            }
            [data-testid="stLayoutWrapper"]:has(> .st-key-sidebar_footer) {
                margin-top: auto;
            }
            </style>
            """
        )
        if portal == "customer":
            render_customer_nav()
        elif portal == "admin":
            render_admin_nav()
        elif portal == "reviewer":
            render_reviewer_nav()
        with st.container(key="sidebar_footer"):
            render_user_footer()
            render_health_status()
