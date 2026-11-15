"""Date of leaving: an option on every employee (active or inactive), on the page and in the Excel list."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from core.testing import DemoTestCase
from payroll import service

from .models import Employee


class DateOfLeavingPageTest(DemoTestCase):
    def post(self, emp, **fields):
        data = {"date_of_leaving": "2026-11-25", "leaving_reason": "Retired", "resignation_date": "",
                "exit_remarks": ""}
        data.update(fields)
        return self.client.post(reverse("employees:relieve", args=[emp.pk]), data)

    def test_every_employee_has_the_option(self):
        active = self.employee("E002")
        inactive = self.employee("E003")
        inactive.status, inactive.inactive_from = Employee.Status.INACTIVE, date(2026, 12, 1)
        inactive.save()
        for emp in (active, inactive):
            page = self.client.get(reverse("employees:detail", args=[emp.pk]))
            self.assertContains(page, "Set date of leaving")
            self.assertContains(page, reverse("employees:relieve", args=[emp.pk]))

    def test_an_inactive_person_can_be_given_a_date_of_leaving(self):
        emp = self.employee("E003")
        emp.status, emp.inactive_from = Employee.Status.INACTIVE, date(2026, 12, 1)
        emp.save()
        response = self.post(emp, date_of_leaving="2026-12-05")
        self.assertContains(response, "is inactive from December 2026")
        self.post(emp, date_of_leaving="2026-11-20")
        emp.refresh_from_db()
        self.assertEqual((emp.status, emp.date_of_leaving), ("RELIEVED", date(2026, 11, 20)))

    def test_set_then_change_the_date(self):
        emp = self.employee("E005")
        self.post(emp)
        page = self.client.get(reverse("employees:detail", args=[emp.pk]))
        self.assertContains(page, "Change date of leaving")
        self.assertContains(page, "25-11-2026")
        self.assertContains(page, "Remove date of leaving")
        response = self.post(emp, date_of_leaving="2026-11-28")
        self.assertRedirects(response, reverse("employees:detail", args=[emp.pk]), fetch_redirect_response=False)
        emp.refresh_from_db()
        self.assertEqual(emp.date_of_leaving, date(2026, 11, 28))
        # November has 30 days written for everyone, so the draft asks for the days to be corrected.
        follow = self.client.get(reverse("employees:detail", args=[emp.pk]))
        self.assertContains(follow, "last working day 28-11-2026")

    def test_a_finalised_month_blocks_moving_the_date_later(self):
        emp = self.employee("E005")
        self.post(emp, date_of_leaving="2026-11-20")
        line = self.run_for().lines.get(employee=emp)
        rows = {l.employee_id: service.RowInput.from_line(l) for l in self.run_for().lines.all()}
        rows[emp.pk] = service.RowInput(present=D(16), week_off_holiday=D(4))
        service.save_inputs(self.srks, line.run.month, rows, self.user)
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        response = self.post(emp, date_of_leaving="2026-12-10")
        self.assertContains(response, "November 2026 is finalised with the old date of leaving (20-11-2026)")
        emp.refresh_from_db()
        self.assertEqual(emp.date_of_leaving, date(2026, 11, 20))

    def test_leaving_on_the_last_day_of_a_finalised_month_can_move_later(self):
        emp = self.employee("E005")
        self.post(emp, date_of_leaving="2026-11-30")
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        response = self.post(emp, date_of_leaving="2026-12-10")
        self.assertRedirects(response, reverse("employees:detail", args=[emp.pk]), fetch_redirect_response=False)
        emp.refresh_from_db()
        self.assertEqual(emp.date_of_leaving, date(2026, 12, 10))

    def test_a_finalised_month_blocks_a_date_before_the_paid_days(self):
        emp = self.employee("E005")
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        response = self.post(emp, date_of_leaving="2026-11-10")
        self.assertContains(response, "November 2026 is finalised and paid")
        response = self.post(emp, date_of_leaving="2026-11-30")
        emp.refresh_from_db()
        self.assertEqual(emp.date_of_leaving, date(2026, 11, 30))
        self.assertEqual(emp.status, "RELIEVED")

    def test_profile_details_show_the_date(self):
        emp = self.employee("E005")
        self.post(emp, leaving_reason="Resigned", resignation_date="2026-11-01")
        page = self.client.get(reverse("employees:detail", args=[emp.pk]))
        self.assertContains(page, "resignation letter 01-11-2026")


class DateOfLeavingExcelTest(DemoTestCase):
    def export(self):
        wb = load_workbook(BytesIO(self.client.get(reverse("employees:export")).content))
        ws = wb.worksheets[0]
        headers = [c.value for c in ws[1]]
        return wb, ws, headers

    def set(self, ws, headers, code, **values):
        for row in ws.iter_rows(min_row=2):
            if row[0].value == code:
                for title, value in values.items():
                    row[headers.index(title)].value = value
                return
        raise AssertionError(code)

    def upload(self, wb):
        out = BytesIO()
        wb.save(out)
        return self.client.post(reverse("employees:upload"), {"file": SimpleUploadedFile("staff.xlsx", out.getvalue())})

    def test_the_list_has_the_columns(self):
        _wb, ws, headers = self.export()
        self.assertIn("Date of Leaving", headers)
        self.assertIn("Reason for Leaving", headers)

    def test_dates_of_leaving_from_excel(self):
        wb, ws, headers = self.export()
        self.set(ws, headers, "E005", **{"Date of Leaving": "25-11-2026", "Reason for Leaving": "Retired"})
        self.set(ws, headers, "E006", **{"Date of Leaving": date(2026, 11, 26), "Reason for Leaving": "resigned"})
        response = self.upload(wb)
        self.assertRedirects(response, reverse("employees:list"), fetch_redirect_response=False)
        e5, e6 = self.employee("E005"), self.employee("E006")
        self.assertEqual((e5.status, e5.date_of_leaving, e5.leaving_reason), ("RELIEVED", date(2026, 11, 25), "Retired"))
        self.assertEqual((e6.status, e6.date_of_leaving, e6.leaving_reason), ("RELIEVED", date(2026, 11, 26), "Resigned"))
        # The list downloaded again carries the dates, and uploading it changes nothing.
        wb, ws, headers = self.export()
        response = self.upload(wb)
        self.assertContains(self.client.get(reverse("employees:list")), "0 added, 0 updated")

    def test_a_date_needs_a_reason(self):
        wb, ws, headers = self.export()
        self.set(ws, headers, "E005", **{"Date of Leaving": "25-11-2026"})
        response = self.upload(wb)
        self.assertContains(response, "Choose the reason for leaving.")
        self.assertEqual(self.employee("E005").status, "ACTIVE")

    def test_excel_follows_the_finalised_months(self):
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        wb, ws, headers = self.export()
        self.set(ws, headers, "E005", **{"Date of Leaving": "10-11-2026", "Reason for Leaving": "Other"})
        self.set(ws, headers, "E001", **{"Date of Leaving": "01-01-2020", "Reason for Leaving": "Other"})
        response = self.upload(wb)
        self.assertContains(response, "Nothing was saved")
        self.assertContains(response, "November 2026 is finalised and paid")
        self.assertContains(response, "cannot be before the date of joining")
        self.assertEqual(self.employee("E005").status, "ACTIVE")

    def test_an_empty_cell_keeps_the_saved_date(self):
        emp = self.employee("E005")
        emp.status, emp.date_of_leaving, emp.leaving_reason = "RELIEVED", date(2026, 11, 25), "Retired"
        emp.save()
        service.recalculate_drafts(self.srks)
        wb, ws, headers = self.export()
        self.set(ws, headers, "E005", **{"Date of Leaving": None, "Reason for Leaving": None})
        self.upload(wb)
        emp.refresh_from_db()
        self.assertEqual((emp.status, emp.date_of_leaving), ("RELIEVED", date(2026, 11, 25)))
