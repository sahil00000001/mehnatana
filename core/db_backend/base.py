"""Django's PostgreSQL engine, with one retry when opening a connection fails.

A short network or pooler blip then costs half a second instead of an error page. A database that is really down
(paused, wrong password) still fails within about a second, and the 503 page is shown (core.views.server_error).
"""
import logging
import time

from django.db.backends.postgresql import base as postgresql

log = logging.getLogger(__name__)

RETRY_DELAY = 0.5  # seconds


class DatabaseWrapper(postgresql.DatabaseWrapper):
    def get_new_connection(self, conn_params):
        try:
            return super().get_new_connection(conn_params)
        except self.Database.OperationalError as first:
            log.warning("Database connection failed, trying once more: %s", first)
            time.sleep(RETRY_DELAY)
            return super().get_new_connection(conn_params)
