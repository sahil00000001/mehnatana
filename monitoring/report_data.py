"""Everything the daily report shows, for the 24 hours from 11 PM IST the day before to 11 PM IST on the day.

"Real work" is any audit log entry except a login, on a real company (demo and test companies, marked by a
LIN starting DEMO-LIN- or TEST-LIN-, are left out) or on no company (rate tables, minimum wages, password).
"""
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from statistics import mean

from django.conf import settings
from django.db import DatabaseError
from django.db.models import Q
from django.utils import timezone

from core.models import AuditLog

from . import probes, sentences, storage as breakdown
from .models import HealthCheck

REPORT_HOUR = 23  # 11 PM IST (the owner moved it from 10 PM on 20-12-2026)
LATE_START_HOURS = 12  # GitHub may start the job hours late; up to 11 AM it still reports the day before
MADE_UP_LIN = ("DEMO-LIN-", "TEST-LIN-")
MAX_TIMELINE = 200
MB = 1024 * 1024
TOP_COMPANIES = 5


def window(day):
    """(start, end): 23:00 IST the day before → 23:00 IST on `day`, as aware datetimes."""
    tz = timezone.get_current_timezone()
    end = timezone.make_aware(datetime.combine(day, time(REPORT_HOUR)), tz)
    return end - timedelta(days=1), end


def default_day(now=None):
    """The day the 23:00 IST job reports on, even if GitHub starts it hours late (it once started the 22:00 job at
    01:26). Before 11 AM: the day before; from 11 AM (a test run by hand): today."""
    now = now or timezone.now()
    return timezone.localtime(now - timedelta(hours=LATE_START_HOURS)).date()


@dataclass
class Section:
    company: str
    lines: list


@dataclass
class Row:
    time: str
    company: str
    user: str
    what: str


@dataclass
class Health:
    checks: int = 0
    failed: int = 0
    uptime_pct: float | None = None
    avg_db_ms: int | None = None
    max_db_ms: int | None = None
    avg_app_ms: int | None = None
    restores: int = 0
    restore_failures: int = 0
    site_failures: int = 0
    points: list = field(default_factory=list)  # [(datetime, db_ms or None, ok)]


@dataclass
class Storage:
    limit: int
    used: int | None = None
    app_bytes: int | None = None
    growth: int | None = None
    largest: list = field(default_factory=list)  # [(table, bytes)]
    kinds: list = field(default_factory=list)      # [(label, bytes)] in the fixed order of storage.KINDS
    companies: list = field(default_factory=list)  # [(name, bytes)], largest first, at most TOP_COMPANIES
    other_companies: int = 0                       # the rest of the companies together
    shared: int | None = None                      # rows that belong to no company
    system: int | None = None                      # outside PayCore's schema: Supabase and PostgreSQL themselves

    @property
    def left(self):
        return None if self.used is None else max(0, self.limit - self.used)

    @property
    def pct(self):
        return None if self.used is None else self.used * 100 / self.limit

    @property
    def level(self):
        pct = self.pct
        return "unknown" if pct is None else "full" if pct >= 90 else "warn" if pct >= 80 else "ok"


@dataclass
class WrongRow:
    company: str
    month: str
    who: str
    what: str


@dataclass
class Report:
    day: date
    start: datetime
    end: datetime
    entries: list
    logins: int
    sections: list
    timeline: list
    more: int
    changes_by_hour: list
    health: Health
    storage: Storage
    kpis: dict
    salary_checks: list = field(default_factory=list)  # [WrongRow]: salary rows that do not add up

    @property
    def quiet(self):
        return not self.entries

    @property
    def status(self):
        h = self.health
        failing = h.failed or h.restores or h.restore_failures or h.site_failures or self.salary_checks
        return "problems" if failing else "healthy"


def _real_work(start, end):
    made_up = Q()
    for prefix in MADE_UP_LIN:
        made_up |= Q(company__lin__startswith=prefix)
    return list(AuditLog.objects.filter(created_at__gte=start, created_at__lt=end)
                .exclude(action="login").exclude(made_up)
                .select_related("company", "user").order_by("created_at", "id"))


def _company(entry):
    return entry.company.trade_name if entry.company_id else "All companies"


def _user(entry):
    return entry.user.get_username() if entry.user_id else "GitHub job"


def _health(start, end):
    readings = list(HealthCheck.objects.filter(checked_at__gte=start, checked_at__lt=end, source="github")
                    .order_by("checked_at"))
    h = Health(checks=len(readings))
    if not readings:
        return h
    ok = [r for r in readings if r.ok]
    h.failed = len(readings) - len(ok)
    h.uptime_pct = round(len(ok) * 100 / len(readings), 1)
    db_times = [r.db_ms for r in ok if r.db_ms is not None]
    app_times = [r.app_ms for r in readings if r.app_ms is not None]
    if db_times:
        h.avg_db_ms, h.max_db_ms = round(mean(db_times)), max(db_times)
    if app_times:
        h.avg_app_ms = round(mean(app_times))
    h.restores = sum(r.event == HealthCheck.Event.RESTORED for r in readings)
    h.restore_failures = sum(r.event == HealthCheck.Event.RESTORE_FAILED for r in readings)
    h.site_failures = sum(r.site_ok is False for r in readings)
    h.points = [(r.checked_at, r.db_ms if r.ok else None, r.ok) for r in readings]
    return h


def _salary_checks():
    """Every saved salary row of every real company, read back against payroll/integrity.py (added 20-12-2026
    after a take-home row paid the advance back as incentive). Months already finalised are checked too."""
    from payroll.integrity import line_problems
    from payroll.models import PayrollLine

    made_up = Q()
    for prefix in MADE_UP_LIN:
        made_up |= Q(company__lin__startswith=prefix)
    found = []
    lines = (PayrollLine.objects.exclude(made_up).select_related("company", "run")
             .order_by("company__trade_name", "run__month", "employee__emp_code"))
    for line in lines.iterator(chunk_size=500):
        problems = line_problems(line)
        if problems:
            found.append(WrongRow(company=line.company.trade_name, month=line.run.label,
                                  who=f"{line.code} {line.name}", what="; ".join(problems)))
    return found


def _storage(start, end):
    s = Storage(limit=settings.DB_SIZE_LIMIT_MB * MB)
    try:
        sizes = probes.sizes()
        s.largest = probes.largest_tables(5)
    except DatabaseError:
        sizes = None
    snapshot = breakdown.latest()
    data = snapshot.data if snapshot else {}
    if not sizes and data.get("db_bytes") is not None:
        sizes = {"db_bytes": data["db_bytes"], "app_bytes": data.get("app_bytes")}
    s.kinds = [(k["label"], k["bytes"]) for k in data.get("kinds", [])]
    ranked = [(c["name"] + (" (demo or test)" if c.get("made_up") else ""), c["bytes"])
              for c in data.get("companies", []) if c.get("bytes")]
    s.companies, s.other_companies = ranked[:TOP_COMPANIES], sum(b for _n, b in ranked[TOP_COMPANIES:])
    s.shared, s.system = data.get("shared_bytes"), data.get("other_bytes")
    if sizes:
        s.used, s.app_bytes = sizes["db_bytes"], sizes["app_bytes"]
        before = (HealthCheck.objects.filter(checked_at__lt=start, db_bytes__isnull=False)
                  .order_by("-checked_at").values_list("db_bytes", flat=True).first())
        if before is not None:
            s.growth = s.used - before
    return s


def build(day):
    start, end = window(day)
    entries = _real_work(start, end)
    logins = AuditLog.objects.filter(created_at__gte=start, created_at__lt=end, action="login").count()

    by_company = {}
    for entry in entries:
        by_company.setdefault(_company(entry), []).append(entry)
    sections = [Section(company=name, lines=sentences.summarise(items))
                for name, items in sorted(by_company.items(), key=lambda kv: (kv[0] == "All companies", kv[0]))]

    timeline = [Row(time=timezone.localtime(e.created_at).strftime("%d %b %H:%M"), company=_company(e),
                    user=_user(e), what=sentences.describe(e)) for e in entries[:MAX_TIMELINE]]

    by_hour = [0] * 24
    for entry in entries:
        by_hour[min(23, int((entry.created_at - start).total_seconds() // 3600))] += 1

    health, storage = _health(start, end), _storage(start, end)
    kpis = {
        "changes": len(entries),
        "companies": len({e.company_id for e in entries if e.company_id}),
        "users": len({_user(e) for e in entries}),
        "uptime_pct": health.uptime_pct,
        "avg_db_ms": health.avg_db_ms,
        "used_bytes": storage.used,
        "limit_bytes": storage.limit,
    }
    return Report(day=day, start=start, end=end, entries=entries, logins=logins, sections=sections,
                  timeline=timeline, more=max(0, len(entries) - MAX_TIMELINE), changes_by_hour=by_hour,
                  health=health, storage=storage, kpis=kpis, salary_checks=_salary_checks())
