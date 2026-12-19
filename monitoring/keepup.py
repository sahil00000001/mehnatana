"""The hourly keep-up run (GitHub Actions, "Keep the database up").

1. Ask Supabase whether the project is paused; if it is, restore it and wait until it is healthy.
2. Ask the database a question (this is also the activity that keeps a free project awake) and read its size.
3. Ask the live site's /health/.
4. Save a health reading; while the database is down, keep readings in the state file and save them later.
5. Email the owner once when something changes (down/up, restored, storage level, token refused).
"""
import json
import logging
import urllib.error
import urllib.request
from datetime import datetime
from time import perf_counter

from django.conf import settings
from django.db import DatabaseError, connection
from django.utils import timezone

from . import alerts, probes, storage, supabase
from .models import HealthCheck
from .state import KeepUpState

log = logging.getLogger(__name__)

LEVELS = (90, 80)
HYSTERESIS = 2  # percentage points below a level before it can be warned about again


def site_check(url, timeout=20):
    """(site answered, milliseconds, database ms as measured by the live app). Answered = Django's JSON came back:
    200 ok, or 503 when only the database is down (a database problem, reported once as such, not as a site
    problem). The app's own database time is the real database speed: it runs next to the database, while this
    job runs in the United States."""
    request = urllib.request.Request(url, headers={"User-Agent": "paycore-keep-up/1"})
    started = perf_counter()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read(2000)
    except urllib.error.HTTPError as error:
        if error.code != 503:
            return False, None, None
        body = error.read(2000)
    except (urllib.error.URLError, OSError):
        return False, None, None
    try:
        answer = json.loads(body)
    except ValueError:
        return False, None, None
    if not isinstance(answer, dict) or "status" not in answer:
        return False, None, None
    app_db_ms = answer.get("db_ms") if isinstance(answer.get("db_ms"), int) else None
    return True, round((perf_counter() - started) * 1000), app_db_ms


def _level(db_bytes):
    percent = db_bytes * 100 / (settings.DB_SIZE_LIMIT_MB * 1024 * 1024)
    return next((level for level in LEVELS if percent >= level), 0), percent


def _mb(size):
    return f"{size / 1024 / 1024:,.1f} MB"


def run(state_path, now=None):
    now = now or timezone.now()
    today = timezone.localdate(now).isoformat()
    when = timezone.localtime(now).strftime("%d-%m-%Y %H:%M IST")
    state = KeepUpState.load(state_path)
    summary = {"time": when, "supabase": "not checked (no SUPABASE_ACCESS_TOKEN)", "restored": False,
               "db_up": False, "site_up": False, "alerts": [], "note": ""}

    def alert(subject, lines):
        sent = alerts.send_alert(subject, lines)
        summary["alerts"].append(subject if sent else f"{subject} (NOT SENT)")

    # 1. Supabase: paused? restore.
    event = ""
    token, ref = settings.SUPABASE_ACCESS_TOKEN, supabase.project_ref()
    if token and ref:
        try:
            status = supabase.project_status(token, ref)
            summary["supabase"] = status
            if status in supabase.PAUSED:
                log.warning("Supabase project is paused (%s): restoring", status)
                supabase.restore(token, ref)
                final = supabase.wait_until_healthy(token, ref)
                summary["supabase"] = f"{status} → {final}"
                if final == supabase.HEALTHY:
                    event = HealthCheck.Event.RESTORED
                    summary["restored"] = True
                    alert("Database was paused — restored automatically", [
                        f"Supabase had paused the database. It was restored automatically at {when}.",
                        "Nothing needs to be done. Saved data is kept when a project is paused."])
                else:
                    event = HealthCheck.Event.RESTORE_FAILED
                    alert("Database is paused — automatic restore failed", [
                        f"Supabase has paused the database and the automatic restore did not finish ({final}).",
                        "Open the Supabase dashboard, open the project and press Restore. "
                        "The job will try again in an hour."])
        except supabase.SupabaseError as error:
            summary["supabase"] = f"error: {error}"
            if error.status in (401, 403) and state.token_warned_on != today:
                state.token_warned_on = today
                alert("Supabase token no longer works", [
                    "The hourly job could not check whether the database is paused: Supabase refused the access "
                    "token (it may have expired or been deleted).",
                    "The database is still kept awake, but a pause would not be restored automatically.",
                    "Make a new token (Supabase → Account → Access Tokens) and save it in GitHub as the secret "
                    "SUPABASE_ACCESS_TOKEN."])

    # 2. Database.
    info, db_ms = {}, None
    try:
        db_ms = probes.ping()
        info = probes.sizes() or {}
        db_up = True
    except DatabaseError as error:
        db_up = False
        summary["note"] = str(error).splitlines()[0][:200]
        connection.close()
    summary["db_up"] = db_up

    # 3. Site.
    site_up, app_ms, app_db_ms = site_check(settings.SITE_URL + "/health/")
    summary["site_up"] = site_up
    if db_up and app_db_ms is not None:
        db_ms = app_db_ms

    # 4. Reading: saved now, or kept until the database answers again.
    reading = {"checked_at": now.isoformat(), "ok": db_up, "site_ok": site_up, "db_ms": db_ms, "app_ms": app_ms,
               "connections": info.get("connections"), "db_bytes": info.get("db_bytes"),
               "app_bytes": info.get("app_bytes"), "event": event, "note": summary["note"]}
    if db_up:
        try:
            for item in state.pending + [reading]:
                HealthCheck.objects.create(source=HealthCheck.Source.GITHUB,
                                           **{**item, "checked_at": datetime.fromisoformat(item["checked_at"])})
            state.pending = []
        except DatabaseError:  # e.g. the database became read-only because it is full
            log.exception("Health reading not saved; kept for the next run")
            state.pending.append(reading)
        try:
            breakdown = storage.measure()
            if breakdown:
                storage.save_snapshot(breakdown, now)
        except DatabaseError:
            log.exception("Storage breakdown not measured")
    else:
        state.pending.append(reading)

    # 5. Changes since the last run: one email each.
    if db_up is False and state.db_up is not False and event != HealthCheck.Event.RESTORE_FAILED:
        alert("Database is not answering", [
            f"At {when} the database did not answer: {summary['note'] or 'no reply'}.",
            f"Supabase status: {summary['supabase']}.",
            "The job checks again every hour and will email when it answers again."])
    elif db_up and state.db_up is False and not summary["restored"]:
        alert("Database is answering again", [f"The database answers again ({db_ms} ms at {when})."])
    if not site_up and state.site_up is not False:
        alert("Site is not answering", [
            f"At {when} {settings.SITE_URL}/health/ did not answer. The database "
            f"{'answers normally' if db_up else 'does not answer either'}.",
            "Check the latest deployment in Vercel. The job checks again every hour."])
    elif site_up and state.site_up is False:
        alert("Site is answering again", [f"{settings.SITE_URL} answers again ({app_ms} ms at {when})."])

    if info.get("db_bytes") is not None:
        level, percent = _level(info["db_bytes"])
        limit = settings.DB_SIZE_LIMIT_MB
        if level > state.storage_level:
            state.storage_level = level
            alert(f"Database storage passed {level}%", [
                f"The database uses {_mb(info['db_bytes'])} of the {limit} MB limit ({percent:.1f}%).",
                "At the limit Supabase makes the database read-only and nothing new can be saved.",
                "Free space (remove unused demo or test companies) or move to a paid Supabase plan."])
        elif state.storage_level and percent < state.storage_level - HYSTERESIS:
            state.storage_level = level
        summary["storage"] = f"{_mb(info['db_bytes'])} of {limit} MB ({percent:.1f}%)"

    state.db_up, state.site_up = db_up, site_up
    state.save(state_path)
    summary.update(db_ms=db_ms, app_ms=app_ms, pending=len(state.pending))
    return summary
