from datetime import date
from decimal import Decimal as D
from io import BytesIO

from django.urls import reverse
from openpyxl import load_workbook

from core.testing import DemoTestCase

from . import ledger
from .models import LeaveEntry


class LedgerTest(DemoTestCase):
    def finalise(self):
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()

    def test_earned_one_day_for_every_20_days_and_taken_from_paid_leave(self):
        self.finalise()
        e2 = self.employee("E002")  # present 22, paid leave 1
        y = ledger.year_of(self.srks, e2, 2026)
        self.assertEqual((y.earned, y.taken, y.balance, y.days_worked), (D(1), D(1), D(0), D(22)))

    def test_draft_months_do_not_count(self):
        y = ledger.year_of(self.srks, self.employee("E002"), 2026)
        self.assertEqual((y.earned, y.taken), (D(0), D(0)))

    def test_fixed_days_a_year(self):
        self.srks.leave_rule, self.srks.leave_days_per_year = "FIXED", 12
        self.srks.save()
        self.finalise()
        self.assertEqual(ledger.year_of(self.srks, self.employee("E001"), 2026).earned, D(1))  # whole November
        self.assertEqual(ledger.year_of(self.srks, self.employee("E006"), 2026).earned, D("0.5"))  # from the 16th

    def test_balance_carried_forward_with_a_limit(self):
        emp = self.employee("E003")
        LeaveEntry.objects.create(company=self.srks, employee=emp, date=date(2025, 6, 1), days=D(40),
                                  kind=LeaveEntry.Kind.OPENING)
        years = ledger.ledgers(self.srks, [emp], 2026)[emp.pk]
        self.assertEqual([y.year for y in years], [2025, 2026])
        self.assertEqual((years[0].balance, years[0].lapsed), (D(40), D(10)))
        self.assertEqual(years[1].opening, D(30))
        self.srks.leave_carry_forward_limit = None
        self.assertEqual(ledger.ledgers(self.srks, [emp], 2026)[emp.pk][1].opening, D(40))

    def test_no_balances(self):
        self.srks.leave_rule = "NONE"
        self.srks.save()
        self.finalise()
        y = ledger.year_of(self.srks, self.employee("E002"), 2026)
        self.assertEqual((y.earned, y.taken, y.opening), (D(0), D(1), D(0)))


class LeavePagesTest(DemoTestCase):
    def test_balances_page_and_excel(self):
        page = self.client.get(reverse("leave:balances"))
        self.assertContains(page, "Leave records — 2026")
        self.assertContains(page, "Ramesh Kumar")
        self.assertContains(page, "Not counted yet, because it is not finalised")
        response = self.client.get(reverse("leave:balances") + "?format=xlsx")
        ws = load_workbook(BytesIO(response.content)).worksheets[0]
        self.assertEqual(ws["A1"].value, "Emp No.")
        self.assertIn("Balance", [c.value for c in ws[1]])

    def test_balances_before_paycore_in_one_go(self):
        e1, e2 = self.employee("E001"), self.employee("E002")
        response = self.client.post(reverse("leave:opening"), {"year": "2026", f"days_{e1.pk}": "7.5",
                                                               f"days_{e2.pk}": "3"})
        self.assertEqual(response.status_code, 302)
        entry = LeaveEntry.objects.get(employee=e1, kind="OPENING")
        self.assertEqual((entry.days, entry.date), (D("7.5"), date(2026, 11, 1)))  # the first month in PayCore
        self.client.post(reverse("leave:opening"), {"year": "2026", f"days_{e1.pk}": "8", f"days_{e2.pk}": ""})
        self.assertEqual(LeaveEntry.objects.get(employee=e1, kind="OPENING").days, D(8))
        self.assertFalse(LeaveEntry.objects.filter(employee=e2).exists())
        response = self.client.post(reverse("leave:opening"), {"year": "2026", f"days_{e1.pk}": "2.3"})
        self.assertContains(response, "Use whole or half days")

    def test_correction_and_removal(self):
        emp = self.employee("E003")
        response = self.client.post(reverse("leave:correct", args=[emp.pk]),
                                    {"date": "2026-11-10", "days": "-1.5", "note": "Mistake in October"})
        self.assertEqual(response.status_code, 302)
        entry = LeaveEntry.objects.get(employee=emp)
        self.assertEqual(entry.days, D("-1.5"))
        history = self.client.get(reverse("reports:employee_history", args=[emp.pk]))
        self.assertContains(history, "Mistake in October")
        self.client.post(reverse("leave:delete_entry", args=[entry.pk]))
        self.assertFalse(LeaveEntry.objects.filter(employee=emp).exists())

    def test_leave_rules_setting(self):
        response = self.client.post(reverse("companies:leave"), {"leave_rule": "FIXED", "leave_days_per_year": "15",
                                                                 "leave_carry_forward_limit": ""})
        self.assertEqual(response.status_code, 302)
        self.srks.refresh_from_db()
        self.assertEqual((self.srks.leave_rule, self.srks.leave_days_per_year, self.srks.leave_carry_forward_limit),
                         ("FIXED", 15, None))
        self.assertContains(self.client.get(reverse("companies:index")), "Leave rules")
