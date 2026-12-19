"""Where the database storage goes: by kind of data and by company.

PostgreSQL knows the size of each table, not of each company. So each table's size (with its indexes) is shared
out by each company's share of the table's row data (pg_column_size), which makes per-company figures close
estimates. Uploaded files are kept in mtn_stored_file under private/<kind>/<COMPANY CODE>/…, so they are counted
from their stored sizes. Rows that belong to no company (rate tables, logins, sessions, health readings) are
"Shared".
"""
from django.apps import apps
from django.conf import settings
from django.db import connection
from django.utils import timezone

KINDS = [
    ("files", "Uploaded files and logos"),
    ("salary", "Salary months"),
    ("staff", "Staff records"),
    ("money", "Advances and settlements"),
    ("audit", "Audit log"),
    ("settings", "Settings and rate tables"),
]
LABELS = dict(KINDS)
_BY_APP = {"payroll": "salary", "employees": "staff", "leave": "staff", "letters": "staff",
           "advances": "money", "settlements": "money"}
FILES_TABLE = "mtn_stored_file"
MADE_UP_LIN = ("DEMO-LIN-", "TEST-LIN-")


def _models_by_table():
    return {m._meta.db_table: m for m in apps.get_models()}


def kind_of(table):
    if table == FILES_TABLE:
        return "files"
    if table == "mtn_audit_log":
        return "audit"
    model = _models_by_table().get(table)
    return _BY_APP.get(model._meta.app_label, "settings") if model is not None else "settings"


def split_by_company(table_bytes, raw_by_company):
    """Share `table_bytes` out in proportion to each company's raw row bytes (None = rows with no company)."""
    total = sum(raw_by_company.values())
    if not total:
        return {key: 0 for key in raw_by_company}
    return {key: round(table_bytes * raw / total) for key, raw in raw_by_company.items()}


def _rows(sql, params=()):
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        return cursor.fetchall()


def measure():
    """The breakdown as a JSON-ready dict, or None when the database is not PostgreSQL (local work, tests)."""
    if connection.vendor != "postgresql":
        return None
    from companies.models import Company

    schema = settings.DB_SCHEMA or "public"
    quote = connection.ops.quote_name
    db_bytes = _rows("SELECT pg_database_size(current_database())")[0][0]
    tables = dict(_rows(
        "SELECT c.relname, pg_total_relation_size(c.oid) FROM pg_class c "
        "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE n.nspname = %s AND c.relkind = 'r'", [schema]))
    app_bytes = sum(tables.values())

    kinds = {key: 0 for key, _label in KINDS}
    companies = {row["id"]: {**row, "bytes": 0, "files_bytes": 0, "by_kind": {k: 0 for k in kinds}}
                 for row in Company.objects.values("id", "code", "trade_name", "lin")}
    by_code = {c["code"]: cid for cid, c in companies.items()}
    shared = {k: 0 for k in kinds}

    def add(owner, kind, size):
        if owner in companies:
            companies[owner]["bytes"] += size
            companies[owner]["by_kind"][kind] += size
        else:
            shared[kind] += size

    owned = {m._meta.db_table for m in apps.get_models()
             if any(f.name == "company" and f.is_relation for f in m._meta.concrete_fields)}
    company_table = Company._meta.db_table
    for table, size in tables.items():
        kind = kind_of(table)
        kinds[kind] += size
        if table == FILES_TABLE:
            raw = {}
            for code, stored in _rows(f"SELECT split_part(name, '/', 3), COALESCE(SUM(size), 0) FROM {quote(table)} "
                                      "GROUP BY 1"):
                owner = by_code.get(code)
                raw[owner] = raw.get(owner, 0) + int(stored)
            for owner, part in split_by_company(size, raw).items():
                add(owner, kind, part)
                if owner in companies:
                    companies[owner]["files_bytes"] += part
        elif table in owned or table == company_table:
            column = "id" if table == company_table else "company_id"
            raw = {owner: int(b) for owner, b in _rows(
                f"SELECT {column}, COALESCE(SUM(pg_column_size(t.*)), 0) FROM {quote(table)} t GROUP BY {column}")}
            for owner, part in split_by_company(size, raw).items():
                add(owner, kind, part)
        else:
            add(None, kind, size)

    ranked = sorted(companies.values(), key=lambda c: -c["bytes"])
    return {
        "db_bytes": int(db_bytes),
        "app_bytes": int(app_bytes),
        "other_bytes": max(0, int(db_bytes) - int(app_bytes)),
        "kinds": [{"key": k, "label": LABELS[k], "bytes": kinds[k]} for k, _label in KINDS],
        "companies": [{"id": c["id"], "code": c["code"], "name": c["trade_name"],
                       "made_up": (c["lin"] or "").startswith(MADE_UP_LIN), "bytes": c["bytes"],
                       "files_bytes": c["files_bytes"], "by_kind": c["by_kind"]} for c in ranked],
        "shared_bytes": sum(shared.values()),
        "shared_by_kind": shared,
    }


def save_snapshot(data, now=None):
    from .models import StorageSnapshot

    now = now or timezone.now()
    snapshot, _created = StorageSnapshot.objects.update_or_create(
        day=timezone.localdate(now), defaults={"measured_at": now, "data": data})
    return snapshot


def latest():
    from .models import StorageSnapshot

    return StorageSnapshot.objects.order_by("-day").first()
