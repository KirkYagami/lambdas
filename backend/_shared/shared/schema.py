"""
Database schema bootstrap.

Called once per Lambda cold start via the on_startup hook in create_app().
All CREATE TABLE IF NOT EXISTS statements live here — single source of truth
for the schema across all Lambdas.

Each Lambda only calls ensure_tables() — idempotent, safe to run repeatedly.
"""

import logging
from .postgres_service import execute_update
from .config import PG_CONFIG

logger = logging.getLogger(__name__)


def ensure_tables() -> None:
    """
    Create all application tables if they don't already exist.
    Order matters — referenced tables must exist before FK tables.
    """

    # 1. Locations — no FK dependencies
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS locations (
            id         SERIAL PRIMARY KEY,
            name       VARCHAR(255) NOT NULL,
            city       VARCHAR(255) NOT NULL,
            country    VARCHAR(255) NOT NULL,
            created_at TIMESTAMP DEFAULT NOW(),
            updated_at TIMESTAMP DEFAULT NOW()
        )
    """)

    # 2. Individuals — depends on locations
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS individuals (
            id          SERIAL PRIMARY KEY,
            name        VARCHAR(255) NOT NULL,
            email       VARCHAR(255) UNIQUE NOT NULL,
            role_type   VARCHAR(50)  NOT NULL DEFAULT 'direct'
                            CHECK (role_type IN ('direct', 'non_direct')),
            location_id INTEGER REFERENCES locations(id) ON DELETE SET NULL,
            created_at  TIMESTAMP DEFAULT NOW(),
            updated_at  TIMESTAMP DEFAULT NOW()
        )
    """)

    # 3. Users — auth identities, depends on individuals (nullable FK)
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS users (
            id            SERIAL PRIMARY KEY,
            email         VARCHAR(255) UNIQUE NOT NULL,
            password_hash VARCHAR(255) NOT NULL,
            role          VARCHAR(50)  NOT NULL DEFAULT 'viewer'
                              CHECK (role IN ('admin', 'manager', 'contributor', 'viewer')),
            individual_id INTEGER REFERENCES individuals(id) ON DELETE SET NULL,
            created_at    TIMESTAMP DEFAULT NOW(),
            updated_at    TIMESTAMP DEFAULT NOW()
        )
    """)

    # 4. Teams — depends on locations and individuals
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS teams (
            id             SERIAL PRIMARY KEY,
            name           VARCHAR(255) NOT NULL,
            description    TEXT,
            location_id    INTEGER REFERENCES locations(id) ON DELETE SET NULL,
            leader_id      INTEGER REFERENCES individuals(id) ON DELETE SET NULL,
            org_leader_id  INTEGER REFERENCES individuals(id) ON DELETE SET NULL,
            created_at     TIMESTAMP DEFAULT NOW(),
            updated_at     TIMESTAMP DEFAULT NOW()
        )
    """)

    # 5. Team members — junction table, depends on teams and individuals
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS team_members (
            team_id       INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
            individual_id INTEGER NOT NULL REFERENCES individuals(id) ON DELETE CASCADE,
            joined_at     TIMESTAMP DEFAULT NOW(),
            PRIMARY KEY (team_id, individual_id)
        )
    """)

    # 6. Achievements — depends on teams
    execute_update(PG_CONFIG, """
        CREATE TABLE IF NOT EXISTS achievements (
            id          SERIAL PRIMARY KEY,
            team_id     INTEGER NOT NULL REFERENCES teams(id) ON DELETE CASCADE,
            title       VARCHAR(255) NOT NULL,
            description TEXT,
            month       DATE NOT NULL,
            created_at  TIMESTAMP DEFAULT NOW(),
            updated_at  TIMESTAMP DEFAULT NOW()
        )
    """)

    logger.info("All tables verified / created")