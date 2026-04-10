"""
PostgreSQL connection management and query helpers.

Module-level connection pooling — connection persists across warm Lambda
invocations within the same container, dramatically reducing cold-start cost.
"""

import logging
from psycopg import connect, Connection

logger = logging.getLogger(__name__)

_PG_CONN: Connection | None = None


def get_connection(config: str) -> Connection:
    """Return a pooled connection, creating one if needed or if closed."""
    global _PG_CONN
    try:
        if _PG_CONN is None or _PG_CONN.closed:
            logger.info("Opening new PostgreSQL connection")
            _PG_CONN = connect(config)
        return _PG_CONN
    except Exception as e:
        logger.error("PostgreSQL connection failed: %s", e)
        _PG_CONN = None
        raise


def execute_query(config: str, sql: str, params: tuple = ()) -> list[dict]:
    """Run a SELECT — returns rows as list of dicts."""
    global _PG_CONN
    conn = get_connection(config)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            columns = [d[0] for d in cur.description]
            return [dict(zip(columns, row)) for row in cur.fetchall()]
    except Exception as e:
        logger.error("execute_query error: %s | sql: %s", e, sql)
        _PG_CONN = None
        raise


def execute_update(config: str, sql: str, params: tuple = ()) -> int:
    """Run INSERT / UPDATE / DELETE — returns rowcount."""
    global _PG_CONN
    conn = get_connection(config)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()
            return cur.rowcount
    except Exception as e:
        logger.error("execute_update error: %s | sql: %s", e, sql)
        conn.rollback()
        _PG_CONN = None
        raise


def execute_insert_returning(config: str, sql: str, params: tuple = ()) -> dict | None:
    """Run INSERT ... RETURNING * — returns the new row as a dict."""
    global _PG_CONN
    conn = get_connection(config)
    try:
        with conn.cursor() as cur:
            cur.execute(sql, params)
            conn.commit()
            if cur.description is None:
                return None
            columns = [d[0] for d in cur.description]
            row = cur.fetchone()
            return dict(zip(columns, row)) if row else None
    except Exception as e:
        logger.error("execute_insert_returning error: %s | sql: %s", e, sql)
        conn.rollback()
        _PG_CONN = None
        raise


def execute_many(config: str, sql: str, params_list: list[tuple]) -> None:
    """Run a batch INSERT / UPDATE efficiently using executemany."""
    global _PG_CONN
    conn = get_connection(config)
    try:
        with conn.cursor() as cur:
            cur.executemany(sql, params_list)
            conn.commit()
    except Exception as e:
        logger.error("execute_many error: %s | sql: %s", e, sql)
        conn.rollback()
        _PG_CONN = None
        raise