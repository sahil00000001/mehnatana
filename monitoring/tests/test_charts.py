"""The two report charts are PNG pictures (email apps do not run scripts or show SVG)."""
from datetime import datetime, timedelta, timezone as dt_timezone

from django.test import SimpleTestCase

from monitoring import charts

START = datetime(2026, 12, 17, 16, 30, tzinfo=dt_timezone.utc)
END = START + timedelta(days=1)
PNG = b"\x89PNG"


class ChartsTest(SimpleTestCase):
    def test_activity_chart_is_a_png(self):
        hours = [0] * 24
        hours[14] = 9
        hours[15] = 3
        self.assertTrue(charts.activity_png(hours, START).startswith(PNG))

    def test_response_chart_with_a_failed_check_is_a_png(self):
        points = [(START + timedelta(hours=h), None if h == 5 else 8 + h % 4, h != 5) for h in range(1, 24)]
        self.assertTrue(charts.response_png(points, START, END).startswith(PNG))

    def test_response_chart_without_readings_is_still_a_png(self):
        self.assertTrue(charts.response_png([], START, END).startswith(PNG))
