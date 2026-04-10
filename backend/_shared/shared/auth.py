"""
JWT authentication and RBAC helpers.

Used by every Lambda as a FastAPI dependency — no inter-Lambda calls needed.
Each Lambda verifies the token locally using the shared JWT_SECRET.

Roles (highest → lowest):
  admin       — full access, manage users and roles
  manager     — manage everything except users/roles
  contributor — create/update but not delete
  viewer      — read-only
"""

import logging
from datetime import datetime, timedelta, timezone
from typing import Annotated

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from .config import JWT_ALGORITHM, JWT_EXPIRY_MINUTES, JWT_SECRET

logger = logging.getLogger(__name__)

# Role hierarchy — higher index = more permissions
ROLE_HIERARCHY = ["viewer", "contributor", "manager", "admin"]

bearer_scheme = HTTPBearer(auto_error=True)


# ── Token creation (used by auth Lambda only) ─────────────────────────────────

def create_access_token(user_id: int, email: str, role: str) -> str:
    """Create a signed JWT access token."""
    expire = datetime.now(timezone.utc) + timedelta(minutes=JWT_EXPIRY_MINUTES)
    payload = {
        "sub": str(user_id),
        "email": email,
        "role": role,
        "exp": expire,
        "iat": datetime.now(timezone.utc),
    }
    return jwt.encode(payload, JWT_SECRET, algorithm=JWT_ALGORITHM)


# ── Token verification ────────────────────────────────────────────────────────

def decode_token(token: str) -> dict:
    """
    Decode and verify a JWT. Raises HTTPException on any failure.
    Returns the decoded payload dict.
    """
    try:
        payload = jwt.decode(token, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        return payload
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token has expired",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.InvalidTokenError as e:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail=f"Invalid token: {e}",
            headers={"WWW-Authenticate": "Bearer"},
        )


# ── FastAPI dependencies ──────────────────────────────────────────────────────

def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials, Depends(bearer_scheme)],
) -> dict:
    """
    FastAPI dependency — extracts and verifies the Bearer token.
    Returns the decoded JWT payload as a dict with keys:
      sub (user id), email, role
    """
    return decode_token(credentials.credentials)


def require_role(allowed_roles: list[str]):
    """
    FastAPI dependency factory — enforces minimum role.

    Usage:
        @app.delete("/{id}")
        def delete(user=Depends(require_role(["admin", "manager"]))):
            ...
    """
    def _check(user: dict = Depends(get_current_user)) -> dict:
        if user.get("role") not in allowed_roles:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Required roles: {allowed_roles}",
            )
        return user
    return _check


def require_min_role(min_role: str):
    """
    FastAPI dependency factory — enforces minimum role by hierarchy.
    e.g. require_min_role("contributor") allows contributor, manager, admin.
    """
    def _check(user: dict = Depends(get_current_user)) -> dict:
        user_role = user.get("role", "viewer")
        if ROLE_HIERARCHY.index(user_role) < ROLE_HIERARCHY.index(min_role):
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail=f"Access denied. Minimum role required: {min_role}",
            )
        return user
    return _check