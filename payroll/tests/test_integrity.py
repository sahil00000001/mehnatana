"""Every salary row must add up (20-12-2026, after NGTS27's November row paid a ₹15,000 advance back as incentive).

A row that does not add up is never saved; a draft month saved by older code is worked out again when it is next
shown; a row that still does not add up is pointed out on the month page, the register and the daily report.
"""
from datetime import date
from decimal import Decimal as D
from unittest import mock

from django.db.models import F
from django.urls import reverse

from advances.tests import AdvanceCase
from companies.models import Company, MinimumWage
from core.models import AuditLog
from core.testing import NOV, DemoTestCase
from monitoring import report_data
from payroll import engine, integrity, service
from payroll.forms import LineForm
from payroll.models import PayrollLine

DEC_20 = date(2026, 12, 20)


def jitendras_old_row():
    """NGTS27's November 2026 row as the live site saved it before the fix: take-home ₹18,341, advance ₹15,000,
    and the advance paid back as incentive (gross ₹33,479, net still ₹18,341)."""
    return PayrollLine(
        days_in_month=30, paid_days=D(27), lop=D(3), take_home=D(18341), advance_deduction=D(15000),
        advance=D(15000), earned_basic=D(18322), incentive_pay=D(15157), gross=D(33479), ee_esi=D(138),
        total_deductions=D(15138), net_pay=D(18341), employer_cost=D(33479), warnings=[])


class RowsAddUpTest(DemoTestCase):
    def test_every_row_of_the_demo_month_adds_up(self):
        for line in self.run_for().lines.all():
            self.assertEqual(integrity.line_problems(line), [], line.code)

    def test_jitendras_old_november_row_is_caught(self):
        problems = integrity.line_problems(jitendras_old_row())
        self.assertEqual(problems, ["net pay ₹18,341 should be the take-home ₹18,341 less the advance and other "
                                    "deduction (₹3,341)"])

    def test_his_row_after_the_fix_adds_up(self):
        row = jitendras_old_row()
        row.incentive_pay, row.gross, row.net_pay, row.employer_cost = D(157), D(18479), D(3341), D(18479)
        self.assertEqual(integrity.line_problems(row), [])

    def test_each_sum_is_checked(self):
        line = self.run_for().lines.order_by("employee__emp_code").first()
        for field, says in (("gross", "gross"), ("total_deductions", "total deductions"), ("net_pay", "net pay"),
                            ("employer_cost", "employer cost"), ("lop", "unpaid days"),
                            ("advance", "advance cut"), ("other_deduction_amt", "other deduction")):
            wrong = PayrollLine.objects.get(pk=line.pk)
            setattr(wrong, field, getattr(wrong, field) + 1)
            self.assertTrue(any(says in p for p in integrity.line_problems(wrong)), field)


class NothingWrongIsSavedTest(DemoTestCase):
    def test_a_row_that_does_not_add_up_is_not_saved(self):
        line = self.run_for().lines.get(employee__emp_code="E002")
        saved = line.incentive
        row = service.RowInput.from_line(line)
        row.incentive = saved + 500
        with mock.patch("payroll.integrity.line_problems", return_value=["gross ₹1 is wrong"]):
            with self.assertRaisesMessage(service.PayrollError, "the figures do not add up (gross ₹1 is wrong)"):
                service.update_line(self.run_for(), line, row, self.user)
        self.assertEqual(PayrollLine.objects.get(pk=line.pk).incentive, saved)

    def test_the_edit_page_says_so(self):
        line = self.run_for().lines.get(employee__emp_code="E002")
        data = {k: ("" if v is None else v) for k, v in LineForm.initial_from(line).items()}
        data["incentive"] = "500"
        with mock.patch("payroll.integrity.line_problems", return_value=["gross ₹1 is wrong"]):
            page = self.client.post(reverse("payroll:line_edit", args=[NOV, line.pk]), data)
        self.assertContains(page, "the figures do not add up")


class TakeHomeCase(AdvanceCase):
    """By take-home: Unskilled minimum wage ₹14,000 for the month, everyone paid ₹14,000 in hand."""

    def setUp(self):
        super().setUp()
        self.srks.amount_paid_mode = "GROSS"
        self.srks.save()
        MinimumWage.objects.filter(state=self.srks.state, effective_from=date(2026, 10, 1)).delete()
        MinimumWage.objects.create(state=self.srks.state, effective_from=date(2026, 4, 1), unskilled=D(14000),
                                   semi_skilled=D(15500), skilled=D(17000), highly_skilled=D(19000))
        typed = {e.pk: (None, D(14000)) for e in service.employees_for_month(self.srks, NOV)}
        service.save_entry_page(self.srks, NOV, service.BY_TAKE_HOME, typed, self.user)
        self.before = self.line()


class OtherDeductionByTakeHomeTest(TakeHomeCase):
    def test_an_other_deduction_is_cut_from_the_take_home(self):
        data = {k: ("" if v is None else v) for k, v in LineForm.initial_from(self.before).items()}
        data.update(other_deduction="500", other_reason="Uniform")
        self.client.post(reverse("payroll:line_edit", args=[NOV, self.before.pk]), data)
        line = self.line()
        self.assertEqual((line.take_home, line.other_deduction_amt, line.net_pay), (D(14000), D(500), D(13500)))
        for field in ("paid_days", "earned_basic", "incentive_pay", "gross", "ee_esi", "ee_pf"):
            self.assertEqual(getattr(line, field), getattr(self.before, field), field)

    def test_changing_a_row_without_the_amount_keeps_it_by_take_home(self):
        row = service.RowInput.from_line(self.before)
        row.take_home = None  # any caller that forgets the amount
        row.other_deduction, row.other_reason = D(1000), "Uniform"
        service.update_line(self.run_for(), self.before, row, self.user)
        line = self.line()
        self.assertEqual((line.take_home, line.gross, line.net_pay), (D(14000), self.before.gross, D(13000)))


class StaleDraftTest(TakeHomeCase):
    """A draft row saved by the old code (advance paid back as incentive) is put right when the month is shown."""

    def make_old(self):
        self.give(amount="2000", cut="2000")
        PayrollLine.objects.filter(pk=self.before.pk).update(
            incentive_pay=F("incentive_pay") + 2000, gross=F("gross") + 2000, net_pay=14000,
            employer_cost=F("employer_cost") + 2000, engine_version="1.5")
        self.assertTrue(integrity.line_problems(self.line()))

    def assert_put_right(self):
        line = self.line()
        self.assertEqual((line.gross, line.advance, line.net_pay), (self.before.gross, D(2000), D(12000)))
        self.assertEqual(line.engine_version, engine.ENGINE_VERSION)
        self.assertEqual(integrity.line_problems(line), [])

    def test_opening_the_register_puts_it_right(self):
        self.make_old()
        page = self.client.get(reverse("reports:register", args=[NOV]))
        self.assertNotContains(page, "does not add up")
        self.assert_put_right()
        self.assertTrue(AuditLog.objects.filter(action="payroll.refresh").exists())

    def test_opening_the_month_page_puts_it_right(self):
        self.make_old()
        self.client.get(reverse("payroll:month", args=[NOV]))
        self.assert_put_right()

    def test_a_month_already_up_to_date_is_not_worked_out_again(self):
        with mock.patch("payroll.service.recompute_run") as recompute:
            self.client.get(reverse("reports:register", args=[NOV]))
        recompute.assert_not_called()

    def test_when_it_cannot_be_worked_out_again_the_page_says_why(self):
        self.make_old()
        with mock.patch("payroll.service.recompute_run", side_effect=service.PayrollError("New in November")):
            page = self.client.get(reverse("reports:register", args=[NOV]))
        self.assertContains(page, "could not be worked out again:</strong> New in November")
        self.assertContains(page, "1 row does not add up")


class FinalisedRowsAreShownNotChangedTest(DemoTestCase):
    def setUp(self):
        super().setUp()
        with self.today_is(DEC_20):
            self.finalise_november()
        self.line = self.run_for().lines.get(employee__emp_code="E002")
        PayrollLine.objects.filter(pk=self.line.pk).update(net_pay=F("net_pay") + 1, engine_version="1.5")

    def test_the_register_and_month_page_point_it_out(self):
        for url in (reverse("reports:register", args=[NOV]), reverse("payroll:month", args=[NOV])):
            page = self.client.get(url)
            self.assertContains(page, "1 row does not add up")
            self.assertContains(page, "Reopen the month and save the row again.")
        self.assertEqual(PayrollLine.objects.get(pk=self.line.pk).net_pay, self.line.net_pay + 1)  # not changed

    def test_the_daily_report_points_it_out(self):
        Company.objects.filter(pk=self.srks.pk).update(lin="KA/BLR/0012345")  # a real company, not the demo
        report = report_data.build(DEC_20)
        self.assertEqual(report.status, "problems")
        self.assertEqual([(r.month, r.who) for r in report.salary_checks], [("November 2026", "E002 Sunita Devi")])
        self.assertIn("net pay", report.salary_checks[0].what)


class DailyReportAllGoodTest(DemoTestCase):
    def test_says_every_row_adds_up(self):
        from monitoring import report_email
        Company.objects.filter(pk=self.srks.pk).update(lin="KA/BLR/0012345")
        report = report_data.build(DEC_20)
        self.assertEqual(report.salary_checks, [])
        self.assertIn("Every salary row in every company adds up", report_email.context(report)["salary_note"])
