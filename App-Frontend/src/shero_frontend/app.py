import streamlit as st

from shero_frontend.auth_session import current_access_token

from shero_frontend.api_client import get_current_user, refresh_access_token
from shero_frontend.auth_cookie import (
    clear_refresh_cookie,
    load_refresh_cookie,
    save_refresh_cookie,
)
from shero_frontend.components.sidebar import render_sidebar
from shero_frontend.config import PORTAL_LABELS
from shero_frontend.views.admin_eval_view import render_admin_eval_view
from shero_frontend.views.admin_reingest_view import render_admin_reingest_view
from shero_frontend.views.admin_tickets_view import render_admin_tickets_view
from shero_frontend.views.admin_workload_view import render_admin_workload_view
from shero_frontend.views.chat_view import render_chat_view
from shero_frontend.views.login_view import render_login_view
from shero_frontend.views.reviewer_tickets_view import render_reviewer_tickets_view
from shero_frontend.views.tickets_view import render_tickets_view


def _init_session_state() -> None:
    defaults: dict[str, object] = {
        "portal": "",
        "access_token": "",
        "refresh_token": "",
        "user": {},
        "active_view": "chat",
        "active_conversation_id": "",
        "selected_ticket_id": "",
        "selected_admin_ticket_id": "",
        "selected_reviewer_ticket_id": "",
        "reviewer_drafts": {},
        "last_correlation_id": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


@st.fragment
def _render_dashboard_placeholder(portal: str) -> None:
    user = st.session_state.get("user", {})
    display_name = str(user.get("user_name", "User"))
    label = PORTAL_LABELS.get(portal, "Customer")
    st.title(f"{label} Dashboard")
    st.success(f"Welcome, {display_name}. You are signed in to the {label} portal.")
    st.info(f"The {label.lower()} dashboard content will be connected here next.")


def _restore_session_from_cookie(expected_portal: str) -> bool:
    saved = load_refresh_cookie()
    if saved is None or saved.get("portal") != expected_portal:
        return False

    refresh_res = refresh_access_token(
        refresh_token=saved["refresh_token"],
        portal=expected_portal,
    )
    if not refresh_res.get("ok"):
        if refresh_res.get("status_code") == 401:
            clear_refresh_cookie()
            st.session_state["_session_sign_in_error"] = "Invalid or expired credentials. Please sign in again."
        return False

    access_token = str(refresh_res.get("access_token", ""))
    new_refresh = str(refresh_res.get("refresh_token", ""))
    if not access_token or not new_refresh:
        clear_refresh_cookie()
        return False

    if expected_portal == "admin":
        user_data: dict[str, object] = {"user_name": "admin", "role": "admin"}
    else:
        user_res = get_current_user(access_token=access_token, portal=expected_portal)
        if not user_res.get("ok"):
            clear_refresh_cookie()
            return False
        user_data = user_res

    st.session_state["portal"] = expected_portal
    st.session_state.pop("_previous_access_token", None)
    st.session_state["access_token"] = access_token
    st.session_state["refresh_token"] = new_refresh
    st.session_state["user"] = user_data
    default_view = expected_portal
    if expected_portal == "customer":
        default_view = "chat"
    elif expected_portal == "admin":
        default_view = "admin_tickets"
    elif expected_portal == "reviewer":
        default_view = "reviewer_tickets"
    st.session_state["active_view"] = default_view
    save_refresh_cookie(refresh_token=new_refresh, portal=expected_portal)
    return True


def _flush_pending_cookie() -> bool:
    if st.session_state.pop("_pending_clear_cookie", False):
        clear_refresh_cookie()
        return True
    pending = st.session_state.pop("_pending_refresh_cookie", None)
    if pending is None:
        return False
    refresh_token, portal = pending
    save_refresh_cookie(refresh_token=refresh_token, portal=portal)
    return False


def _render_portal_page(portal: str) -> None:
    _init_session_state()
    cleared_cookie = _flush_pending_cookie()
    access_token = str(st.session_state.get("access_token", ""))
    active_portal = str(st.session_state.get("portal", ""))
    if (not access_token or active_portal != portal) and (
        cleared_cookie or not _restore_session_from_cookie(expected_portal=portal)
    ):
        if message := st.session_state.pop("_session_sign_in_error", None):
            st.error(message)
        render_login_view(portal=portal)
        return
    current_access_token()
    render_sidebar()
    if portal == "customer":
        active_view = str(st.session_state.get("active_view", "chat"))
        if active_view == "tickets":
            render_tickets_view()
        else:
            render_chat_view()
        return
    if portal == "admin":
        active_view = str(st.session_state.get("active_view", "admin_tickets"))
        if active_view == "admin_workload":
            render_admin_workload_view()
        elif active_view == "admin_reingest":
            render_admin_reingest_view()
        elif active_view == "admin_eval":
            render_admin_eval_view()
        else:
            render_admin_tickets_view()
        return
    if portal == "reviewer":
        render_reviewer_tickets_view()
        return
    _render_dashboard_placeholder(portal=portal)


def customer_page() -> None:
    _render_portal_page("customer")


def admin_page() -> None:
    _render_portal_page("admin")


def reviewer_page() -> None:
    _render_portal_page("reviewer")


def main() -> None:
    st.set_page_config(page_title="Shero Support Bot", layout="wide")
    _init_session_state()

    pages = [
        st.Page(customer_page, title="Customer", url_path="customer", default=True),
        st.Page(admin_page, title="Admin", url_path="admin"),
        st.Page(reviewer_page, title="Reviewer", url_path="reviewer"),
    ]
    current_page = st.navigation(pages, position="hidden")
    current_page.run()


if __name__ == "__main__":
    main()
