"""The few Supabase Management API calls the keep-up job needs: is the project paused, restore it.

https://api.supabase.com/v1 with a personal access token (SUPABASE_ACCESS_TOKEN, a GitHub secret).
The token is only ever sent in the Authorization header; it is never logged or put in an error message.
"""
import json
import re
import time
import urllib.error
import urllib.request

from django.conf import settings

API = "https://api.supabase.com/v1"
HEALTHY = "ACTIVE_HEALTHY"
PAUSED = {"INACTIVE"}
GAVE_UP = {"RESTORE_FAILED", "INIT_FAILED", "REMOVED", "PAUSE_FAILED"}


class SupabaseError(Exception):
    def __init__(self, message, status=None):
        super().__init__(message)
        self.status = status


def project_ref():
    """SUPABASE_PROJECT_REF, else the <ref> of the Session pooler user name postgres.<ref>."""
    if settings.SUPABASE_PROJECT_REF:
        return settings.SUPABASE_PROJECT_REF
    match = re.fullmatch(r"postgres\.([a-z0-9]+)", settings.DATABASES["default"].get("USER") or "")
    return match.group(1) if match else None


def _call(method, path, token):
    request = urllib.request.Request(
        API + path, method=method, data=b"" if method == "POST" else None,
        headers={"Authorization": f"Bearer {token}", "Accept": "application/json", "User-Agent": "paycore-keep-up/1"})
    try:
        with urllib.request.urlopen(request, timeout=30) as response:
            body = response.read()
    except urllib.error.HTTPError as error:
        raise SupabaseError(f"Supabase API {method} {path}: HTTP {error.code}", error.code) from None
    except (urllib.error.URLError, OSError) as error:
        raise SupabaseError(f"Supabase API {method} {path}: {error}") from None
    try:
        return json.loads(body) if body else {}
    except ValueError:
        raise SupabaseError(f"Supabase API {method} {path}: not JSON") from None


def project_status(token, ref):
    return _call("GET", f"/projects/{ref}", token).get("status", "UNKNOWN")


def restore(token, ref):
    _call("POST", f"/projects/{ref}/restore", token)


def wait_until_healthy(token, ref, timeout=900, every=30):
    """Ask every `every` seconds until the project is healthy, has failed, or `timeout` seconds have passed."""
    deadline = time.monotonic() + timeout
    while True:
        status = project_status(token, ref)
        if status == HEALTHY or status in GAVE_UP or time.monotonic() >= deadline:
            return status
        time.sleep(every)
