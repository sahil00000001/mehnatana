"""The ESI upload file follows the ESIC portal's rules (Monthly Contribution Excel template)."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.urls import reverse
from openpyxl import load_workbook

from core.testing import NOV, DemoTestCase
from payroll import service

from .views import _esi_name

DEC = date(2026, 12, 1)


def rows_of(response):
    ws = load_workbook(BytesIO(response.content)).worksheets[0]
    return {r[0]: list(r) for r in ws.iter_rows(min_row=2, values_only=True) if r[0]}


class EsiFileRulesTest(DemoTestCase):
    def setUp(self):
        super().setUp()
        e2, e5 = self.employee("E002"), self.employee("E005")
        e2.status, e2.date_of_leaving, e2.leaving_reason = "RELIEVED", date(2026, 11, 15), "Resigned"
        e2.save()
        e5.status, e5.date_of_leaving, e5.leaving_reason = "RELIEVED", date(2026, 11, 30), "Retired"
        e5.save()
        run = self.run_for()
        rows = {l.employee_id: service.RowInput.from_line(l) for l in run.lines.all()}
        rows[e2.pk] = service.RowInput(present=D("12.5"), week_off_holiday=D(2), lop=D("15.5"))  # 14.5 paid days
        rows[e5.pk] = service.RowInput(lop=D(30))  # not paid at all in the month he left
        service.save_inputs(self.srks, NOV, rows, self.user)
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()

    def test_month_of_leaving(self):
        rows = rows_of(self.client.get(reverse("reports:esi_file", args=[NOV])))
        # Paid for part of the month: days rounded up, reason 0, no last working day (ESIC rule 6).
        self.assertEqual(rows["1234567802"][1:], ["Sunita Devi", "15", rows["1234567802"][3], "0", None])
        # Left with 0 days: the reason (3 = retired) and the last working day, dd/mm/yyyy (ESIC rules 4, 5, 8).
        self.assertEqual(rows["1234567805"][2:], ["0", "0", "3", "30/11/2026"])
        self.assertTrue(all(isinstance(v, str) for v in rows["1234567801"][:5]))  # every column is text

    def test_next_month_lists_who_left_with_zero_days(self):
        ctx = service.RunContext(self.srks, DEC)
        rows = {e.pk: service.RowInput(present=D(27), week_off_holiday=D(4)) for e in ctx.employees}
        with self.today_is(date(2027, 1, 5)):
            service.finalise(service.save_inputs(self.srks, DEC, rows, self.user), self.user)
        rows = rows_of(self.client.get(reverse("reports:esi_file", args=[DEC])))
        self.assertEqual(rows["1234567802"][1:], ["Sunita Devi", "0", "0", "2", "15/11/2026"])
        self.assertNotIn("1234567805", rows)  # already reported with 0 days in November
        self.assertEqual(rows["1234567801"][4], "0")

    def test_names_only_letters_and_spaces(self):
        self.assertEqual(_esi_name("Mohd. Arif"), "Mohd Arif")
        self.assertEqual(_esi_name("K.  S. Rao-Iyer"), "K S Rao Iyer")
