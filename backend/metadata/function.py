"""
Metadata service — reference data management (locations).

This Lambda owns all lookup / reference tables that other services
depend on but don't own. Currently: locations.

Routes (all under /api/metadata via CloudFront):
  GET    /api/metadata/locations            list all locations
  POST   /api/metadata/locations            create location   (admin+)
  GET    /api/metadata/locations/{id}       get one
  PUT    /api/metadata/locations/{id}       update            (admin+)
  DELETE /api/metadata/locations/{id}       delete            (admin)
  GET    /api/metadata/health
"""

from fastapi import Depends, HTTPException, status
from pydantic import BaseModel, Field

from shared import (
    PG_CONFIG,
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
    title="Metadata Service",
    root_path="/api/metadata",
    on_startup=ensure_tables,
)


# ── Schemas ───────────────────────────────────────────────────────────────────

class LocationCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    city: str = Field(..., min_length=1, max_length=255)
    country: str = Field(..., min_length=1, max_length=255)


class LocationUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    city: str | None = Field(None, min_length=1, max_length=255)
    country: str | None = Field(None, min_length=1, max_length=255)


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_or_404(location_id: int) -> dict:
    rows = execute_query(PG_CONFIG, "SELECT * FROM locations WHERE id = %s", (location_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Location not found")
    return rows[0]


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    rows = execute_query(PG_CONFIG, "SELECT version()")
    return {"status": "ok", "postgres": rows[0]["version"] if rows else "unknown"}


@app.get("/locations")
def list_locations(_user: dict = Depends(get_current_user)):
    """List all locations — any authenticated user."""
    rows = execute_query(PG_CONFIG, "SELECT * FROM locations ORDER BY country, city")
    return serialize_rows(rows)


@app.post("/locations", status_code=status.HTTP_201_CREATED)
def create_location(
    body: LocationCreate,
    _user: dict = Depends(require_role(["admin"])),
):
    """Create a location — admin only."""
    existing = execute_query(
        PG_CONFIG,
        "SELECT id FROM locations WHERE name = %s AND city = %s AND country = %s",
        (body.name, body.city, body.country),
    )
    if existing:
        raise HTTPException(status_code=409, detail="Location already exists")

    row = execute_insert_returning(
        PG_CONFIG,
        "INSERT INTO locations (name, city, country) VALUES (%s, %s, %s) RETURNING *",
        (body.name, body.city, body.country),
    )
    return serialize(row)


@app.get("/locations/{location_id}")
def get_location(location_id: int, _user: dict = Depends(get_current_user)):
    """Get one location."""
    return serialize(_get_or_404(location_id))


@app.put("/locations/{location_id}")
def update_location(
    location_id: int,
    body: LocationUpdate,
    _user: dict = Depends(require_role(["admin"])),
):
    """Update a location — admin only."""
    _get_or_404(location_id)

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    set_clause = ", ".join(f"{col} = %s" for col in updates)
    execute_update(
        PG_CONFIG,
        f"UPDATE locations SET {set_clause}, updated_at = NOW() WHERE id = %s",
        tuple(list(updates.values()) + [location_id]),
    )
    return serialize(_get_or_404(location_id))


@app.delete("/locations/{location_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_location(
    location_id: int,
    _user: dict = Depends(require_role(["admin"])),
):
    """
    Delete a location — admin only.
    Will fail if any team or individual still references this location (FK constraint).
    """
    _get_or_404(location_id)
    try:
        execute_update(PG_CONFIG, "DELETE FROM locations WHERE id = %s", (location_id,))
    except Exception as e:
        if "foreign key" in str(e).lower():
            raise HTTPException(
                status_code=409,
                detail="Cannot delete: location is still referenced by teams or individuals",
            )
        raise


# ── Lambda entrypoint ─────────────────────────────────────────────────────────

handler = create_handler(app)