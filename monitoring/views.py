import logging
from datetime import timedelta

from django.db import DatabaseError
from django.http import JsonResponse
from django.utils import timezone
from django.views.decorators.http import require_safe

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
