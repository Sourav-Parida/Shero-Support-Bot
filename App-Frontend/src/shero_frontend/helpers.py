from datetime import datetime, timezone
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from typing import Any, Literal

import streamlit as st

BadgeColor = Literal["red", "orange", "yellow", "blue", "green", "violet", "gray", "grey", "primary"]


def format_label(value: Any) -> str:
    text = str(value or "").strip()
    if not text:
        return "Unknown"
    return text.replace("_", " ").capitalize()


def _short_tz_abbr(dt: datetime) -> str:
    tz_name = dt.tzname() or "UTC"
    if len(tz_name) <= 5 and " " not in tz_name:
        return tz_name
    abbr = ""
    for word in tz_name.split():
        if word:
            abbr += word[0].upper()
    return abbr or tz_name


def _get_browser_timezone():
    try:
        tz_str = getattr(st.context, "timezone", None)
    except Exception:
        tz_str = None
    if tz_str:
        try:
            return ZoneInfo(tz_str)
        except (ZoneInfoNotFoundError, NameError):
            # Timezone data loading can fail on Windows. Keep displaying timestamps in UTC.
            return timezone.utc
    return None


def _get_date_format() -> str:
    try:
        locale = str(getattr(st.context, "locale", "") or "").lower()
    except Exception:
        locale = ""
    if locale.startswith("en-us"):
        return "%H:%M %m-%d-%Y"
    return "%H:%M %d-%m-%Y"


def format_timestamp(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return "Unknown"
    normalized = raw
    if normalized.endswith("Z"):
        normalized = normalized[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(normalized)
    except ValueError:
        return raw
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    browser_tz = _get_browser_timezone()
    if browser_tz is not None:
        local_dt = parsed.astimezone(browser_tz)
    else:
        local_dt = parsed.astimezone()
    fmt = _get_date_format()
    return f"{local_dt.strftime(fmt)} {_short_tz_abbr(local_dt)}"


def status_badge_style(status: str) -> tuple[BadgeColor, str]:
    normalized = status.strip().lower()
    if normalized in ("approve", "approved", "open", "completed", "resolved"):
        return ("green", ":material/check_circle:")
    if normalized in (
        "under_review",
        "needs_review",
        "manual_review",
        "pending",
        "pending_customer",
        "pending_action",
    ):
        return ("orange", ":material/schedule:")
    if normalized in ("deny", "denied", "reject", "rejected", "cancelled"):
        return ("red", ":material/cancel:")
    if normalized in ("queued", "assigned", "reassigned"):
        return ("blue", ":material/assignment_ind:")
    return ("blue", ":material/info:")


def record_correlation_id(payload: dict[str, Any]) -> None:
    corr_id = payload.get("correlation_id")
    if corr_id:
        st.session_state["last_correlation_id"] = str(corr_id)


def render_api_error(response: dict[str, Any], default_message: str = "Request failed") -> None:
    error_code = str(response.get("error_code", "ERROR"))
    message = str(response.get("message", default_message))
    st.html(
        """
        <style>
        [data-testid="stToast"] {
            background-color: rgba(255, 75, 75, 0.2);
            border: 1px solid rgba(255, 108, 108, 0.35);
            color: #ff6c6c;
        }
        </style>
        """
    )
    st.toast(f"{error_code}: {message}", icon=":material/error:")


def render_header_title(title: str, truncate: bool = True) -> None:
    css_title = title.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ").replace("\r", " ")
    overflow_css = ""
    if truncate:
        overflow_css = """
            overflow: hidden;
            text-overflow: ellipsis;
            min-width: 0;
        """
    st.html(
        f"""
        <style>
        header[data-testid="stHeader"] [data-testid="stToolbar"] > div {{
            display: flex;
            align-items: center;
            gap: 1rem;
            width: 100%;
        }}

        header[data-testid="stHeader"] [data-testid="stToolbar"] > div > :first-child {{
            order: 0;
            flex: 0 0 auto;
        }}

        header[data-testid="stHeader"] [data-testid="stToolbar"] > div::before {{
            content: "{css_title}";
            order: 1;
            flex: 1 1 auto;
            font-size: 1.45rem;
            font-weight: 700;
            color: var(--text-color, inherit);
            white-space: nowrap;
            {overflow_css}
        }}

        header[data-testid="stHeader"] [data-testid="stToolbar"] > div > :last-child {{
            order: 2;
            flex: 0 0 auto;
        }}
        </style>
        """
    )
