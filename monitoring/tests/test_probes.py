"""Database probes used by the health page, the hourly keep-up job and the daily report."""
from django.test import TestCase

from monitoring import probes
from monitoring.models import HealthCheck


class ProbesOnSqliteTest(TestCase):
    def test_ping_returns_milliseconds(self):
        ms = probes.ping()
        self.assertIsInstance(ms, int)
        self.assertGreaterEqual(ms, 0)

    def test_sizes_not_available_without_postgresql(self):
        self.assertIsNone(probes.sizes())

    def test_largest_tables_empty_without_postgresql(self):
        self.assertEqual(probes.largest_tables(), [])

    def test_health_check_table_follows_the_mtn_prefix(self):
        self.assertEqual(HealthCheck._meta.db_table, "mtn_health_check")
