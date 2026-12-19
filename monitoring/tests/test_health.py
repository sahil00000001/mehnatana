"""The public health page: GET /health/ (README_RUN.md, "Keeping the database up")."""
from datetime import timedelta
from unittest import mock

from django.db import OperationalError
from django.test import TestCase
from django.utils import timezone

from monitoring.models import HealthCheck


class HealthPageTest(TestCase):
    url = "/health/"

    def test_answers_ok_with_database_time_without_login(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertIsInstance(response.json()["db_ms"], int)
        self.assertEqual(response["Cache-Control"], "no-store")

    def test_saves_at_most_one_web_reading_every_ten_minutes(self):
        self.client.get(self.url)
        self.client.get(self.url)
        self.assertEqual(HealthCheck.objects.filter(source="web").count(), 1)

    def test_saves_again_after_ten_minutes(self):
        self.client.get(self.url)
        HealthCheck.objects.update(checked_at=timezone.now() - timedelta(minutes=11))
        self.client.get(self.url)
        self.assertEqual(HealthCheck.objects.filter(source="web").count(), 2)

    def test_vercel_cron_reading_is_saved_even_right_after_a_web_reading(self):
        self.client.get(self.url)
        self.client.get(self.url, HTTP_USER_AGENT="vercel-cron/1.0")
        self.assertEqual(HealthCheck.objects.filter(source="vercel").count(), 1)

    def test_keep_up_job_visit_saves_nothing(self):
        self.client.get(self.url, HTTP_USER_AGENT="paycore-keep-up/1")
        self.assertFalse(HealthCheck.objects.exists())

    def test_database_down_answers_503(self):
        with mock.patch("monitoring.probes.ping", side_effect=OperationalError("tenant/user not found")), \
                self.assertLogs("monitoring.views", "ERROR"), self.assertLogs("django.request", "ERROR"):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "down"})

    def test_failure_to_save_a_reading_does_not_change_the_answer(self):
        with mock.patch("monitoring.models.HealthCheck.objects.create", side_effect=OperationalError("read-only")), \
                self.assertLogs("monitoring.views", "WARNING"):
            response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)

    def test_post_is_refused(self):
        with self.assertLogs("django.request", "WARNING"):
            self.assertEqual(self.client.post(self.url).status_code, 405)
