"""Authentication rules and session transactions shared by all account roles."""

from datetime import datetime, timezone
from secrets import token_hex

from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from shero_backend.auth.tokens import InvalidToken, create_token, token_hash, token_lifetime, verify_token
from shero_backend.repositories import database, users

hasher = PasswordHasher()


def register_user(db: Session, name: str, email: str, password: str):
    """Register a normal user and commit a salted Argon2 hash."""
    if users.get_user_by_name(db, name) or users.get_user_by_email(db, email):
        raise ValueError("User name or email already registered")
    try:
        user = users.create_user(db, name, email, hasher.hash(password), role="user")
        database.commit(db)
        return user
    except IntegrityError as exc:
        database.rollback(db)
        raise ValueError("User name or email already registered") from exc


def authenticate_access(db: Session, token: str, roles: set[str]):
    """Validate an access token against its account, blacklist, and session."""
    try:
        claims = verify_token(token, "access")
    except InvalidToken as exc:
        raise PermissionError("Invalid or expired credentials") from exc
    if users.is_blacklisted(db, token):
        raise PermissionError("Invalid or expired credentials")
    session = users.get_session(db, claims["sid"])
    user = users.get_user(db, claims["sub"])
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    if (session is None or user is None or not user.is_active
            or user.role not in roles or claims["role"] != user.role
            or session.user_id != user.id or session.revoked_at is not None
            or session.expires_at <= now):
        raise PermissionError("Invalid or expired credentials")
    return user, session, claims


def login_user(db: Session, name: str, password: str, roles: set[str]) -> dict:
    """Check credentials, create refresh session, and commit it."""
    user = users.get_user_by_name(db, name)
    if user is None or not user.is_active or user.role not in roles:
        raise PermissionError("Invalid or expired credentials")
    try:
        hasher.verify(user.password_hash, password)
    except (VerificationError, ValueError) as exc:
        raise PermissionError("Invalid or expired credentials") from exc
    if hasher.check_needs_rehash(user.password_hash):
        user.password_hash = hasher.hash(password)
    now = datetime.now(timezone.utc)
    session = users.create_session(db, user.id, token_hex(32), (now + token_lifetime("refresh")).replace(tzinfo=None))
    refresh_token = create_token(user, session.id, "refresh", now)
    session.token_hash = token_hash(refresh_token)
    access_token = create_token(user, session.id, "access", now)
    database.commit(db)
    return {"access_token": access_token, "refresh_token": refresh_token, "token_type": "bearer"}


def refresh_user(db: Session, refresh_token: str, roles: set[str]) -> dict:
    """Rotate an owned refresh session and commit the new hash."""
    try:
        claims = verify_token(refresh_token, "refresh")
    except InvalidToken as exc:
        raise PermissionError("Invalid or expired credentials") from exc
    now = datetime.now(timezone.utc)
    session = users.get_active_session(db, token_hash(refresh_token), now.replace(tzinfo=None))
    if session is None or session.id != claims["sid"] or session.user_id != claims["sub"]:
        raise PermissionError("Invalid or expired credentials")
    user = users.get_user(db, session.user_id)
    if user is None or user.role not in roles or claims["role"] != user.role:
        raise PermissionError("Invalid or expired credentials")
    new_refresh = create_token(user, session.id, "refresh", now)
    session.token_hash = token_hash(new_refresh)
    session.expires_at = (now + token_lifetime("refresh")).replace(tzinfo=None)
    access_token = create_token(user, session.id, "access", now)
    database.commit(db)
    return {"access_token": access_token, "refresh_token": new_refresh, "token_type": "bearer"}


def logout_user(db: Session, token: str, claims: dict, session) -> dict:
    """Blacklist the access token, revoke its refresh session, and commit."""
    expiry = datetime.fromtimestamp(claims["exp"], timezone.utc).replace(tzinfo=None)
    users.blacklist_token(db, token, expiry)
    users.revoke_session(db, session, datetime.now(timezone.utc).replace(tzinfo=None))
    database.commit(db)
    return {"message": "Logged out", "refresh_token": None}
