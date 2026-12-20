"""The daily report as an email: HTML (table layout, inline styles, so Gmail and Outlook show it the same), a plain
text version, and the two charts as inline PNG pictures (Content-ID <activity> and <health>)."""
import base64
from email.mime.image import MIMEImage
from email.utils import formataddr

from django.conf import settings
from django.core.mail import EmailMultiAlternatives
from django.template.loader import render_to_string
from django.utils import timezone

from core.formatting import plain_number

# dataviz reference palette: the categorical slots in their fixed order, one per kind of data (storage.KINDS),
# and the status colours, which always come with words.
KIND_COLOURS = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17"]
BLUE = "#257de0"
LEVEL_COLOURS = {"ok": BLUE, "warn": "#f2a600", "full": "#dc3c3d", "unknown": "#c9c9c9"}


def size(value):
    if value is None:
        return "—"
    mb = value / 1024 / 1024
    if mb >= 100:
        return f"{mb:,.0f} MB"
    if mb >= 1:
        return f"{mb:,.1f} MB"
    return f"{value / 1024:,.0f} KB"


def _pct(part, whole):
    return 0 if not whole else max(0.0, min(100.0, part * 100 / whole))


def _plural(n, one, many):
    return f"{plain_number(n)} {one if n == 1 else many}"


def subject(report):
    when = report.day.strftime("%a %d %b %Y")
    state = "All systems healthy" if report.status == "healthy" else "Needs attention"
    return f"{settings.APP_NAME} daily report · {when} · {_plural(report.kpis['changes'], 'change', 'changes')} · {state}"


def context(report):
    h, s, k = report.health, report.storage, report.kpis
    start, end = timezone.localtime(report.start), timezone.localtime(report.end)
    pct = s.pct
    tiles = [
        {"label": "Changes", "value": plain_number(k["changes"]),
         "note": _plural(report.logins, "login", "logins")},
        {"label": "Companies", "value": plain_number(k["companies"]), "note": "with changes"},
        {"label": "People", "value": plain_number(k["users"]), "note": "made the changes"},
        {"label": "Uptime", "value": "—" if h.uptime_pct is None else f"{h.uptime_pct:g}%",
         "note": _plural(h.checks, "hourly check", "hourly checks")},
        {"label": "Database", "value": "—" if h.avg_db_ms is None else f"{h.avg_db_ms} ms", "note": "average response"},
        {"label": "Storage used", "value": "—" if pct is None else f"{pct:.1f}%",
         "note": f"{size(s.used)} of {size(s.limit)}"},
    ]
    total_kinds = sum(b for _l, b in s.kinds) or 0
    kinds = [{"label": label, "size": size(b), "pct": round(_pct(b, total_kinds), 1),
              "colour": KIND_COLOURS[i % len(KIND_COLOURS)]} for i, (label, b) in enumerate(s.kinds)]
    biggest = max([b for _n, b in s.companies] + [s.other_companies or 0, s.shared or 0, 1])
    companies = [{"name": n, "size": size(b), "bar": round(_pct(b, biggest), 1)} for n, b in s.companies]
    if s.other_companies:
        companies.append({"name": "Other companies", "size": size(s.other_companies),
                          "bar": round(_pct(s.other_companies, biggest), 1)})
    if s.shared:
        companies.append({"name": "Shared (rate tables, logins, readings)", "size": size(s.shared),
                          "bar": round(_pct(s.shared, biggest), 1)})
    if h.failed:
        health_note = f"{_plural(h.failed, 'check', 'checks')} failed: the database did not answer at those times."
    else:
        health_note = "Every check passed: the database answered each hour."
    if h.restores:
        health_note += f" Supabase paused the database {_plural(h.restores, 'time', 'times')}; it was restored automatically."
    level_words = {"ok": "Plenty of space", "warn": "Getting full: over 80%", "full": "Nearly full: over 90%",
                   "unknown": "Not measured yet"}
    return {
        "app": settings.APP_NAME,
        "day_label": report.day.strftime("%A, %d %B %Y").replace(" 0", " "),
        "period": f"{start:%d %b, %I %p} to {end:%d %b %Y, %I %p} IST".replace(" 0", " "),
        "healthy": report.status == "healthy",
        "salary_checks": report.salary_checks,
        "salary_note": (f"{_plural(len(report.salary_checks), 'salary row does', 'salary rows do')} not add up. "
                        "Do not pay from them until they are put right."
                        if report.salary_checks else
                        "Every salary row in every company adds up: gross, deductions, net pay and take-home."),
        "tiles": tiles,
        "sections": report.sections,
        "timeline": report.timeline,
        "more": report.more,
        "health": h,
        "health_note": health_note,
        "health_stats": [
            ("Checks", plain_number(h.checks)),
            ("Failed", plain_number(h.failed)),
            ("Uptime", "—" if h.uptime_pct is None else f"{h.uptime_pct:g}%"),
            ("Average", "—" if h.avg_db_ms is None else f"{h.avg_db_ms} ms"),
            ("Slowest", "—" if h.max_db_ms is None else f"{h.max_db_ms} ms"),
            ("Site", "—" if h.avg_app_ms is None else f"{h.avg_app_ms} ms"),
        ],
        "storage": {
            "used": size(s.used), "limit": size(s.limit), "left": size(s.left),
            "pct": None if pct is None else f"{pct:.1f}", "bar": round(_pct(s.used or 0, s.limit), 1),
            "colour": LEVEL_COLOURS[s.level], "level_words": level_words[s.level],
            "growth": None if s.growth is None else ("+" if s.growth >= 0 else "−") + size(abs(s.growth)),
            "app": size(s.app_bytes), "system": size(s.system), "kinds": kinds, "companies": companies,
        },
        "site_url": settings.SITE_URL,
        "sent_at": timezone.localtime().strftime("%d %b %Y, %I:%M %p IST").lstrip("0"),
        "developer": {"name": settings.DEVELOPER_NAME, "email": settings.DEVELOPER_EMAIL,
                      "phone": settings.DEVELOPER_PHONE},
    }


def charts(report):
    from . import charts as drawing  # matplotlib: only in the report job

    return {
        "activity": drawing.activity_png(report.changes_by_hour, report.start),
        "health": drawing.response_png(report.health.points, report.start, report.end),
    }


def compose(report, to, images=None, cc=None):
    images = images if images is not None else charts(report)
    data = context(report)
    text = render_to_string("monitoring/daily_report.txt", data)
    html = render_to_string("monitoring/daily_report.html", data)
    sender = formataddr((f"{settings.REPORT_FROM_NAME} Reports",
                         getattr(settings, "EMAIL_HOST_USER", "") or settings.DEFAULT_FROM_EMAIL))
    message = EmailMultiAlternatives(subject(report), text, sender, to, cc=list(cc or []))
    message.attach_alternative(html, "text/html")
    message.mixed_subtype = "related"  # the pictures belong to the HTML, they are not attachments to download
    for name, png in images.items():
        part = MIMEImage(png, "png")
        part.add_header("Content-ID", f"<{name}>")
        part.add_header("Content-Disposition", "inline", filename=f"{name}.png")
        message.attach(part)
    return message


def preview_html(report, images=None):
    """The HTML with the pictures inside it (data: URIs), to open in a browser."""
    images = images if images is not None else charts(report)
    html = render_to_string("monitoring/daily_report.html", context(report))
    for name, png in images.items():
        html = html.replace(f"cid:{name}", "data:image/png;base64," + base64.b64encode(png).decode())
    return html
