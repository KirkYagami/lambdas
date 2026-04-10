"""
Auth service — user registration, login, token refresh, and user management.

Routes (all under /api/auth via CloudFront):
  POST  /api/auth/register        register a new user
  POST  /api/auth/login           login, receive JWT
  POST  /api/auth/refresh         refresh an existing token
  GET   /api/auth/me              get current user profile
  GET   /api/auth/users           list all users (admin only)
  PUT   /api/auth/users/{id}      update user role (admin only)
  DELETE /api/auth/users/{id}     delete a user (admin only)
"""

import bcrypt
from fastapi import Depends, HTTPException, status
from pydantic import BaseModel, EmailStr, Field

from shared import (
    PG_CONFIG,
    create_access_token,
    create_app,
    create_handler,
    ensure_tables,
    execute_insert_returning,
    execute_query,
    execute_update,
    get_current_user,
    require_role,
    serialize,
    serialize_rows,
)

# ── App ───────────────────────────────────────────────────────────────────────

app = create_app(
    title="Auth Service",
    root_path="/api/auth",
    on_startup=ensure_tables,
)


# ── Schemas ───────────────────────────────────────────────────────────────────

class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(..., min_length=8)
    role: str = Field("viewer", pattern="^(admin|manager|contributor|viewer)$")
    individual_id: int | None = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class UserResponse(BaseModel):
    id: int
    email: str
    role: str
    individual_id: int | None
    created_at: str
    updated_at: str


class UpdateRoleRequest(BaseModel):
    role: str = Field(..., pattern="^(admin|manager|contributor|viewer)$")


# ── Helpers ───────────────────────────────────────────────────────────────────

def _hash_password(plain: str) -> str:
    return bcrypt.hashpw(plain.encode(), bcrypt.gensalt()).decode()


def _verify_password(plain: str, hashed: str) -> bool:
    return bcrypt.checkpw(plain.encode(), hashed.encode())


def _get_user_by_email(email: str) -> dict | None:
    rows = execute_query(PG_CONFIG, "SELECT * FROM users WHERE email = %s", (email,))
    return rows[0] if rows else None


def _get_user_by_id(user_id: int) -> dict | None:
    rows = execute_query(PG_CONFIG, "SELECT * FROM users WHERE id = %s", (user_id,))
    return rows[0] if rows else None


# ── Routes ────────────────────────────────────────────────────────────────────

@app.post("/register", status_code=status.HTTP_201_CREATED)
def register(body: RegisterRequest):
    """Register a new user account."""
    if _get_user_by_email(body.email):
        raise HTTPException(status_code=409, detail="Email already registered")

    # Verify individual_id exists if provided
    if body.individual_id:
        rows = execute_query(
            PG_CONFIG, "SELECT id FROM individuals WHERE id = %s", (body.individual_id,)
        )
        if not rows:
            raise HTTPException(status_code=400, detail="individual_id does not exist")

    row = execute_insert_returning(
        PG_CONFIG,
        """
        INSERT INTO users (email, password_hash, role, individual_id)
        VALUES (%s, %s, %s, %s) RETURNING *
        """,
        (body.email, _hash_password(body.password), body.role, body.individual_id),
    )
    user = serialize(row)
    del user["password_hash"]
    token = create_access_token(user["id"], user["email"], user["role"])
    return {"user": user, "access_token": token, "token_type": "bearer"}


@app.post("/login")
def login(body: LoginRequest):
    """Authenticate and return a JWT."""
    user = _get_user_by_email(body.email)
    if not user or not _verify_password(body.password, user["password_hash"]):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )
    token = create_access_token(user["id"], user["email"], user["role"])
    safe = serialize(user)
    del safe["password_hash"]
    return {"user": safe, "access_token": token, "token_type": "bearer"}


@app.post("/refresh")
def refresh(current_user: dict = Depends(get_current_user)):
    """Issue a fresh token for an already-authenticated user."""
    user = _get_user_by_id(int(current_user["sub"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    token = create_access_token(user["id"], user["email"], user["role"])
    return {"access_token": token, "token_type": "bearer"}


@app.get("/me")
def me(current_user: dict = Depends(get_current_user)):
    """Return the current user's profile."""
    user = _get_user_by_id(int(current_user["sub"]))
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
    safe = serialize(user)
    del safe["password_hash"]
    return safe


@app.get("/users")
def list_users(current_user: dict = Depends(require_role(["admin"]))):
    """List all users — admin only."""
    rows = execute_query(PG_CONFIG, "SELECT * FROM users ORDER BY id")
    result = []
    for row in rows:
        safe = serialize(row)
        del safe["password_hash"]
        result.append(safe)
    return result


@app.put("/users/{user_id}")
def update_role(
    user_id: int,
    body: UpdateRoleRequest,
    current_user: dict = Depends(require_role(["admin"])),
):
    """Update a user's role — admin only."""
    if int(current_user["sub"]) == user_id:
        raise HTTPException(status_code=400, detail="Cannot change your own role")
    affected = execute_update(
        PG_CONFIG,
        "UPDATE users SET role = %s, updated_at = NOW() WHERE id = %s",
        (body.role, user_id),
    )
    if affected == 0:
        raise HTTPException(status_code=404, detail="User not found")
    user = _get_user_by_id(user_id)
    safe = serialize(user)
    del safe["password_hash"]
    return safe


@app.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_user(
    user_id: int,
    current_user: dict = Depends(require_role(["admin"])),
):
    """Delete a user — admin only."""
    if int(current_user["sub"]) == user_id:
        raise HTTPException(status_code=400, detail="Cannot delete your own account")
    affected = execute_update(PG_CONFIG, "DELETE FROM users WHERE id = %s", (user_id,))
    if affected == 0:
        raise HTTPException(status_code=404, detail="User not found")


# ── Lambda entrypoint ─────────────────────────────────────────────────────────

handler = create_handler(app)