"""Authentication API routes."""

from dataclasses import dataclass
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from shero_backend.models.user import User, UserSession
from shero_backend.api.dependencies import get_db
from shero_backend.schemas.auth import LoginRequest, RefreshRequest, RegisterRequest
from shero_backend.auth import auth_service

router = APIRouter(prefix="/auth", tags=["auth"])
bearer = HTTPBearer(auto_error=False)
hasher = auth_service.hasher


@dataclass
class AuthContext:
    user: User
    session: UserSession
    token: str
    claims: dict


def unauthorized() -> HTTPException:
    """Build a consistent 401 response."""
    return HTTPException(401, "Invalid or expired credentials", headers={"WWW-Authenticate": "Bearer"})


def current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext:
    """Validate a normal user's access token and session."""
    return _current_account(credentials, db, {"user", "customer"})


def current_reviewer(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    db: Annotated[Session, Depends(get_db)],
) -> AuthContext:
    """Validate a reviewer's access token and session."""
    return _current_account(credentials, db, {"reviewer"})


def _current_account(credentials, db: Session, roles: set[str]) -> AuthContext:
    """Check the access JWT, account role, blacklist, and session."""
    if credentials is None:
        raise unauthorized()
    try:
        user, session, claims = auth_service.authenticate_access(db, credentials.credentials, roles)
    except PermissionError:
        raise unauthorized() from None
    return AuthContext(user, session, credentials.credentials, claims)


def user_response(user: User) -> dict:
    """Return account fields without the password hash."""
    return {"id": user.id, "user_name": user.name, "user_email": user.email,
            "role": user.role, "is_active": user.is_active, "created_at": user.created_at}


@router.post("/register", status_code=201)
def register(request: RegisterRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Create a normal user with a salted Argon2 password hash."""
    try:
        user = auth_service.register_user(db, request.user_name, request.user_email, request.password)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    return user_response(user)


@router.post("/login")
def login(request: LoginRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Log in a normal user."""
    return _login(request, db, {"user", "customer"})


def _login(request: LoginRequest, db: Session, roles: set[str]) -> dict:
    """Verify credentials and create a session for an allowed role."""
    try:
        return auth_service.login_user(db, request.user_name, request.password, roles)
    except PermissionError:
        raise unauthorized() from None


@router.post("/refresh")
def refresh(request: RefreshRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Rotate a normal user's refresh token."""
    return _refresh(request, db, {"user", "customer"})


def _refresh(request: RefreshRequest, db: Session, roles: set[str]) -> dict:
    """Rotate a refresh token only for the expected account role."""
    try:
        return auth_service.refresh_user(db, request.refresh_token, roles)
    except PermissionError:
        raise unauthorized() from None


@router.post("/logout")
def logout(auth: Annotated[AuthContext, Depends(current_user)], db: Annotated[Session, Depends(get_db)]) -> dict:
    """Log out a normal user."""
    return _logout(auth, db)


def _logout(auth: AuthContext, db: Session) -> dict:
    """Blacklist an access token and revoke its refresh session."""
    return auth_service.logout_user(db, auth.token, auth.claims, auth.session)


@router.get("/me")
def me(auth: Annotated[AuthContext, Depends(current_user)]) -> dict:
    """Return the authenticated user's public fields."""
    return user_response(auth.user)


@router.post("/reviewer/login")
def reviewer_login(request: LoginRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Log in a reviewer, rejecting normal user credentials."""
    return _login(request, db, {"reviewer"})


@router.post("/reviewer/refresh")
def reviewer_refresh(request: RefreshRequest, db: Annotated[Session, Depends(get_db)]) -> dict:
    """Rotate a reviewer's refresh token."""
    return _refresh(request, db, {"reviewer"})


@router.post("/reviewer/logout")
def reviewer_logout(
    auth: Annotated[AuthContext, Depends(current_reviewer)],
    db: Annotated[Session, Depends(get_db)],
) -> dict:
    """Log out a reviewer and revoke the session."""
    return _logout(auth, db)


@router.get("/reviewer/me")
def reviewer_me(auth: Annotated[AuthContext, Depends(current_reviewer)]) -> dict:
    """Return the authenticated reviewer's public fields."""
    return user_response(auth.user)
