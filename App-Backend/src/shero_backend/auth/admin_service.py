"""Administrator account rules shared by login, refresh, and access checks."""

import hmac
from datetime import datetime, timezone

from argon2.exceptions import VerificationError
from sqlalchemy.orm import Session

from shero_backend.auth import auth_service
from shero_backend.repositories import database, users

ADMIN_EMAIL = "admin@local.invalid"


def login(db: Session, name: str, password: str, configured_name: str, configured_password: str) -> dict:
    """Sync the .env administrator account, then issue an admin session."""
    if (not hmac.compare_digest(name.encode(), configured_name.encode())
            or not hmac.compare_digest(password.encode(), configured_password.encode())):
        raise PermissionError("Invalid or expired credentials")
    admin = users.get_user_by_email(db, ADMIN_EMAIL)
    if admin is None:
        if users.get_user_by_name(db, configured_name):
            raise RuntimeError("Admin username conflicts with an existing account")
        admin = users.create_user(db, configured_name, ADMIN_EMAIL,
                                auth_service.hasher.hash(configured_password), role="admin")
    elif admin.role != "admin":
        raise RuntimeError("Admin account conflicts with an existing account")
    else:
        if admin.name != configured_name and users.get_user_by_name(db, configured_name):
            raise RuntimeError("Admin username conflicts with an existing account")
        try:
            matches = auth_service.hasher.verify(admin.password_hash, configured_password)
        except (VerificationError, ValueError):
            matches = False
        if admin.name != configured_name or not matches:
            users.revoke_user_sessions(db, admin.id, datetime.now(timezone.utc).replace(tzinfo=None))
            admin.name = configured_name
            admin.password_hash = auth_service.hasher.hash(configured_password)
    try:
        return auth_service.login_user(db, name, password, {"admin"})
    except Exception:
        database.rollback(db)
        raise


def require_current_admin(user, configured_name: str, configured_password: str) -> None:
    """Reject a token after the configured admin credentials change."""
    try:
        if user.name != configured_name or not auth_service.hasher.verify(user.password_hash, configured_password):
            raise PermissionError("Invalid or expired credentials")
    except (VerificationError, ValueError) as exc:
        raise PermissionError("Invalid or expired credentials") from exc


def require_refresh_admin(db: Session, configured_name: str, configured_password: str) -> None:
    """Allow refresh only while the stored admin matches .env."""
    admin = users.get_user_by_email(db, ADMIN_EMAIL)
    if admin is None or admin.role != "admin":
        raise PermissionError("Invalid or expired credentials")
    require_current_admin(admin, configured_name, configured_password)
