import streamlit as st

from shero_frontend.api_client import get_current_user, login_user
from shero_frontend.config import PORTAL_LABELS
from shero_frontend.helpers import record_correlation_id, render_api_error


def _save_auth_session(
    portal: str,
    access_token: str,
    refresh_token: str,
    user: dict[str, object],
) -> None:
    st.session_state.pop("_previous_access_token", None)
    st.session_state["portal"] = portal
    st.session_state["access_token"] = access_token
    st.session_state["refresh_token"] = refresh_token
    st.session_state["user"] = user
    default_view = portal
    if portal == "customer":
        default_view = "chat"
    elif portal == "admin":
        default_view = "admin_tickets"
    elif portal == "reviewer":
        default_view = "reviewer_tickets"
    st.session_state["active_view"] = default_view


@st.fragment
def _render_login_form(portal: str) -> None:
    with st.form(f"login_form_{portal}", clear_on_submit=False):
        user_name = st.text_input("Username", placeholder="Enter your username")
        password = st.text_input("Password", type="password", placeholder="Enter your password")
        submitted = st.form_submit_button("Sign in", type="primary", width="stretch")

    if not submitted:
        return

    cleaned_username = user_name.strip()
    if not cleaned_username:
        st.error("Please enter your username.")
        return
    if not password:
        st.error("Please enter your password.")
        return

    with st.spinner("Signing in..."):
        login_res = login_user(
            user_name=cleaned_username,
            password=password,
            portal=portal,
        )

    record_correlation_id(login_res)
    if not login_res.get("ok"):
        render_api_error(login_res, default_message="Invalid username or password")
        st.error(str(login_res.get("message", "Invalid username or password")))
        return

    access_token = str(login_res.get("access_token", ""))
    refresh_token = str(login_res.get("refresh_token", ""))
    if not access_token or not refresh_token:
        st.error("Sign-in response did not include both tokens.")
        return

    if portal == "admin":
        user_data: dict[str, object] = {"user_name": cleaned_username, "role": "admin"}
    else:
        user_res = get_current_user(access_token=access_token, portal=portal)
        record_correlation_id(user_res)
        if not user_res.get("ok"):
            render_api_error(user_res, default_message="Could not load your account profile")
            st.error(str(user_res.get("message", "Could not load your account profile")))
            return
        user_data = user_res

    _save_auth_session(
        portal=portal,
        access_token=access_token,
        refresh_token=refresh_token,
        user=user_data,
    )
    st.session_state["_pending_refresh_cookie"] = (refresh_token, portal)
    st.rerun()


def render_login_view(portal: str = "customer") -> None:
    label = PORTAL_LABELS.get(portal, "Customer")
    st.html(
        """
        <style>
        [data-testid="InputInstructions"] {
            display: none;
        }
        </style>
        """
    )
    _left_col, center_col, _right_col = st.columns([1, 1.4, 1])
    with center_col:
        st.title("Shero Support Bot")
        st.caption(f"Sign in to the **{label}** dashboard to continue.")
        _render_login_form(portal=portal)
