"""Advances: given once (a double press of Save makes one advance), deleted while nothing is cut yet, and the
draft month follows at once (the advance cut appears in the salary sheet and the register)."""
from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.urls import reverse
from openpyxl import load_workbook

from companies.models import MinimumWage
from core.testing import NOV, DemoTestCase
from payroll import service

from .models import Advance, AdvanceRecovery

GIVEN = date(2026, 11, 20)


class AdvanceCase(DemoTestCase):
    def give(self, code="E002", amount="15000", cut="3000", given="20-11-2026", **extra):
        emp = self.employee(code)
        data = {"employee": emp.pk, "date_given": given, "amount": amount, "monthly_installment": cut, **extra}
        with self.today_is(date(2026, 12, 20)):
            return self.client.post(reverse("advances:add"), data)

    def advances(self, code="E002"):
        return Advance.objects.filter(company=self.srks, employee__emp_code=code)

    def line(self, code="E002"):
        return self.run_for().lines.get(employee__emp_code=code)


class DraftMonthFollowsTest(AdvanceCase):
    def test_a_new_advance_is_cut_in_the_draft_month_at_once(self):
        self.assertEqual(self.line().advance_deduction, D(0))
        self.give(cut="3000")
        line = self.line()
        self.assertEqual(line.advance_deduction, D(3000))
        self.assertEqual(line.advance, D(3000))  # worked out again, so the register shows it

    def test_a_changed_monthly_cut_follows_in_the_draft_month(self):
        self.give(cut="0")
        self.assertEqual(self.line().advance_deduction, D(0))
        adv = self.advances().get()
        with self.today_is(date(2026, 12, 20)):
            self.client.post(reverse("advances:detail", args=[adv.pk]), {"monthly_installment": "5000"})
        self.assertEqual(self.line().advance_deduction, D(5000))

    def test_saving_the_by_days_page_again_keeps_the_advance(self):
        self.give(cut="3000")
        rows, _errors, _started = service.entry_page(self.srks, NOV, service.BY_DAYS)
        service.save_entry_page(self.srks, NOV, service.BY_DAYS, {}, self.user)
        self.assertEqual(self.line().advance_deduction, D(3000))

    def test_an_advance_given_after_the_month_is_not_cut_in_it(self):
        self.give(cut="3000", given="05-12-2026")
        self.assertEqual(self.line().advance_deduction, D(0))  # given in December: cut from December's salary

    def test_the_salary_sheet_says_where_the_advance_went(self):
        page = self.give(cut="3000")
        self.assertContains(self.client.get(page.url), "₹3,000 advance is cut from Sunita Devi&#x27;s salary for "
                                                       "November 2026")

    def test_a_cut_bigger_than_the_salary_leaves_the_row_and_warns(self):
        before = self.line()
        page = self.give(amount="99000", cut="99000")
        self.assertEqual(self.advances().count(), 1)  # the advance is still saved
        line = self.line()
        self.assertEqual((line.advance_deduction, line.net_pay), (D(0), before.net_pay))
        self.assertContains(self.client.get(page.url), "Change the row for November 2026")

    def test_a_zero_cut_says_nothing_will_be_cut(self):
        page = self.give(cut="0")
        self.assertContains(self.client.get(page.url), "The monthly cut is ₹0")

    def test_take_home_stays_exact_with_the_cut(self):
        self.srks.amount_paid_mode = "GROSS"
        self.srks.save()
        MinimumWage.objects.filter(state=self.srks.state, effective_from=date(2026, 10, 1)).delete()
        MinimumWage.objects.create(state=self.srks.state, effective_from=date(2026, 4, 1), unskilled=D(14000),
                                   semi_skilled=D(15500), skilled=D(17000), highly_skilled=D(19000))
        typed = {e.pk: (None, D(14000)) for e in service.employees_for_month(self.srks, NOV)}
        _rows, errors, _started = service.entry_page(self.srks, NOV, service.BY_TAKE_HOME, typed)
        self.assertEqual(errors, {})
        service.save_entry_page(self.srks, NOV, service.BY_TAKE_HOME, typed, self.user)
        self.give(cut="2000")
        line = self.line()
        self.assertEqual((line.advance_deduction, line.take_home, line.net_pay), (D(2000), D(14000), D(14000)))


class GivenOnceTest(AdvanceCase):
    def test_pressing_save_twice_gives_one_advance(self):
        token = self.client.get(reverse("advances:add")).context["form"]["submit_token"].value()
        first = self.give(submit_token=token)
        second = self.give(submit_token=token)
        self.assertEqual(self.advances().count(), 1)
        self.assertEqual(second.status_code, 302)
        self.assertEqual(first.url, second.url)  # both land on the one advance


class DeleteTest(AdvanceCase):
    def test_an_advance_with_nothing_cut_can_be_deleted(self):
        self.give(cut="3000")
        adv = self.advances().get()
        self.assertEqual(self.line().advance_deduction, D(3000))
        page = self.client.post(reverse("advances:delete", args=[adv.pk]))
        self.assertRedirects(page, reverse("advances:list"), fetch_redirect_response=False)
        self.assertFalse(self.advances().exists())
        self.assertEqual(self.line().advance_deduction, D(0))  # taken out of the draft month too

    def test_deleting_a_duplicate_keeps_the_other_cut(self):
        self.give(cut="3000")
        self.give(cut="3000")
        self.assertEqual(self.line().advance_deduction, D(6000))
        self.client.post(reverse("advances:delete", args=[self.advances().last().pk]))
        self.assertEqual(self.advances().count(), 1)
        self.assertEqual(self.line().advance_deduction, D(3000))

    def test_an_advance_already_cut_in_a_finalised_month_cannot_be_deleted(self):
        adv = Advance.objects.get(company=self.srks, employee__emp_code="E001")  # demo: 1,000 cut in November
        with self.today_is(date(2026, 11, 30)):
            self.finalise_november()
        self.assertTrue(AdvanceRecovery.objects.filter(advance=adv).exists())
        self.client.post(reverse("advances:delete", args=[adv.pk]))
        self.assertTrue(Advance.objects.filter(pk=adv.pk).exists())


class SalarySheetColumnsTest(AdvanceCase):
    """The salary sheet shows the advance cut ("Advance salary") and where each person works ("Location")."""

    def setUp(self):
        super().setUp()
        emp = self.employee("E002")
        emp.work_location = "Noida"
        emp.save()
        self.give(cut="3000")  # works November out again, with the place

    def headers(self, response):
        return [c.value for c in load_workbook(BytesIO(response.content)).worksheets[0][1]]

    def test_month_page_shows_both_without_all_columns(self):
        page = self.client.get(reverse("payroll:month", args=[NOV]))
        self.assertContains(page, "Advance salary")
        self.assertContains(page, "Location")
        self.assertContains(page, "Noida")
        self.assertContains(page, "3,000")

    def test_month_excel_has_both(self):
        response = self.client.get(reverse("payroll:export", args=[NOV]))
        headers = self.headers(response)
        self.assertIn("Location", headers)
        self.assertIn("Advance salary", headers)
        ws = load_workbook(BytesIO(response.content)).worksheets[0]
        row = next(r for r in ws.iter_rows(values_only=True) if r[0] == "E002")
        self.assertEqual((row[headers.index("Location")], row[headers.index("Advance salary")]), ("Noida", 3000))

    def test_register_has_both(self):
        page = self.client.get(reverse("reports:register", args=[NOV]))
        self.assertContains(page, "Advance salary")
        self.assertContains(page, "Noida")
        with self.today_is(date(2026, 11, 30)):
            self.finalise_november()
        headers = self.headers(self.client.get(reverse("reports:register_xlsx", args=[NOV])))
        self.assertIn("Location", headers)
        self.assertIn("Advance salary", headers)

    def test_entry_page_shows_the_cut_as_you_type(self):
        page = self.client.get(reverse("payroll:by_days", args=[NOV]))
        self.assertContains(page, "Advance salary")
        emp = self.employee("E002")
        data = self.client.get(reverse("payroll:preview", args=[NOV]),
                               {"method": service.BY_DAYS, "emp": emp.pk, "days": "27"}).json()
        self.assertEqual(data["figures"]["advance"], 3000)

    def test_register_says_the_advance_is_cut_from_salary(self):
        page = self.client.get(reverse("reports:register", args=[NOV]))
        self.assertContains(page, "Deductions (cut from salary)")
        self.assertContains(page, '<th colspan="7" class="group">Deductions (cut from salary)</th>', html=False)


class PayslipTest(AdvanceCase):
    """Each person's payslip says plainly what was cut for the advance."""

    def test_every_design_shows_the_advance_cut(self):
        self.give(amount="15000", cut="3000")
        line = self.line()
        for style in ("CLASSIC", "MODERN", "SIMPLE"):
            self.srks.payslip_style = style
            self.srks.save()
            with self.subTest(style=style):
                page = self.client.get(reverse("reports:payslip", args=[NOV, line.pk]))
                self.assertContains(page, "Advance salary")
                self.assertContains(page, "₹15,000 taken")
                self.assertContains(page, "on 20-11-2026")
                self.assertContains(page, "Cut from this month's salary: <strong>₹3,000</strong>")
                self.assertContains(page, "Still to be cut: ₹12,000")

    def test_no_advance_note_for_people_without_one(self):
        line = self.line("E005")
        page = self.client.get(reverse("reports:payslip", args=[NOV, line.pk]))
        self.assertNotContains(page, "Cut from this month")
