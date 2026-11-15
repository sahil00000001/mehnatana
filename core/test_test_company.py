"""The test business Keshav Bhaiya Pvt Ltd (manage.py seed_test_company)."""
from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import CommandError, call_command
from django.test import TestCase

from companies.models import Company
from core.test_company import CODE, MARK
from employees.models import Employee
from payroll import service

OCT = date(2026, 10, 1)


def run(*args):
    out = StringIO()
    call_command("seed_test_company", *args, stdout=out)
    return out.getvalue()


class TestCompanyTest(TestCase):
    def test_created_with_28_staff_and_every_detail(self):
        self.assertIn("Created Keshav Bhaiya Pvt Ltd (KBPL) with 28 staff", run())
        company = Company.objects.get(code=CODE)
        self.assertEqual((company.legal_name, company.state, company.lin, company.payroll_start_month),
                         ("Keshav Bhaiya Pvt Ltd", "DL", MARK, OCT))
        staff = list(Employee.objects.filter(company=company))
        self.assertEqual(len(staff), 28)
        names = {e.full_name for e in staff}
        for name in ("Sahil Vats", "Ekansh Agarwal", "Harsh Verma", "Shashi Bhushan", "Keshav Sharma"):
            self.assertIn(name, names)
        for e in staff:
            for field in ("relation_name", "date_of_birth", "mobile", "email", "address", "pan", "aadhaar", "uan",
                          "nature_of_duties", "department", "designation"):
                self.assertTrue(getattr(e, field), f"{e.emp_code} {field}")
            if e.payment_mode == "Bank":
                self.assertTrue(e.bank_name and e.bank_account_no and e.ifsc, e.emp_code)
            self.assertEqual(e.revisions.count(), 1)
            e.full_clean()
        self.assertEqual(len({e.pan for e in staff}), 28)
        self.assertEqual(Employee.objects.get(company=company, emp_code="E002").reports_to.emp_code, "E001")

    def test_october_can_be_worked_out_for_everyone(self):
        run()
        company = Company.objects.get(code=CODE)
        ctx = service.RunContext(company, OCT)
        self.assertEqual(len(ctx.employees), 28)
        rows = {e.pk: service.days_row(ctx, e, D(service.days_employed(e, OCT))) for e in ctx.employees}
        saved = service.save_inputs(company, OCT, rows, None)
        lines = list(saved.lines.all())
        self.assertEqual(len(lines), 28)
        self.assertTrue(any(l.esi_covered for l in lines))
        self.assertTrue(all(l.net_pay > 0 for l in lines))

    def test_reset_delete_and_never_a_real_company(self):
        run()
        with self.assertRaises(CommandError):
            run()
        company = Company.objects.get(code=CODE)
        ctx = service.RunContext(company, OCT)
        service.save_inputs(company, OCT, {e.pk: service.days_row(ctx, e, D(service.days_employed(e, OCT)))
                                           for e in ctx.employees}, None)  # reset also clears a month worked out
        self.assertIn("Deleted Keshav Bhaiya Pvt Ltd (KBPL)", run("--reset"))
        self.assertEqual(Employee.objects.filter(company__code=CODE).count(), 28)
        self.assertIn("Deleted", run("--delete"))
        self.assertFalse(Company.objects.filter(code=CODE).exists())
        real = Company.objects.create(code=CODE, legal_name="Real", trade_name="Real", address_line1="x",
                                      city="Delhi", state="DL", pincode="110001")
        with self.assertRaises(CommandError):
            run("--reset")
        self.assertIn("There was no test business to delete.", run("--delete"))
        self.assertTrue(Company.objects.filter(pk=real.pk).exists())
