from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.urls import reverse
from openpyxl import load_workbook

from core.testing import DemoTestCase


class AttendanceReportTest(DemoTestCase):
    url = reverse("reports:attendance_history")

    def test_any_months_for_everyone(self):
        page = self.client.get(self.url + "?from=2026-01&to=2026-12")
        self.assertContains(page, "January 2026 to December 2026")
        self.assertContains(page, "Not finalised yet")
        rows = {r["emp"].emp_code: r for r in page.context["rows"]}
        self.assertEqual((rows["E002"]["present"], rows["E002"]["paid_leave"], rows["E002"]["lop"]),
                         (D(22), D(1), D(3)))
        self.assertEqual(page.context["totals"]["month_count"], 7)

    def test_one_person_month_by_month(self):
        emp = self.employee("E002")
        page = self.client.get(self.url + f"?from=2026-11&to=2026-11&employee={emp.pk}")
        self.assertContains(page, "November 2026 — Sunita Devi")
        self.assertEqual(len(page.context["rows"]), 1)

    def test_staff_who_left(self):
        emp = self.employee("E005")
        emp.status, emp.date_of_leaving, emp.leaving_reason = "RELIEVED", date(2026, 11, 30), "Retired"
        emp.save()
        with self.today_is(date(2026, 12, 5)):
            left = self.client.get(self.url + "?from=2026-11&to=2026-11&staff=left")
            working = self.client.get(self.url + "?from=2026-11&to=2026-11&staff=working")
        self.assertEqual([r["emp"].emp_code for r in left.context["rows"]], ["E005"])
        self.assertNotIn("E005", [r["emp"].emp_code for r in working.context["rows"]])

    def test_excel(self):
        response = self.client.get(self.url + "?from=2026-10&to=2026-12&format=xlsx")
        wb = load_workbook(BytesIO(response.content))
        self.assertEqual(wb.sheetnames[1:], ["Month by month", "Present by month", "Absent by month",
                                             "Leave by month"])
        self.assertIn("Absent (LOP)", [c.value for c in wb.worksheets[0][1]])


class EmployeeHistoryTest(DemoTestCase):
    def test_history_of_a_former_employee(self):
        emp = self.employee("E005")
        emp.status, emp.date_of_leaving, emp.leaving_reason = "RELIEVED", date(2026, 11, 30), "Retired"
        emp.save()
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        url = reverse("reports:employee_history", args=[emp.pk])
        page = self.client.get(url + "?year=2026")
        self.assertContains(page, "Attendance and leave — Gopal Rao")
        self.assertContains(page, "left 30-11-2026 (Retired)")
        self.assertEqual(page.context["years"][0], 2026)
        self.assertEqual(page.context["leave"].earned, D(1))  # 26 days present
        self.assertEqual(page.context["totals"]["present"], D(26))
        detail = self.client.get(reverse("employees:detail", args=[emp.pk]))
        self.assertContains(detail, url)
        response = self.client.get(url + "?format=xlsx")
        wb = load_workbook(BytesIO(response.content))
        self.assertEqual(wb.sheetnames[1:], ["By year", "Leave entries", "Person"])
        self.assertEqual(wb.worksheets[0]["A2"].value, "Nov-2026")
