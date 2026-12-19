"""Small, read-only questions to the database: does it answer, how fast, how big is it.

Sizes and connections are PostgreSQL-only; on SQLite (local work and tests) they are "not available".
"""
from time import perf_counter

from django.conf import settings
from django.db import connection


def ping():
    """Milliseconds for SELECT 1. Raises django.db.DatabaseError when the database does not answer."""
    started = perf_counter()
    with connection.cursor() as cursor:
        cursor.execute("SELECT 1")
        cursor.fetchone()
    return max(0, round((perf_counter() - started) * 1000))


def _postgresql():
    return connection.vendor == "postgresql"


def sizes():
    """{'db_bytes', 'app_bytes', 'connections'}: the whole database, PayCore's schema, open connections."""
    if not _postgresql():
        return None
    with connection.cursor() as cursor:
        cursor.execute("SELECT pg_database_size(current_database())")
        db_bytes = cursor.fetchone()[0]
        cursor.execute(
            "SELECT COALESCE(SUM(pg_total_relation_size(c.oid)), 0) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relkind IN ('r', 'm')",
            [settings.DB_SCHEMA or "public"])
        app_bytes = cursor.fetchone()[0]
        cursor.execute("SELECT count(*) FROM pg_stat_activity WHERE datname = current_database()")
        connections = cursor.fetchone()[0]
    return {"db_bytes": int(db_bytes), "app_bytes": int(app_bytes), "connections": int(connections)}


def largest_tables(limit=5):
    """[(table name, bytes)] for PayCore's own tables only, largest first."""
    if not _postgresql():
        return []
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relkind = 'r' "
            "ORDER BY 2 DESC LIMIT %s",
            [settings.DB_SCHEMA or "public", limit])
        return [(name, int(size)) for name, size in cursor.fetchall()]
