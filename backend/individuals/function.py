"""
Individuals service — CRUD for ACME org members.

Routes (all under /api/individuals via CloudFront):
  GET    /api/individuals                list all (supports ?role_type= ?location_id=)
  POST   /api/individuals                create  (manager+)
  GET    /api/individuals/{id}           get one
  PUT    /api/individuals/{id}           update  (manager+)
  DELETE /api/individuals/{id}           delete  (admin only)
  GET    /api/individuals/{id}/teams     teams this individual belongs to
  GET    /api/individuals/health         health check
"""

from fastapi import Depends, HTTPException, Query, status
from pydantic import BaseModel, EmailStr, Field

from shared import (
    PG_CONFIG,
    create_app,
    create_handler,
    ensure_tables,
    execute_insert_returning,
    execute_query,
    execute_update,
    get_current_user,
    require_min_role,
    require_role,
    serialize,
    serialize_rows,
)

# ── App ───────────────────────────────────────────────────────────────────────

app = create_app(
    title="Individuals Service",
    root_path="/api/individuals",
    on_startup=ensure_tables,
)


# ── Schemas ───────────────────────────────────────────────────────────────────

class IndividualCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    email: EmailStr
    role_type: str = Field("direct", pattern="^(direct|non_direct)$")
    location_id: int | None = None


class IndividualUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    email: EmailStr | None = None
    role_type: str | None = Field(None, pattern="^(direct|non_direct)$")
    location_id: int | None = None


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_or_404(individual_id: int) -> dict:
    rows = execute_query(
        PG_CONFIG, "SELECT * FROM individuals WHERE id = %s", (individual_id,)
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Individual not found")
    return rows[0]


def _validate_location(location_id: int) -> None:
    rows = execute_query(PG_CONFIG, "SELECT id FROM locations WHERE id = %s", (location_id,))
    if not rows:
        raise HTTPException(status_code=400, detail=f"location_id {location_id} does not exist")


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    rows = execute_query(PG_CONFIG, "SELECT version()")
    return {"status": "ok", "postgres": rows[0]["version"] if rows else "unknown"}


@app.get("/")
def list_individuals(
    role_type: str | None = Query(None, pattern="^(direct|non_direct)$"),
    location_id: int | None = Query(None),
    _user: dict = Depends(get_current_user),
):
    """List all individuals with optional filters."""
    conditions, params = [], []

    if role_type:
        conditions.append("role_type = %s")
        params.append(role_type)
    if location_id:
        conditions.append("location_id = %s")
        params.append(location_id)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = execute_query(
        PG_CONFIG,
        f"""
        SELECT i.*, l.name AS location_name, l.city, l.country
        FROM individuals i
        LEFT JOIN locations l ON l.id = i.location_id
        {where}
        ORDER BY i.id
        """,
        tuple(params),
    )
    return serialize_rows(rows)


@app.post("/", status_code=status.HTTP_201_CREATED)
def create_individual(
    body: IndividualCreate,
    _user: dict = Depends(require_min_role("manager")),
):
    """Create a new individual — manager+ only."""
    if body.location_id:
        _validate_location(body.location_id)

    existing = execute_query(
        PG_CONFIG, "SELECT id FROM individuals WHERE email = %s", (body.email,)
    )
    if existing:
        raise HTTPException(status_code=409, detail="Email already exists")

    row = execute_insert_returning(
        PG_CONFIG,
        "INSERT INTO individuals (name, email, role_type, location_id) VALUES (%s, %s, %s, %s) RETURNING *",
        (body.name, body.email, body.role_type, body.location_id),
    )
    return serialize(row)


@app.get("/{individual_id}")
def get_individual(
    individual_id: int,
    _user: dict = Depends(get_current_user),
):
    """Get one individual with location info."""
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT i.*, l.name AS location_name, l.city, l.country
        FROM individuals i
        LEFT JOIN locations l ON l.id = i.location_id
        WHERE i.id = %s
        """,
        (individual_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Individual not found")
    return serialize(rows[0])


@app.put("/{individual_id}")
def update_individual(
    individual_id: int,
    body: IndividualUpdate,
    _user: dict = Depends(require_min_role("manager")),
):
    """Partial update — manager+ only."""
    _get_or_404(individual_id)

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    if "location_id" in updates:
        _validate_location(updates["location_id"])

    set_clause = ", ".join(f"{col} = %s" for col in updates)
    values = list(updates.values()) + [individual_id]

    execute_update(
        PG_CONFIG,
        f"UPDATE individuals SET {set_clause}, updated_at = NOW() WHERE id = %s",
        tuple(values),
    )
    return get_individual(individual_id, _user)


@app.delete("/{individual_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_individual(
    individual_id: int,
    _user: dict = Depends(require_role(["admin"])),
):
    """Delete an individual — admin only."""
    _get_or_404(individual_id)
    execute_update(PG_CONFIG, "DELETE FROM individuals WHERE id = %s", (individual_id,))


@app.get("/{individual_id}/teams")
def get_individual_teams(
    individual_id: int,
    _user: dict = Depends(get_current_user),
):
    """Get all teams this individual belongs to."""
    _get_or_404(individual_id)
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT t.*, l.name AS location_name, l.city, l.country, tm.joined_at
        FROM teams t
        JOIN team_members tm ON tm.team_id = t.id
        LEFT JOIN locations l ON l.id = t.location_id
        WHERE tm.individual_id = %s
        ORDER BY t.id
        """,
        (individual_id,),
    )
    return serialize_rows(rows)


# ── Lambda entrypoint ─────────────────────────────────────────────────────────

handler = create_handler(app)