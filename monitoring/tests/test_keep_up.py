"""The hourly keep-up job: Supabase pause/restore, database and site checks, alerts once per change."""
import os
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.core import mail
from django.db import OperationalError
from django.test import TestCase, override_settings

from monitoring import keepup, supabase
from monitoring.models import HealthCheck
from monitoring.state import KeepUpState

T0 = datetime(2026, 12, 18, 5, 17, tzinfo=dt_timezone.utc)
MB = 1024 * 1024


def subjects():
    return [m.subject for m in mail.outbox]


@override_settings(SUPABASE_ACCESS_TOKEN="test-token", SUPABASE_PROJECT_REF="testref",
                   ALERT_EMAIL_TO=["owner@example.com"], SITE_URL="https://example.test", DB_SIZE_LIMIT_MB=500)
class KeepUpTest(TestCase):
    def setUp(self):
        folder = tempfile.mkdtemp()
        self.state = os.path.join(folder, "state.json")
        self.patches = [
            mock.patch("monitoring.supabase.project_status", return_value="ACTIVE_HEALTHY"),
            mock.patch("monitoring.supabase.restore"),
            mock.patch("monitoring.supabase.wait_until_healthy", return_value="ACTIVE_HEALTHY"),
            mock.patch("monitoring.keepup.site_check", return_value=(True, 180, 9)),
            mock.patch("monitoring.probes.sizes", return_value={"db_bytes": 60 * MB, "app_bytes": 40 * MB,
                                                                "connections": 7}),
        ]
        self.status, self.restore, self.wait, self.site, self.sizes = [p.start() for p in self.patches]
        for p in self.patches:
            self.addCleanup(p.stop)

    def run_at(self, when=T0):
        return keepup.run(self.state, now=when)

    def test_healthy_database_saves_one_reading_and_sends_nothing(self):
        summary = self.run_at()
        self.assertTrue(summary["db_up"])
        reading = HealthCheck.objects.get()
        self.assertEqual((reading.source, reading.ok, reading.site_ok, reading.app_ms, reading.connections),
                         ("github", True, True, 180, 7))
        self.assertEqual(reading.db_bytes, 60 * MB)
        self.assertEqual(mail.outbox, [])

    def test_database_time_is_the_one_the_live_app_measures_next_to_the_database(self):
        self.run_at()
        self.assertEqual(HealthCheck.objects.get().db_ms, 9)

    def test_database_time_falls_back_to_the_job_s_own_ping_when_the_site_is_down(self):
        self.site.return_value = (False, None, None)
        with mock.patch("monitoring.probes.ping", return_value=140):
            self.run_at()
        self.assertEqual(HealthCheck.objects.get().db_ms, 140)

    def test_paused_project_is_restored_and_the_owner_told(self):
        self.status.return_value = "INACTIVE"
        with self.assertLogs("monitoring.keepup", "WARNING"):
            summary = self.run_at()
        self.restore.assert_called_once_with("test-token", "testref")
        self.assertTrue(summary["restored"])
        self.assertEqual(subjects(), ["[PayCore] Database was paused — restored automatically"])
        self.assertEqual(HealthCheck.objects.get().event, "restored")

    def test_failed_restore_is_reported(self):
        self.status.return_value = "INACTIVE"
        self.wait.return_value = "RESTORE_FAILED"
        with mock.patch("monitoring.probes.ping", side_effect=OperationalError("tenant/user not found")), \
                self.assertLogs("monitoring.keepup", "WARNING"):
            self.run_at()
        self.assertIn("[PayCore] Database is paused — automatic restore failed", subjects())

    @override_settings(SUPABASE_ACCESS_TOKEN="")
    def test_without_a_token_supabase_is_not_asked(self):
        summary = self.run_at()
        self.status.assert_not_called()
        self.assertTrue(summary["db_up"])

    def test_refused_token_is_reported_once_a_day(self):
        self.status.side_effect = supabase.SupabaseError("HTTP 401", 401)
        self.run_at()
        self.run_at(T0 + timedelta(hours=1))
        self.assertEqual(subjects(), ["[PayCore] Supabase token no longer works"])
        self.run_at(T0 + timedelta(days=1))
        self.assertEqual(len(mail.outbox), 2)

    def test_outage_gives_one_email_down_and_one_up_and_keeps_the_missed_readings(self):
        self.run_at(T0 - timedelta(hours=1))  # up: the starting point
        HealthCheck.objects.all().delete()
        with mock.patch("monitoring.probes.ping", side_effect=OperationalError("tenant/user not found")):
            for hour in range(3):
                self.run_at(T0 + timedelta(hours=hour))
        self.assertEqual(subjects(), ["[PayCore] Database is not answering"])
        self.assertEqual(len(KeepUpState.load(self.state).pending), 3)
        self.assertFalse(HealthCheck.objects.exists())

        self.run_at(T0 + timedelta(hours=3))
        self.assertEqual(subjects(), ["[PayCore] Database is not answering", "[PayCore] Database is answering again"])
        failed = HealthCheck.objects.filter(ok=False).order_by("checked_at")
        self.assertEqual([r.checked_at for r in failed], [T0, T0 + timedelta(hours=1), T0 + timedelta(hours=2)])
        self.assertEqual(KeepUpState.load(self.state).pending, [])

    def test_first_run_with_the_database_down_still_alerts(self):
        with mock.patch("monitoring.probes.ping", side_effect=OperationalError("down")):
            self.run_at()
        self.assertEqual(subjects(), ["[PayCore] Database is not answering"])

    def test_site_down_is_reported_once(self):
        self.run_at(T0 - timedelta(hours=1))
        self.site.return_value = (False, None, None)
        self.run_at()
        self.run_at(T0 + timedelta(hours=1))
        self.assertEqual(subjects(), ["[PayCore] Site is not answering"])
        self.site.return_value = (True, 200, 8)
        self.run_at(T0 + timedelta(hours=2))
        self.assertEqual(subjects()[-1], "[PayCore] Site is answering again")

    def test_storage_warnings_at_80_and_90_percent_once_each(self):
        for megabytes, hour in ((410, 0), (460, 1), (470, 2)):
            self.sizes.return_value = {"db_bytes": megabytes * MB, "app_bytes": 1, "connections": 1}
            self.run_at(T0 + timedelta(hours=hour))
        self.assertEqual(subjects(), ["[PayCore] Database storage passed 80%", "[PayCore] Database storage passed 90%"])

    def test_storage_hovering_at_80_percent_warns_once(self):
        for megabytes, hour in ((400, 0), (399, 1), (401, 2), (398, 3)):
            self.sizes.return_value = {"db_bytes": megabytes * MB, "app_bytes": 1, "connections": 1}
            self.run_at(T0 + timedelta(hours=hour))
        self.assertEqual(subjects(), ["[PayCore] Database storage passed 80%"])

    @override_settings(ALERT_EMAIL_TO=[])
    def test_no_recipients_means_no_email_and_no_crash(self):
        with mock.patch("monitoring.probes.ping", side_effect=OperationalError("down")), \
                self.assertLogs("monitoring.alerts", "WARNING"):
            self.run_at()
        self.assertEqual(mail.outbox, [])


class StateFileTest(TestCase):
    def test_missing_or_broken_file_gives_a_fresh_state(self):
        folder = tempfile.mkdtemp()
        self.assertIsNone(KeepUpState.load(os.path.join(folder, "missing.json")).db_up)
        broken = os.path.join(folder, "broken.json")
        with open(broken, "w") as f:
            f.write("{not json")
        self.assertIsNone(KeepUpState.load(broken).db_up)
