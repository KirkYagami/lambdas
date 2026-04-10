"""
Centralised configuration built from environment variables.

Every Lambda gets these injected automatically by Terraform — no .env needed.
"""

import os

# ── Flags ─────────────────────────────────────────────────────────────────────

IS_LOCAL: bool = os.getenv("IS_LOCAL", "true").lower() == "true"

# ── PostgreSQL ────────────────────────────────────────────────────────────────

_ssl = "" if IS_LOCAL else " sslmode=require"

PG_CONFIG: str = (
    f"host={os.getenv('POSTGRES_HOST', 'localhost')} "
    f"port={os.getenv('POSTGRES_PORT', '5432')} "
    f"user={os.getenv('POSTGRES_USER', 'postgres')} "
    f"password={os.getenv('POSTGRES_PASS', 'postgres')} "
    f"dbname={os.getenv('POSTGRES_NAME', 'postgres')} "
    f"connect_timeout=15"
    f"{_ssl}"
)

# ── JWT ───────────────────────────────────────────────────────────────────────

JWT_SECRET: str = os.getenv("JWT_SECRET", "dev-secret-change-in-production")
JWT_ALGORITHM: str = "HS256"
JWT_EXPIRY_MINUTES: int = int(os.getenv("JWT_EXPIRY_MINUTES", "60"))