import logging
from datetime import timedelta

from django.contrib.auth.decorators import login_required

from django.db import DatabaseError
from django.http import JsonResponse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_safe

from core.tenancy import page

from . import probes
from .models import HealthCheck

log = logging.getLogger(__name__)

SAVE_EVERY = timedelta(minutes=10)


def _source(request):
    agent = request.META.get("HTTP_USER_AGENT", "")
    if agent.startswith("paycore-keep-up"):
        return None  # the hourly job saves its own, fuller reading
    if agent.startswith("vercel-cron"):
        return HealthCheck.Source.VERCEL
    return HealthCheck.Source.WEB


def _save_reading(source, db_ms):
    """At most one reading per source every 10 minutes, so visitors cannot flood the table."""
    try:
        if not HealthCheck.objects.filter(source=source, checked_at__gte=timezone.now() - SAVE_EVERY).exists():
            HealthCheck.objects.create(source=source, ok=True, db_ms=db_ms)
    except DatabaseError:
        log.warning("Health reading not saved", exc_info=True)


@require_safe
def health(request):
    """Public. Says only whether the database answers and how fast: nothing else is shown."""
    try:
        db_ms = probes.ping()
    except DatabaseError:
        log.error("Health check: the database did not answer", exc_info=True)
        response = JsonResponse({"status": "down"}, status=503)
    else:
        source = _source(request)
        if source:
            _save_reading(source, db_ms)
        response = JsonResponse({"status": "ok", "db_ms": db_ms})
    response["Cache-Control"] = "no-store"
    return response


def _history_chart(points, width=960, height=240, left=64, bottom=28, top=12, right=16):
    """Storage used per day as an inline SVG line (no JavaScript): points, grid lines and labels in MB."""
    if len(points) < 2:
        return None
    values = [b / 1024 / 1024 for _d, b in points]
    high = max(values) * 1.15 or 1
    step = (width - left - right) / (len(points) - 1)
    plot_h = height - top - bottom

    def y(mb):
        return round(top + plot_h - mb / high * plot_h, 1)

    dots = [{"x": round(left + i * step, 1), "y": y(mb), "label": f"{day:%d %b}: {mb:,.1f} MB"}
            for i, ((day, _b), mb) in enumerate(zip(points, values))]
    grid = [{"y": y(high * f / 4), "label": f"{high * f / 4:,.1f} MB"} for f in range(5)]
    last = len(points) - 1
    ticks = [{"x": dots[i]["x"], "label": f"{points[i][0]:%d %b}",
              "anchor": "start" if i == 0 else "end" if i == last else "middle"}
             for i in sorted({0, len(points) // 2, last})]
    return {"width": width, "height": height, "left": left, "right": width - right, "bottom": height - bottom,
            "line": " ".join(f"{d['x']},{d['y']}" for d in dots), "dots": dots, "grid": grid, "ticks": ticks,
            "first": f"{values[0]:,.1f} MB", "last": f"{values[-1]:,.1f} MB"}


@login_required
def system(request):
    from . import overview

    return page(request, "monitoring/system.html", _("System health and storage"),
                _("Where the database space goes, by company and by kind of data, and how the database answered."),
                overview=overview.build(getattr(request, "company", None)), table=overview.company_table(),
                chart=_history_chart(overview.history()))
