import json
import threading
from typing import Any
from urllib.parse import quote

import httpx

from shero_frontend.config import API_BASE_URL

_DEFAULT_HTTPX_CLIENT = httpx.Client
_CLIENT_LOCK = threading.Lock()
_SHARED_CLIENTS: dict[tuple[str, float], httpx.Client] = {}

_LOGIN_PATHS = {
    "customer": "/auth/login",
    "reviewer": "/auth/reviewer/login",
    "admin": "/admin/login",
}
_REFRESH_PATHS = {
    "customer": "/auth/refresh",
    "reviewer": "/auth/reviewer/refresh",
    "admin": "/admin/refresh",
}
_LOGOUT_PATHS = {
    "customer": "/auth/logout",
    "reviewer": "/auth/reviewer/logout",
    "admin": "/admin/logout",
}
_ME_PATHS = {
    "customer": "/auth/me",
    "reviewer": "/auth/reviewer/me",
}


def _get_client(base_url: str, timeout: float) -> httpx.Client:
    if httpx.Client is not _DEFAULT_HTTPX_CLIENT:
        return httpx.Client(base_url=base_url, timeout=timeout)
    cache_key = (base_url, timeout)
    with _CLIENT_LOCK:
        client = _SHARED_CLIENTS.get(cache_key)
        if client is None or client.is_closed:
            client = httpx.Client(base_url=base_url, timeout=timeout)
            _SHARED_CLIENTS[cache_key] = client
        return client


def _build_bearer_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


def _parse_response(response: httpx.Response) -> dict[str, Any]:
    correlation_id = response.headers.get("X-Correlation-Id", "")
    try:
        data = response.json()
    except ValueError:
        data = {"message": response.text}

    if response.status_code >= 400:
        error_code = str(data.get("error_code", f"HTTP_{response.status_code}"))
        message = str(data.get("message", data.get("detail", "Request failed")))
        return {
            "ok": False,
            "status_code": response.status_code,
            "error_code": error_code,
            "message": message,
            "correlation_id": correlation_id,
        }

    if isinstance(data, dict):
        result: dict[str, Any] = dict(data)
        result["ok"] = True
        result["correlation_id"] = correlation_id
        return result

    return {"ok": True, "data": data, "correlation_id": correlation_id}


def _request(
    method: str,
    path: str,
    base_url: str,
    timeout: float,
    headers: dict[str, str] | None = None,
    json_payload: dict[str, Any] | None = None,
    content: bytes | str | None = None,
    params: dict[str, str] | None = None,
    connection_error_message: str | None = None,
) -> dict[str, Any]:
    try:
        client = _get_client(base_url, timeout)
        options = {"json": json_payload, "content": content, "params": params}
        response = client.request(method, path, headers=headers, **options)
        authorization = (headers or {}).get("Authorization", "")
        if response.status_code == 401 and authorization.startswith("Bearer "):
            from shero_frontend.auth_session import refresh_after_unauthorized

            token = refresh_after_unauthorized(authorization.removeprefix("Bearer "))
            if token:
                response = client.request(method, path, headers={**headers, **_build_bearer_headers(token)}, **options)
            if response.status_code == 401:
                return {**_parse_response(response), "message": "The session could not authorize this request."}
        return _parse_response(response)
    except httpx.HTTPError as exc:
        message = str(exc)
        if connection_error_message is not None:
            message = f"{connection_error_message}: {type(exc).__name__}"
        return {"ok": False, "error_code": "CONNECTION_ERROR", "message": message}


def check_health(base_url: str = API_BASE_URL, timeout: float = 5.0) -> dict[str, Any]:
    return _request(
        "GET",
        "/health",
        base_url=base_url,
        timeout=timeout,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def register_user(
    user_name: str,
    user_email: str,
    password: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    return _request(
        "POST",
        "/auth/register",
        base_url=base_url,
        timeout=timeout,
        json_payload={
            "user_name": user_name.strip(),
            "user_email": user_email.strip(),
            "password": password,
        },
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def login_user(
    user_name: str,
    password: str,
    portal: str = "customer",
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    path = _LOGIN_PATHS.get(portal, "/auth/login")
    return _request(
        "POST",
        path,
        base_url=base_url,
        timeout=timeout,
        json_payload={
            "user_name": user_name.strip(),
            "password": password,
        },
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def refresh_access_token(
    refresh_token: str,
    portal: str = "customer",
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    path = _REFRESH_PATHS.get(portal, "/auth/refresh")
    return _request(
        "POST",
        path,
        base_url=base_url,
        timeout=timeout,
        json_payload={"refresh_token": refresh_token},
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def logout_user(
    access_token: str,
    portal: str = "customer",
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    path = _LOGOUT_PATHS.get(portal, "/auth/logout")
    return _request(
        "POST",
        path,
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def get_current_user(
    access_token: str,
    portal: str = "customer",
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    path = _ME_PATHS.get(portal, "/auth/me")
    return _request(
        "GET",
        path,
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def list_conversations(
    access_token: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    return _request(
        "GET",
        "/conversations",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def list_customer_orders(
    access_token: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    """Load the signed-in customer's orders for ticket selection."""
    return _request(
        "GET",
        "/orders",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def get_conversation_messages(
    access_token: str,
    conversation_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(conversation_id, safe="")
    return _request(
        "GET",
        f"/conversations/{safe_id}/messages",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def delete_conversation(
    access_token: str,
    conversation_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(conversation_id, safe="")
    return _request(
        "DELETE",
        f"/conversations/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def stream_chat_message(
    access_token: str,
    message: str,
    conversation_id: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 120.0,
    *,
    order_id: str | None = None,
):
    payload: dict[str, Any] = {"message": message, "stream": True}
    if conversation_id:
        payload["conversation_id"] = conversation_id
    if order_id is not None:
        payload["order_id"] = order_id
    try:
        client = _get_client(base_url, timeout)
        with client.stream(
            "POST",
            "/chat",
            headers=_build_bearer_headers(access_token),
            json=payload,
        ) as response:
            correlation_id = response.headers.get("X-Correlation-Id", "")
            if response.status_code >= 400:
                body = response.read().decode("utf-8", errors="replace")
                yield {
                    "event": "failed",
                    "status_code": response.status_code,
                    "error_code": f"HTTP_{response.status_code}",
                    "error": body or "Request failed",
                    "correlation_id": correlation_id,
                }
                return
            for line in response.iter_lines():
                if not line:
                    continue
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict):
                    if correlation_id and "correlation_id" not in event:
                        event["correlation_id"] = correlation_id
                    yield event
    except httpx.HTTPError as exc:
        yield {
            "event": "failed",
            "error_code": "CONNECTION_ERROR",
            "error": f"Cannot reach backend at {base_url}: {type(exc).__name__}",
        }


def send_chat_message(
    access_token: str,
    message: str,
    conversation_id: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 60.0,
) -> dict[str, Any]:
    if conversation_id:
        safe_id = quote(conversation_id, safe="")
        return _request(
            "POST",
            f"/conversations/{safe_id}/messages",
            base_url=base_url,
            timeout=timeout,
            headers=_build_bearer_headers(access_token),
            json_payload={"message": message},
            connection_error_message=f"Cannot reach backend at {base_url}",
        )
    return _request(
        "POST",
        "/chat",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        json_payload={"message": message},
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def create_ticket(
    access_token: str,
    conversation_id: str,
    order_id: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
    *,
    category: str | None = None,
    description: str | None = None,
) -> dict[str, Any]:
    """Create a ticket, including customer-entered fallback details when provided."""
    payload: dict[str, Any] = {"conversation_id": conversation_id}
    if order_id and order_id.strip():
        payload["order_id"] = order_id.strip().upper()
    if category is not None:
        payload["category"] = category
    if description is not None:
        payload["description"] = description.strip()
    return _request(
        "POST",
        "/tickets",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        json_payload=payload,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def list_customer_tickets(
    access_token: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    return _request(
        "GET",
        "/tickets",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def get_customer_ticket(
    access_token: str,
    ticket_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "GET",
        f"/tickets/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_list_reviewers(
    access_token: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    return _request(
        "GET",
        "/admin/reviewers",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_list_tickets(
    access_token: str,
    status: str | None = None,
    reviewer_id: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    params: dict[str, str] = {}
    if status:
        params["status"] = status
    if reviewer_id:
        params["reviewer_id"] = reviewer_id
    return _request(
        "GET",
        "/admin/tickets",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        params=params or None,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_get_ticket(
    access_token: str,
    ticket_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "GET",
        f"/admin/tickets/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_get_conversation_messages(
    access_token: str,
    conversation_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(conversation_id, safe="")
    return _request(
        "GET",
        f"/admin/conversations/{safe_id}/messages",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_assign_ticket(
    access_token: str,
    ticket_id: str,
    reviewer_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "PATCH",
        f"/admin/tickets/{safe_id}/assign",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        json_payload={"reviewer_id": reviewer_id},
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_update_ticket(
    access_token: str,
    ticket_id: str,
    status: str | None = None,
    decision: str | None = None,
    published_reply: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    payload: dict[str, Any] = {}
    if status is not None:
        payload["status"] = status
    if decision is not None:
        payload["decision"] = decision
    if published_reply is not None:
        payload["published_reply"] = published_reply
    return _request(
        "PATCH",
        f"/admin/tickets/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        json_payload=payload,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_get_ticket_audit(
    access_token: str,
    ticket_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "GET",
        f"/admin/tickets/{safe_id}/audit",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_reingest_faq(
    access_token: str,
    base_url: str = API_BASE_URL,
    timeout: float = 120.0,
) -> dict[str, Any]:
    return _request(
        "POST",
        "/admin/faq-index/reingest",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_upload_faq_csv(
    access_token: str,
    csv_content: str,
    base_url: str = API_BASE_URL,
    timeout: float = 120.0,
) -> dict[str, Any]:
    headers = _build_bearer_headers(access_token)
    headers["Content-Type"] = "text/csv; charset=utf-8"
    return _request(
        "POST",
        "/admin/faq-index",
        base_url=base_url,
        timeout=timeout,
        headers=headers,
        content=csv_content.encode("utf-8"),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def reviewer_list_tickets(
    access_token: str,
    status: str | None = None,
    assignment: str = "mine",
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    params: dict[str, str] = {"assignment": assignment}
    if status:
        params["status"] = status
    return _request(
        "GET",
        "/reviewer/tickets",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        params=params,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def reviewer_get_ticket(
    access_token: str,
    ticket_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "GET",
        f"/reviewer/tickets/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def reviewer_save_draft(
    access_token: str,
    ticket_id: str,
    decision: str | None = None,
    draft_reply: str | None = None,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    payload: dict[str, Any] = {}
    if decision is not None:
        payload["decision"] = decision
    if draft_reply is not None:
        payload["draft_reply"] = draft_reply
    return _request(
        "PATCH",
        f"/reviewer/tickets/{safe_id}",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        json_payload=payload,
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def reviewer_publish_reply(
    access_token: str,
    ticket_id: str,
    base_url: str = API_BASE_URL,
    timeout: float = 15.0,
) -> dict[str, Any]:
    safe_id = quote(ticket_id, safe="")
    return _request(
        "POST",
        f"/reviewer/tickets/{safe_id}/publish",
        base_url=base_url,
        timeout=timeout,
        headers=_build_bearer_headers(access_token),
        connection_error_message=f"Cannot reach backend at {base_url}",
    )


def admin_run_evaluation(access_token: str, kind: str, base_url: str = API_BASE_URL, timeout: float = 3605.0) -> dict[str, Any]:
    return _request("POST", "/admin/evaluations/run", base_url=base_url, timeout=timeout,
                    headers=_build_bearer_headers(access_token), json_payload={"kind": kind})


def admin_evaluation_reports(access_token: str, base_url: str = API_BASE_URL, timeout: float = 15.0) -> dict[str, Any]:
    return _request("GET", "/admin/evaluations/reports", base_url=base_url, timeout=timeout,
                    headers=_build_bearer_headers(access_token))


def admin_latest_evaluation_report(access_token: str, base_url: str = API_BASE_URL, timeout: float = 15.0) -> dict[str, Any]:
    return _request("GET", "/admin/evaluations/reports/latest", base_url=base_url, timeout=timeout,
                    headers=_build_bearer_headers(access_token))
