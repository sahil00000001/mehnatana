"""When the database cannot be reached: one retry on connect, then a calm 503 page instead of the 500 page."""
from unittest import mock

import psycopg
from django.db import OperationalError
from django.db.backends.postgresql import base as pg_base
from django.http import HttpResponse
from django.test import Client, SimpleTestCase, override_settings
from django.urls import path

from core.db_backend import base as retry_base


def _database_down(request):
    raise OperationalError('connection failed: FATAL: (ENOTFOUND) tenant/user postgres.x not found')


def _other_error(request):
    raise ValueError("not a database problem")


def _fine(request):
    return HttpResponse("fine")


urlpatterns = [
    path("down/", _database_down),
    path("other/", _other_error),
    path("fine/", _fine),
]
handler500 = "core.views.server_error"


class RetryConnectTest(SimpleTestCase):
    def wrapper(self):
        return retry_base.DatabaseWrapper.__new__(retry_base.DatabaseWrapper)

    def test_a_failed_connect_is_tried_once_more(self):
        connection = object()
        with mock.patch.object(pg_base.DatabaseWrapper, "get_new_connection",
                               side_effect=[psycopg.OperationalError("blip"), connection]) as parent, \
                mock.patch.object(retry_base, "RETRY_DELAY", 0), self.assertLogs("core.db_backend.base", "WARNING"):
            self.assertIs(self.wrapper().get_new_connection({}), connection)
        self.assertEqual(parent.call_count, 2)

    def test_two_failures_give_up(self):
        with mock.patch.object(pg_base.DatabaseWrapper, "get_new_connection",
                               side_effect=psycopg.OperationalError("paused")) as parent, \
                mock.patch.object(retry_base, "RETRY_DELAY", 0), self.assertLogs("core.db_backend.base", "WARNING"):
            with self.assertRaises(psycopg.OperationalError):
                self.wrapper().get_new_connection({})
        self.assertEqual(parent.call_count, 2)


@override_settings(ROOT_URLCONF="core.test_db_errors")
class DatabaseDownPageTest(SimpleTestCase):
    def setUp(self):
        self.browser = Client(raise_request_exception=False)

    def test_database_error_shows_the_503_page(self):
        with self.assertLogs("django.request", "ERROR"):
            response = self.browser.get("/down/")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response["Retry-After"], "60")
        self.assertContains(response, "We can't reach the database right now", status_code=503)
        self.assertContains(response, "Nothing you saved has been lost", status_code=503)

    def test_other_errors_keep_the_500_page(self):
        with self.assertLogs("django.request", "ERROR"):
            response = self.browser.get("/other/")
        self.assertEqual(response.status_code, 500)
        self.assertContains(response, "Something went wrong", status_code=500)
