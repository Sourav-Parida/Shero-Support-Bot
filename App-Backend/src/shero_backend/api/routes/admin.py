"""Admin login and protected placeholder monitor."""

import os
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy.orm import Session

from shero_backend.api.routes.auth import (
    AuthContext, LoginRequest, RefreshRequest, _current_account,
    _logout, _refresh, bearer, get_db, unauthorized,
)
from shero_backend.auth import admin_service
from shero_backend.analytics.monitor_service import report as monitor_report

router = APIRouter(prefix="/admin", tags=["admin"])
ADMIN_EMAIL = admin_service.ADMIN_EMAIL


def admin_credentials() -> tuple[str, str]:
    """Read the administrator name and password from the loaded .env file."""
    name = os.getenv("ADMIN_USERNAME", "").strip()
    password = os.getenv("ADMIN_PASSWORD", "")
    if not name or not password:
        raise HTTPException(503, "Admin credentials are not configured")
    return name, password


def current_admin(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext:
    """Require an active admin access token."""
    auth = _current_account(credentials, db, {"admin"})
    name, password = admin_credentials()
    try:
        admin_service.require_current_admin(auth.user, name, password)
    except PermissionError:
        raise unauthorized() from None
    return auth


@router.post("/login")
def admin_login(request: LoginRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Check .env credentials, then create an Argon2-backed admin session."""
    name, password = admin_credentials()
    try:
        return admin_service.login(db, request.user_name, request.password, name, password)
    except PermissionError:
        raise unauthorized()
    except RuntimeError as exc:
        raise HTTPException(503, str(exc)) from exc


@router.post("/refresh")
def admin_refresh(request: RefreshRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Rotate an admin refresh token while .env credentials still match."""
    name, password = admin_credentials()
    try:
        admin_service.require_refresh_admin(db, name, password)
    except PermissionError:
        raise unauthorized()
    return _refresh(request, db, {"admin"})


@router.post("/logout")
def admin_logout(auth: Annotated[AuthContext, Depends(current_admin)], db: Annotated[Session, Depends(get_db)]) -> dict:
    """Blacklist the admin access token and revoke its session."""
    return _logout(auth, db)


@router.get("/monitor")
def admin_monitor(auth: Annotated[AuthContext, Depends(current_admin)],
                  db: Annotated[Session, Depends(get_db)],
                  start_date: date | None = None, end_date: date | None = None) -> dict:
    """Report dashboard analytics and legacy monitor metrics."""
    try:
        return monitor_report(db, start_date, end_date)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
