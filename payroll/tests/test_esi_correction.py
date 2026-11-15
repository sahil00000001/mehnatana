"""Correcting finalised take-home months that used the old fixed ₹158 employee ESI (15-11-2026)."""
from datetime import date
from decimal import Decimal as D
from io import StringIO

from django.core.management import call_command
from django.urls import reverse

from core.models import AuditLog
from payroll import service

from . import test_amount_paid as take_home

OLD_ESI = D(158)


class EsiCorrectionTest(take_home.SplitCase):
    url = take_home.TakeHomePageTest.url
    post = take_home.TakeHomePageTest.post

    def finalised_with_old_esi(self):
        """November by take-home, finalised, then made to look as the old fixed-₹158 code saved it."""
        self.post(pay_E002="16000", pay_E005="22000")
        with self.today_is(date(2026, 11, 30)):
            self.finalise_november()
        right = {}
        for code in ("E002", "E005"):
            line = self.line(code)
            right[code] = (line.ee_esi, line.incentive_pay, line.net_pay, line.paid_days, line.esi_wage)
            extra = OLD_ESI - line.ee_esi
            line.ee_esi = OLD_ESI
            line.incentive_pay += extra
            line.gross += extra
            line.total_deductions += extra
            line.employer_cost += extra
            line.save()
        return right

    def test_the_finalised_month_gets_the_right_esi_and_keeps_the_rest(self):
        right = self.finalised_with_old_esi()
        run = self.run_for()
        changed, skipped = service.correct_take_home_esi(run)
        self.assertEqual(sorted(l.code for l, _old in changed), ["E002", "E005"])
        self.assertEqual(skipped, [])
        for code, (ee_esi, incentive, net, days, esi_wage) in right.items():
            line = self.line(code)
            self.assertEqual((line.ee_esi, line.incentive_pay, line.net_pay, line.paid_days, line.esi_wage),
                             (ee_esi, incentive, net, days, esi_wage), code)
        run.refresh_from_db()
        self.assertTrue(run.is_final)
        self.assertEqual((run.revision_no, run.reopen_reason), (0, ""))  # not marked "Revised"
        self.assertTrue(AuditLog.objects.filter(action="payroll.esi_correction").exists())
        register = self.client.get(reverse("reports:register", args=[run.month]))
        self.assertNotContains(register, ">158<")
        self.assertEqual(service.correct_take_home_esi(run), ([], []))  # once is enough

    def test_command_dry_run_then_real(self):
        self.finalised_with_old_esi()
        out = StringIO()
        call_command("fix_take_home_esi", "--dry-run", stdout=out)
        self.assertIn("SRKS November 2026 (finalised): 2 people corrected", out.getvalue())
        self.assertIn("DRY RUN: nothing was changed.", out.getvalue())
        self.assertEqual(self.line("E002").ee_esi, OLD_ESI)
        out = StringIO()
        call_command("fix_take_home_esi", stdout=out)
        # E002 158 -> 117 and E005 158 -> 128; ESI wages (what was filed) stay the same.
        self.assertIn("ESI wages Rs 1,16,570 -> Rs 1,16,570; employee ESI Rs 949 -> Rs 878", out.getvalue())
        self.assertEqual(self.line("E002").ee_esi, D(117))

    def test_a_draft_month_is_worked_out_again(self):
        self.post(pay_E002="16000")
        line = self.line("E002")
        line.ee_esi = OLD_ESI
        line.save()
        out = StringIO()
        call_command("fix_take_home_esi", stdout=out)
        self.assertIn("SRKS November 2026 (draft): worked out again", out.getvalue())
        self.assertEqual(self.line("E002").ee_esi, D(117))


class UndoRevisionMarkTest(take_home.SplitCase):
    """Migration 0007: the months the ESI correction marked as revised are not shown as "Revised"."""

    def test_mark_taken_off_and_an_earlier_reopen_reason_put_back(self):
        from importlib import import_module

        from django.apps import apps

        migration = import_module("payroll.migrations.0007_undo_esi_revision_mark")
        with self.today_is(date(2026, 11, 30)):
            self.finalise_november()
        run = self.run_for()
        run.revision_no, run.reopen_reason = 1, migration.ESI_CORRECTION_NOTE
        run.save()
        migration.undo_mark(apps, None)
        run.refresh_from_db()
        self.assertEqual((run.revision_no, run.reopen_reason), (0, ""))
        AuditLog.objects.create(company=self.srks, action="payroll.reopen", object_type="payroll.PayrollRun",
                                object_id=str(run.pk), details={"reason": "Wrong days for E002", "revision_no": 1})
        run.revision_no, run.reopen_reason = 2, migration.ESI_CORRECTION_NOTE
        run.save()
        migration.undo_mark(apps, None)
        run.refresh_from_db()
        self.assertEqual((run.revision_no, run.reopen_reason), (1, "Wrong days for E002"))
        for name in ("reports:register", "reports:attendance", "reports:payslips"):
            self.assertNotContains(self.client.get(reverse(name, args=[run.month])), "Revised")
        self.assertNotContains(self.client.get(reverse("payroll:months")), "Revised")
