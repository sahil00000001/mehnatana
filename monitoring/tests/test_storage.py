"""Where the database storage goes: by kind of data and by company (saved once a day, refreshed every hour)."""
import os
import tempfile
from datetime import datetime, timedelta, timezone as dt_timezone
from unittest import mock

from django.test import TestCase, override_settings

from monitoring import keepup, storage
from monitoring.models import StorageSnapshot

T0 = datetime(2026, 12, 18, 5, 17, tzinfo=dt_timezone.utc)  # 10:47 IST


class SplitTest(TestCase):
    def test_a_table_is_shared_out_by_each_company_s_share_of_its_rows(self):
        self.assertEqual(storage.split_by_company(1000, {1: 30, 2: 10, None: 10}), {1: 600, 2: 200, None: 200})

    def test_an_empty_table_gives_nothing_to_anyone(self):
        self.assertEqual(storage.split_by_company(8192, {}), {})
        self.assertEqual(storage.split_by_company(8192, {1: 0}), {1: 0})


class KindTest(TestCase):
    def test_tables_are_grouped_into_kinds_people_understand(self):
        self.assertEqual(storage.kind_of("mtn_stored_file"), "files")
        self.assertEqual(storage.kind_of("mtn_audit_log"), "audit")
        self.assertEqual(storage.kind_of("mtn_payroll_line"), "salary")
        self.assertEqual(storage.kind_of("mtn_employee"), "staff")
        self.assertEqual(storage.kind_of("mtn_advance"), "money")
        self.assertEqual(storage.kind_of("django_session"), "settings")
        self.assertEqual(storage.kind_of("not_a_table_we_know"), "settings")

    def test_every_kind_has_a_label(self):
        self.assertEqual([k for k, _label in storage.KINDS], ["files", "salary", "staff", "money", "audit", "settings"])


class SnapshotTest(TestCase):
    def test_not_measured_without_postgresql(self):
        self.assertIsNone(storage.measure())

    def test_one_snapshot_per_india_day(self):
        storage.save_snapshot({"db_bytes": 1}, T0)
        storage.save_snapshot({"db_bytes": 2}, T0 + timedelta(hours=1))
        snapshot = StorageSnapshot.objects.get()
        self.assertEqual(snapshot.data["db_bytes"], 2)
        self.assertEqual(str(snapshot.day), "2026-12-18")
        storage.save_snapshot({"db_bytes": 3}, T0 + timedelta(days=1))
        self.assertEqual(StorageSnapshot.objects.count(), 2)

    @override_settings(SUPABASE_ACCESS_TOKEN="", ALERT_EMAIL_TO=[])
    def test_the_hourly_job_saves_the_breakdown(self):
        state = os.path.join(tempfile.mkdtemp(), "state.json")
        with mock.patch("monitoring.keepup.site_check", return_value=(True, 150, 8)), \
                mock.patch("monitoring.storage.measure", return_value={"db_bytes": 5, "companies": []}):
            keepup.run(state, now=T0)
        self.assertEqual(StorageSnapshot.objects.get().data["db_bytes"], 5)

    @override_settings(SUPABASE_ACCESS_TOKEN="", ALERT_EMAIL_TO=[])
    def test_a_failed_measurement_does_not_stop_the_hourly_job(self):
        from django.db import ProgrammingError

        state = os.path.join(tempfile.mkdtemp(), "state.json")
        with mock.patch("monitoring.keepup.site_check", return_value=(True, 150, 8)), \
                mock.patch("monitoring.storage.measure", side_effect=ProgrammingError("bad sql")), \
                self.assertLogs("monitoring.keepup", "ERROR"):
            summary = keepup.run(state, now=T0)
        self.assertTrue(summary["db_up"])
