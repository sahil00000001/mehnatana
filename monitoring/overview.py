"""The System overview (top of Home) and the System health and storage page.

Pages only read what the hourly keep-up job saved: today's storage snapshot and the last 24 hours of health
readings (two small queries), so they stay fast. Sizes per company are estimates (see storage.py).
"""
from datetime import timedelta

from django.conf import settings
from django.utils import timezone

from . import storage
from .models import HealthCheck, StorageSnapshot
from .report_email import KIND_COLOURS, size

MB = 1024 * 1024
TOP = 5
JOB_LATE = timedelta(hours=2)  # the hourly job counts as running if it saved a reading within 2 hours


def _pct(part, whole):
    return 0.0 if not whole else max(0.0, min(100.0, part * 100 / whole))


def _storage(data, today):
    limit = settings.DB_SIZE_LIMIT_MB * MB
    used = data.get("db_bytes") or 0
    pct = _pct(used, limit)
    level = "full" if pct >= 90 else "warn" if pct >= 80 else "ok"
    week_ago = (StorageSnapshot.objects.filter(day__lte=today - timedelta(days=7)).order_by("-day")
                .values_list("data", flat=True).first())
    growth = used - week_ago["db_bytes"] if week_ago and week_ago.get("db_bytes") is not None else None
    full_in_days = None
    if growth and growth > 0:
        full_in_days = round((limit - used) / (growth / 7))
    return {
        "used": size(used), "limit": size(limit), "left": size(max(0, limit - used)), "pct": round(pct, 1),
        "bar": round(pct, 1), "level": level,
        "level_words": {"ok": "Plenty of space", "warn": "Getting full: over 80%",
                        "full": "Nearly full: over 90%"}[level],
        "growth": None if growth is None else ("+" if growth >= 0 else "−") + size(abs(growth)),
        "full_in": None if full_in_days is None else (
            f"about {full_in_days // 365} years" if full_in_days >= 730 else
            f"about {full_in_days // 30} months" if full_in_days >= 60 else f"about {full_in_days} days"),
        "app": size(data.get("app_bytes")), "system": size(data.get("other_bytes")),
        "app_pct": round(_pct(data.get("app_bytes") or 0, used), 1),
    }


def _companies(data, company):
    rows = [c for c in data.get("companies", []) if c.get("bytes")]
    app = data.get("app_bytes") or 1
    top, rest = rows[:TOP], rows[TOP:]
    if company is not None and rest and any(c["id"] == company.pk for c in rest):
        mine = next(c for c in rest if c["id"] == company.pk)  # the open company is always shown
        top, rest = top + [mine], [c for c in rest if c["id"] != company.pk]
    items = [{"name": c["name"], "size": size(c["bytes"]), "bytes": c["bytes"], "made_up": c.get("made_up"),
              "is_open": company is not None and c["id"] == company.pk} for c in top]
    if rest:
        items.append({"name": f"{len(rest)} other companies", "size": size(sum(c["bytes"] for c in rest)),
                      "bytes": sum(c["bytes"] for c in rest)})
    if data.get("shared_bytes"):
        items.append({"name": "Shared: rate tables, logins, readings", "size": size(data["shared_bytes"]),
                      "bytes": data["shared_bytes"]})
    biggest = max([i["bytes"] for i in items] + [1])
    for item in items:
        item["bar"] = round(_pct(item["bytes"], biggest), 1)
        item["share"] = round(_pct(item["bytes"], app), 1)
    return items


def _kinds(data):
    kinds = data.get("kinds", [])
    total = sum(k["bytes"] for k in kinds) or 1
    return [{"label": k["label"], "size": size(k["bytes"]), "pct": round(_pct(k["bytes"], total), 1),
             "colour": KIND_COLOURS[i % len(KIND_COLOURS)]} for i, k in enumerate(kinds)]


def _health(now):
    since = now - timedelta(hours=24)
    readings = list(HealthCheck.objects.filter(checked_at__gte=since).order_by("checked_at"))
    hourly = [r for r in readings if r.source == HealthCheck.Source.GITHUB]
    top_of_hour = now.replace(minute=0, second=0, microsecond=0)
    hours = []
    for back in range(23, -1, -1):
        start = top_of_hour - timedelta(hours=back)
        inside = [r for r in hourly if start <= r.checked_at < start + timedelta(hours=1)]
        state = "failed" if any(not r.ok for r in inside) else "ok" if inside else "none"
        ms = next((r.db_ms for r in reversed(inside) if r.ok and r.db_ms is not None), None)
        words = {"ok": "answered", "failed": "did not answer", "none": "no check"}[state]
        hours.append({"state": state, "label": f"{timezone.localtime(start):%H:00} · {words}"
                      + (f" · {ms} ms" if ms is not None else "")})
    last = readings[-1] if readings else None
    last_ok = next((r for r in reversed(readings) if r.ok and r.db_ms is not None), None)
    failed = sum(h["state"] == "failed" for h in hours)
    checked = sum(h["state"] != "none" for h in hours)
    if last is None:
        status, label = "unknown", "No checks yet"
    elif not last.ok:
        status, label = "down", "Database not answering"
    elif failed:
        status, label = "warn", f"Healthy now · {failed} failed {'hour' if failed == 1 else 'hours'} today"
    else:
        status, label = "ok", "All systems healthy"
    return {
        "status": status, "label": label, "db_ms": last_ok.db_ms if last_ok else None,
        "app_ms": next((r.app_ms for r in reversed(hourly) if r.app_ms is not None), None),
        "last_check": timezone.localtime(last.checked_at) if last else None,
        "hours": hours, "ok_hours": checked - failed, "checked_hours": checked,
        "job_running": bool(hourly) and now - hourly[-1].checked_at <= JOB_LATE,
        "restores": sum(r.event == HealthCheck.Event.RESTORED for r in readings),
    }


def build(company=None):
    snapshot = storage.latest()
    if snapshot is None:
        return None
    now = timezone.now()
    data = snapshot.data
    return {
        "measured_at": timezone.localtime(snapshot.measured_at),
        "storage": _storage(data, timezone.localdate(now)),
        "companies": _companies(data, company),
        "kinds": _kinds(data),
        "health": _health(now),
    }


def history(days=30):
    """[(day, bytes used)] for the storage line on the System page, oldest first."""
    since = timezone.localdate() - timedelta(days=days - 1)
    return [(s.day, s.data.get("db_bytes")) for s in StorageSnapshot.objects.filter(day__gte=since).order_by("day")
            if s.data.get("db_bytes") is not None]


def company_table():
    """Every company's estimated size by kind, largest first, with the shared rows and the totals."""
    snapshot = storage.latest()
    if snapshot is None:
        return None
    data = snapshot.data
    keys = [k for k, _label in storage.KINDS]
    rows = [{"name": c["name"], "made_up": c.get("made_up"), "cells": [size(c["by_kind"].get(k, 0)) for k in keys],
             "total": size(c["bytes"]), "share": round(_pct(c["bytes"], data.get("app_bytes") or 1), 1)}
            for c in data.get("companies", [])]
    shared = data.get("shared_by_kind") or {}
    return {"kinds": [label for _k, label in storage.KINDS], "rows": rows,
            "shared": {"cells": [size(shared.get(k, 0)) for k in keys], "total": size(data.get("shared_bytes"))},
            "app": size(data.get("app_bytes")), "system": size(data.get("other_bytes")),
            "db": size(data.get("db_bytes"))}
