"""
Teams service — CRUD for teams, membership management, and org analytics.

Routes (all under /api/teams via CloudFront):
  GET    /api/teams                         list all teams
  POST   /api/teams                         create team         (manager+)
  GET    /api/teams/{id}                    get one team
  PUT    /api/teams/{id}                    update team         (manager+)
  DELETE /api/teams/{id}                    delete team         (admin)

  GET    /api/teams/{id}/members            list members
  POST   /api/teams/{id}/members            add member          (manager+)
  DELETE /api/teams/{id}/members/{ind_id}   remove member       (manager+)

  GET    /api/teams/analytics/leader-not-colocated   business question 4
  GET    /api/teams/analytics/leader-non-direct      business question 5
  GET    /api/teams/analytics/high-contractor-ratio  business question 6
  GET    /api/teams/analytics/reporting-to-org       business question 7

  GET    /api/teams/health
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
    require_role,
    serialize,
    serialize_rows,
)

# ── App ───────────────────────────────────────────────────────────────────────

app = create_app(
    title="Teams Service",
    root_path="/api/teams",
    on_startup=ensure_tables,
)


# ── Schemas ───────────────────────────────────────────────────────────────────

class TeamCreate(BaseModel):
    name: str = Field(..., min_length=1, max_length=255)
    description: str | None = None
    location_id: int | None = None
    leader_id: int | None = None
    org_leader_id: int | None = None


class TeamUpdate(BaseModel):
    name: str | None = Field(None, min_length=1, max_length=255)
    description: str | None = None
    location_id: int | None = None
    leader_id: int | None = None
    org_leader_id: int | None = None


class AddMemberRequest(BaseModel):
    individual_id: int


# ── Helpers ───────────────────────────────────────────────────────────────────

def _get_or_404(team_id: int) -> dict:
    rows = execute_query(PG_CONFIG, "SELECT * FROM teams WHERE id = %s", (team_id,))
    if not rows:
        raise HTTPException(status_code=404, detail="Team not found")
    return rows[0]


def _validate_individual(individual_id: int, field: str = "individual_id") -> None:
    rows = execute_query(PG_CONFIG, "SELECT id FROM individuals WHERE id = %s", (individual_id,))
    if not rows:
        raise HTTPException(status_code=400, detail=f"{field} {individual_id} does not exist")


def _validate_location(location_id: int) -> None:
    rows = execute_query(PG_CONFIG, "SELECT id FROM locations WHERE id = %s", (location_id,))
    if not rows:
        raise HTTPException(status_code=400, detail=f"location_id {location_id} does not exist")


def _team_detail(team_id: int) -> dict:
    """Fetch a team with all joined info — location, leader, org_leader, member count."""
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT
            t.*,
            l.name  AS location_name,
            l.city  AS location_city,
            l.country AS location_country,
            ldr.name AS leader_name,
            ldr.email AS leader_email,
            ldr.role_type AS leader_role_type,
            ldr.location_id AS leader_location_id,
            org.name  AS org_leader_name,
            org.email AS org_leader_email,
            COUNT(DISTINCT tm.individual_id) AS member_count
        FROM teams t
        LEFT JOIN locations   l   ON l.id   = t.location_id
        LEFT JOIN individuals ldr ON ldr.id = t.leader_id
        LEFT JOIN individuals org ON org.id = t.org_leader_id
        LEFT JOIN team_members tm ON tm.team_id = t.id
        WHERE t.id = %s
        GROUP BY t.id, l.id, ldr.id, org.id
        """,
        (team_id,),
    )
    if not rows:
        raise HTTPException(status_code=404, detail="Team not found")
    return serialize(rows[0])


# ── Routes ────────────────────────────────────────────────────────────────────

@app.get("/health")
def health():
    rows = execute_query(PG_CONFIG, "SELECT version()")
    return {"status": "ok", "postgres": rows[0]["version"] if rows else "unknown"}


@app.get("/")
def list_teams(
    location_id: int | None = Query(None),
    leader_id: int | None = Query(None),
    _user: dict = Depends(get_current_user),
):
    """List all teams with counts and joined info."""
    conditions, params = [], []
    if location_id:
        conditions.append("t.location_id = %s")
        params.append(location_id)
    if leader_id:
        conditions.append("t.leader_id = %s")
        params.append(leader_id)

    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    rows = execute_query(
        PG_CONFIG,
        f"""
        SELECT
            t.*,
            l.name AS location_name, l.city, l.country,
            ldr.name AS leader_name, ldr.role_type AS leader_role_type,
            org.name AS org_leader_name,
            COUNT(DISTINCT tm.individual_id) AS member_count
        FROM teams t
        LEFT JOIN locations   l   ON l.id   = t.location_id
        LEFT JOIN individuals ldr ON ldr.id = t.leader_id
        LEFT JOIN individuals org ON org.id = t.org_leader_id
        LEFT JOIN team_members tm ON tm.team_id = t.id
        {where}
        GROUP BY t.id, l.id, ldr.id, org.id
        ORDER BY t.id
        """,
        tuple(params),
    )
    return serialize_rows(rows)


@app.post("/", status_code=status.HTTP_201_CREATED)
def create_team(
    body: TeamCreate,
    _user: dict = Depends(require_min_role("manager")),
):
    """Create a team — manager+ only."""
    if body.location_id:
        _validate_location(body.location_id)
    if body.leader_id:
        _validate_individual(body.leader_id, "leader_id")
    if body.org_leader_id:
        _validate_individual(body.org_leader_id, "org_leader_id")

    row = execute_insert_returning(
        PG_CONFIG,
        """
        INSERT INTO teams (name, description, location_id, leader_id, org_leader_id)
        VALUES (%s, %s, %s, %s, %s) RETURNING *
        """,
        (body.name, body.description, body.location_id, body.leader_id, body.org_leader_id),
    )
    return _team_detail(row["id"])


@app.get("/{team_id}")
def get_team(team_id: int, _user: dict = Depends(get_current_user)):
    """Get one team with full detail."""
    return _team_detail(team_id)


@app.put("/{team_id}")
def update_team(
    team_id: int,
    body: TeamUpdate,
    _user: dict = Depends(require_min_role("manager")),
):
    """Partial update — manager+ only."""
    _get_or_404(team_id)
    updates = {k: v for k, v in body.model_dump().items() if v is not None}
    if not updates:
        raise HTTPException(status_code=400, detail="No fields to update")

    if "location_id" in updates:
        _validate_location(updates["location_id"])
    if "leader_id" in updates:
        _validate_individual(updates["leader_id"], "leader_id")
    if "org_leader_id" in updates:
        _validate_individual(updates["org_leader_id"], "org_leader_id")

    set_clause = ", ".join(f"{col} = %s" for col in updates)
    execute_update(
        PG_CONFIG,
        f"UPDATE teams SET {set_clause}, updated_at = NOW() WHERE id = %s",
        tuple(list(updates.values()) + [team_id]),
    )
    return _team_detail(team_id)


@app.delete("/{team_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_team(team_id: int, _user: dict = Depends(require_role(["admin"]))):
    """Delete a team — admin only."""
    _get_or_404(team_id)
    execute_update(PG_CONFIG, "DELETE FROM teams WHERE id = %s", (team_id,))


# ── Member management ─────────────────────────────────────────────────────────

@app.get("/{team_id}/members")
def list_members(team_id: int, _user: dict = Depends(get_current_user)):
    """List all members of a team."""
    _get_or_404(team_id)
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT i.*, l.name AS location_name, l.city, l.country, tm.joined_at
        FROM individuals i
        JOIN team_members tm ON tm.individual_id = i.id
        LEFT JOIN locations l ON l.id = i.location_id
        WHERE tm.team_id = %s
        ORDER BY i.name
        """,
        (team_id,),
    )
    return serialize_rows(rows)


@app.post("/{team_id}/members", status_code=status.HTTP_201_CREATED)
def add_member(
    team_id: int,
    body: AddMemberRequest,
    _user: dict = Depends(require_min_role("manager")),
):
    """Add an individual to a team — manager+ only."""
    _get_or_404(team_id)
    _validate_individual(body.individual_id)

    existing = execute_query(
        PG_CONFIG,
        "SELECT 1 FROM team_members WHERE team_id = %s AND individual_id = %s",
        (team_id, body.individual_id),
    )
    if existing:
        raise HTTPException(status_code=409, detail="Individual is already a member")

    execute_update(
        PG_CONFIG,
        "INSERT INTO team_members (team_id, individual_id) VALUES (%s, %s)",
        (team_id, body.individual_id),
    )
    return list_members(team_id, _user)


@app.delete("/{team_id}/members/{individual_id}", status_code=status.HTTP_204_NO_CONTENT)
def remove_member(
    team_id: int,
    individual_id: int,
    _user: dict = Depends(require_min_role("manager")),
):
    """Remove a member from a team — manager+ only."""
    _get_or_404(team_id)
    affected = execute_update(
        PG_CONFIG,
        "DELETE FROM team_members WHERE team_id = %s AND individual_id = %s",
        (team_id, individual_id),
    )
    if affected == 0:
        raise HTTPException(status_code=404, detail="Member not found in this team")


# ── Analytics — answers all 4 business questions directly ─────────────────────

@app.get("/analytics/leader-not-colocated")
def leader_not_colocated(_user: dict = Depends(get_current_user)):
    """
    Business Q4: Teams where the leader is NOT in the same location as the team.
    """
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT
            t.id, t.name,
            l.city AS team_city,
            ldr.name AS leader_name,
            ll.city AS leader_city
        FROM teams t
        JOIN individuals ldr ON ldr.id = t.leader_id
        LEFT JOIN locations l   ON l.id   = t.location_id
        LEFT JOIN locations ll  ON ll.id  = ldr.location_id
        WHERE t.leader_id IS NOT NULL
          AND (t.location_id IS NULL
               OR ldr.location_id IS NULL
               OR t.location_id != ldr.location_id)
        ORDER BY t.name
        """,
    )
    return {"count": len(rows), "teams": serialize_rows(rows)}


@app.get("/analytics/leader-non-direct")
def leader_non_direct(_user: dict = Depends(get_current_user)):
    """
    Business Q5: Teams where the leader is non-direct staff (contractor).
    """
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT t.id, t.name, ldr.name AS leader_name, ldr.role_type
        FROM teams t
        JOIN individuals ldr ON ldr.id = t.leader_id
        WHERE ldr.role_type = 'non_direct'
        ORDER BY t.name
        """,
    )
    return {"count": len(rows), "teams": serialize_rows(rows)}


@app.get("/analytics/high-contractor-ratio")
def high_contractor_ratio(
    threshold: float = Query(0.20, description="Ratio threshold e.g. 0.20 = 20%"),
    _user: dict = Depends(get_current_user),
):
    """
    Business Q6: Teams with non-direct staff ratio above threshold (default 20%).
    """
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT
            t.id,
            t.name,
            COUNT(tm.individual_id)                                          AS total_members,
            COUNT(CASE WHEN i.role_type = 'non_direct' THEN 1 END)          AS non_direct_count,
            ROUND(
                COUNT(CASE WHEN i.role_type = 'non_direct' THEN 1 END)::numeric
                / NULLIF(COUNT(tm.individual_id), 0) * 100, 2
            ) AS non_direct_pct
        FROM teams t
        JOIN team_members tm ON tm.team_id = t.id
        JOIN individuals  i  ON i.id = tm.individual_id
        GROUP BY t.id, t.name
        HAVING COUNT(CASE WHEN i.role_type = 'non_direct' THEN 1 END)::float
             / NULLIF(COUNT(tm.individual_id), 0) > %s
        ORDER BY non_direct_pct DESC
        """,
        (threshold,),
    )
    return {"threshold_pct": threshold * 100, "count": len(rows), "teams": serialize_rows(rows)}


@app.get("/analytics/reporting-to-org")
def reporting_to_org(_user: dict = Depends(get_current_user)):
    """
    Business Q7: Teams that report to an organisation leader.
    """
    rows = execute_query(
        PG_CONFIG,
        """
        SELECT t.id, t.name, org.name AS org_leader_name, org.email AS org_leader_email
        FROM teams t
        JOIN individuals org ON org.id = t.org_leader_id
        ORDER BY org.name, t.name
        """,
    )
    return {"count": len(rows), "teams": serialize_rows(rows)}


# ── Lambda entrypoint ─────────────────────────────────────────────────────────

handler = create_handler(app)