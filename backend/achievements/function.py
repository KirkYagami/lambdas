"""
Achievements service — monthly team achievements CRUD.

Routes (all under /api/achievements via CloudFront):
  GET    /api/achievements                  list all (supports ?team_id= ?month=)
  POST   /api/achievements                  create    (contributor+)
  GET    /api/achievements/{id}             get one
  PUT    /api/achievements/{id}             update    (contributor+)
  DELETE /api/achievements/{id}             delete    (manager+)
  GET    /api/achievements/health
"""

from fastapi import Depends, HTTPException, Query, status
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
    require_min_role,
    serialize,
    serialize_rows,
)

# ── App ───────────────────────────────────────────────────────────────────────

app = create_app(
    title="Achievements Service",
    root_path="/api/achievements",
    on_startup=ensure_tables,
)


# ── Schemas ───────────────────────────────────────────────────────────────────

class AchievementCreate(BaseModel):
    team_id: int
    title: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    month: str = Field(
        ...,
        description="Month in YYYY-MM format e.g. 2024-03",
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
    )


class AchievementUpdate(BaseModel):
    title: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    month: str | None = Field(
        None,
        pattern=r"^\d{4}-(0[1-9]|1[0-2])$",
    )


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_or_404(achievement_id: int) -> dict:
    rows = execute_query(
        PG_CONFIG, "SELECT * FROM achievements WHERE id = %s", (achievement_id,)
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Achievement not found")
    return rows[0]


def _validate_team(team_id: int) -> None:
    rows = execute_query(PG_CONFIG, "SELECT id FROM teams WHERE id = %s", (team_id,))
    if not rows:
        raise HTTPException(status_code=400, detail=f"team_id {team_id} does not exist")


def _with_team(rows: list[dict]) -> list[dict]:
    """Joins team name into each achievement row."""
    return serialize_rows(rows)


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    rows = execute_query(PG_CONFIG, "SELECT version()")
    return {"status": "ok", "postgres": rows[0]["version"] if rows else "unknown"}


@app.get("/")
def list_achievements(
    team_id: int | None = Query(None),
    month: str | None = Query(None, pattern=r"^\d{4}-(0[1-9]|1[0-2])$"),
    _user: dict = Depends(get_current_user),
):
    """
    List achievements. Optionally filter by team_id and/or month (YYYY-MM).
    Answers Business Q3: monthly achievements per team.
    """
    conditions, params = [], []

    if team_id:
        conditions.append("a.team_id = %s")
        params.append(team_id)
    if month:
        # month stored as DATE — match on YYYY-MM prefix
        conditions.append("TO_CHAR(a.month, 'YYYY-MM') = %s")
        params.append(month)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""

    rows = execute_query(
        PG_CONFIG,
        f"""
        SELECT a.*, t.name AS team_name
        FROM achievements a
        JOIN teams t ON t.id = a.team_id
        {where}
        ORDER BY a.month DESC, a.id
        """,
        tuple(params),
    )
    return serialize_rows(rows)


@app.post("/", status_code=status.HTTP_201_CREATED)
def create_achievement(
    body: AchievementCreate,
    _user: dict = Depends(require_min_role("contributor")),
):
    """Create an achievement — contributor+ only."""
    _validate_team(body.team_id)

    # Store month as first day of the month DATE
    month_date = f"{body.month}-01"

    row = execute_insert_returning(
        PG_CONFIG,
        """
        INSERT INTO achievements (team_id, title, description, month)
        VALUES (%s, %s, %s, %s) RETURNING *
        """,
        (body.team_id, body.title, body.description, month_date),
    )
    return serialize(row)


@app.get("/{achievement_id}")
def get_achievement(achievement_id: int, _user: dict = Depends(get_current_user)):
    """Get one achievement with team name."""
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT a.*, t.name AS team_name
        FROM achievements a
        JOIN teams t ON t.id = a.team_id
        WHERE a.id = %s
        """,
        (achievement_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Achievement not found")
    return serialize(rows[0])


@app.put("/{achievement_id}")
def update_achievement(
    achievement_id: int,
    body: AchievementUpdate,
    _user: dict = Depends(require_min_role("contributor")),
):
    """Partial update — contributor+ only."""
    _get_or_404(achievement_id)

    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    # Convert YYYY-MM to DATE
    if "month" in updates:
        updates["month"] = f"{updates['month']}-01"

    set_clause = ", ".join(f"{col} = %s" for col in updates)
    execute_update(
        PG_CONFIG,
        f"UPDATE achievements SET {set_clause}, updated_at = NOW() WHERE id = %s",
        tuple(list(updates.values()) + [achievement_id]),
    )
    return get_achievement(achievement_id, _user)


@app.delete("/{achievement_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_achievement(
    achievement_id: int,
    _user: dict = Depends(require_min_role("manager")),
):
    """Delete an achievement — manager+ only."""
    _get_or_404(achievement_id)
    execute_update(PG_CONFIG, "DELETE FROM achievements WHERE id = %s", (achievement_id,))


# ── Lambda entrypoint ─────────────────────────────────────────────────────────

handler = create_handler(app)