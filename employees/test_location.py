"""Work location: free text on each employee, New Delhi unless written, in the employee sheet both ways, and frozen
into each salary line."""
from io import BytesIO

from django.core.files.uploadedfile import SimpleUploadedFile
from django.urls import reverse
from openpyxl import load_workbook

from core.testing import DemoTestCase
from payroll import service

from .models import Employee
from .tests import FORM


class WorkLocationTest(DemoTestCase):
    def sheet(self, changes=None, drop_location=False):
        wb = load_workbook(BytesIO(self.client.get(reverse("employees:export")).content))
        ws = wb.worksheets[0]
        headers = {c.value: c.column for c in ws[1]}
        rows = {ws.cell(row=r, column=1).value: r for r in range(2, ws.max_row + 1)}
        for code, values in (changes or {}).items():
            for header, value in values.items():
                ws.cell(row=rows[code], column=headers[header]).value = value
        if drop_location:
            ws.delete_cols(headers["Work Location"])
        out = BytesIO()
        wb.save(out)
        return SimpleUploadedFile("staff.xlsx", out.getvalue())

    def test_everyone_starts_in_new_delhi(self):
        self.assertEqual(set(Employee.objects.values_list("work_location", flat=True)), {"New Delhi"})

    def test_the_form_takes_any_place(self):
        self.client.post(reverse("employees:add"), dict(FORM, work_location="Gurugram, Sector 18"))
        emp = Employee.objects.get(company=self.srks, emp_code="E008")
        self.assertEqual(emp.work_location, "Gurugram, Sector 18")
        self.assertContains(self.client.get(reverse("employees:detail", args=[emp.pk])), "Gurugram, Sector 18")

    def test_the_sheet_reads_and_writes_it(self):
        response = self.client.post(reverse("employees:upload"),
                                    {"file": self.sheet({"E002": {"Work Location": "Noida"}})})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.employee("E002").work_location, "Noida")
        wb = load_workbook(BytesIO(self.client.get(reverse("employees:export")).content))
        self.assertIn("Noida", [c.value for row in wb.worksheets[0].iter_rows() for c in row])

    def test_an_empty_cell_keeps_the_saved_place(self):
        emp = self.employee("E002")
        emp.work_location = "Noida"
        emp.save()
        self.client.post(reverse("employees:upload"), {"file": self.sheet({"E002": {"Work Location": ""}})})
        self.assertEqual(self.employee("E002").work_location, "Noida")

    def test_old_sheet_without_location_keeps_it(self):
        emp = self.employee("E002")
        emp.work_location = "Noida"
        emp.save()
        response = self.client.post(reverse("employees:upload"), {"file": self.sheet(drop_location=True)})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(self.employee("E002").work_location, "Noida")

    def test_the_salary_line_keeps_the_place_of_its_month(self):
        emp = self.employee("E002")
        emp.work_location = "Noida"
        emp.save()
        service.recompute_run(self.run_for())
        line = self.run_for().lines.get(employee=emp)
        self.assertEqual(line.work_location, "Noida")
        line.emp_snapshot.pop("work_location")  # a month worked out before the place was kept
        self.assertEqual(line.work_location, "Noida")
