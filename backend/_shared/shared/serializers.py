"""
Serialization helpers used by every Lambda.

Converts psycopg row dicts (which may contain datetime, Decimal, date objects)
into plain Python dicts that FastAPI / JSON can handle cleanly.
"""

from datetime import datetime, date
from decimal import Decimal


def serialize(row: dict) -> dict:
    """Convert a single DB row dict to a JSON-safe dict."""
    result = {}
    for k, v in row.items():
        if isinstance(v, datetime):
            result[k] = v.isoformat()
        elif isinstance(v, date):
            result[k] = v.isoformat()
        elif isinstance(v, Decimal):
            result[k] = float(v)
        else:
            result[k] = v
    return result


def serialize_rows(rows: list[dict]) -> list[dict]:
    """Serialize a list of DB row dicts."""
    return [serialize(row) for row in rows]