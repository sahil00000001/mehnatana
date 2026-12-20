"""The System overview at the top of Home, the System health & storage page, and the developer credit."""
from datetime import timedelta
from unittest import mock

from django.test import override_settings
from django.utils import timezone

from core.testing import DemoTestCase
from monitoring import overview, storage
from monitoring.models import HealthCheck

MB = 1024 * 1024


def breakdown(companies, db_mb=14):
    return {"db_bytes": db_mb * MB, "app_bytes": 2 * MB, "other_bytes": (db_mb - 2) * MB,
            "kinds": [{"key": k, "label": label, "bytes": 100_000 * (i + 1)} for i, (k, label) in enumerate(storage.KINDS)],
            "companies": companies, "shared_bytes": 300_000, "shared_by_kind": {}}


@override_settings(DEVELOPER_NAME="Sahil", DEVELOPER_EMAIL="dev@example.com", DEVELOPER_PHONE="+91 90000 00000",
                   DB_SIZE_LIMIT_MB=500)
class OverviewTest(DemoTestCase):
    def snapshot(self, db_mb=14):
        companies = [
            {"id": self.srks.pk, "code": "SRKS", "name": self.srks.trade_name, "made_up": True, "bytes": 900_000,
             "files_bytes": 0, "by_kind": {"salary": 500_000, "staff": 400_000}},
            {"id": self.anps.pk, "code": "ANPS", "name": self.anps.trade_name, "made_up": True, "bytes": 400_000,
             "files_bytes": 0, "by_kind": {"salary": 300_000, "staff": 100_000}},
        ]
        storage.save_snapshot(breakdown(companies, db_mb))

    def test_home_shows_the_system_overview(self):
        self.snapshot()
        response = self.client.get("/")
        self.assertContains(response, "System overview")
        self.assertContains(response, "486 MB")  # left of 500 MB
        self.assertContains(response, self.anps.trade_name)
        self.assertContains(response, "(open now)")

    def test_home_without_measurements_has_no_overview(self):
        self.assertNotContains(self.client.get("/"), "System overview")

    def test_a_broken_overview_never_breaks_home(self):
        self.snapshot()
        with mock.patch("monitoring.overview.build", side_effect=RuntimeError("boom")), \
                self.assertLogs("monitoring.templatetags.monitoring_tags", "ERROR"):
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, "System overview")

    def test_storage_levels(self):
        self.snapshot(db_mb=410)
        self.assertEqual(overview.build()["storage"]["level"], "warn")
        self.snapshot(db_mb=460)
        self.assertEqual(overview.build()["storage"]["level"], "full")
        self.snapshot(db_mb=100)
        self.assertEqual(overview.build()["storage"]["level"], "ok")

    def test_last_24_hours_as_hourly_blocks(self):
        self.snapshot()
        # half past the hour: run in the first 5 minutes of an hour, "5 minutes ago" was in the hour before
        now = timezone.now().replace(minute=30, second=0, microsecond=0)
        HealthCheck.objects.create(source="github", ok=True, db_ms=9, checked_at=now - timedelta(minutes=5))
        HealthCheck.objects.create(source="github", ok=False, checked_at=now - timedelta(hours=3, minutes=5))
        with mock.patch("django.utils.timezone.now", return_value=now):
            health = overview.build()["health"]
        self.assertEqual(len(health["hours"]), 24)
        self.assertEqual(health["hours"][-1]["state"], "ok")
        self.assertEqual(health["hours"][-4]["state"], "failed")
        self.assertEqual(health["hours"][0]["state"], "none")
        self.assertEqual(health["status"], "warn")
        self.assertEqual(health["db_ms"], 9)

    def test_system_page_needs_the_login(self):
        self.client.logout()
        self.assertEqual(self.client.get("/system/").status_code, 302)

    def test_system_page_lists_each_company_s_storage(self):
        self.snapshot()
        response = self.client.get("/system/")
        self.assertContains(response, "System health and storage")
        self.assertContains(response, self.srks.trade_name)
        self.assertContains(response, "879 KB")  # 900,000 bytes

    def test_every_page_credits_the_developer(self):
        response = self.client.get("/")
        self.assertContains(response, "Developed by <strong>Sahil</strong>")
        self.assertContains(response, 'href="mailto:dev@example.com"')
        self.assertContains(response, 'href="tel:+919000000000"')
