from datetime import date
from decimal import Decimal as D

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse

from advances.models import Advance, AdvanceRecovery
from core.test_storage import DATABASE_FILES
from core.testing import DemoTestCase
from leave import ledger
from leave.models import LeaveEntry
from payroll import service as payroll

from . import service
from .models import Settlement


class ServiceLengthTest(DemoTestCase):
    def test_part_year_counts_only_above_six_months(self):
        self.assertEqual(service.service_length(date(2020, 1, 1), date(2025, 6, 30)), (5, 6, 5))
        self.assertEqual(service.service_length(date(2020, 1, 1), date(2025, 7, 1)), (5, 6, 6))
        self.assertEqual(service.service_length(date(2015, 8, 1), date(2026, 11, 30)), (11, 4, 11))

    def test_years_months_days(self):
        self.assertEqual(service.service_ymd(date(2015, 8, 1), date(2026, 11, 30)), (11, 4, 0))
        self.assertEqual(service.service_ymd(date(2019, 7, 1), date(2026, 11, 14)), (7, 4, 14))
        self.assertEqual(service.service_ymd(date(2026, 11, 16), date(2026, 11, 16)), (0, 0, 1))

    def test_gratuity_after_five_years(self):
        emp = self.employee("E005")  # joined 01-08-2015; Basic 14,000 + other 2,000 of 20,000
        emp.date_of_leaving, emp.leaving_reason = date(2026, 11, 30), "Retired"
        amount, text = service.work_out_gratuity(self.srks, emp)
        self.assertEqual(amount, D("101538"))  # 16,000 × 15 ÷ 26 × 11
        self.assertIn("11 years counted", text)

    def test_no_gratuity_before_five_years(self):
        emp = self.employee("E001")  # joined 01-04-2022
        emp.date_of_leaving, emp.leaving_reason = date(2026, 11, 30), "Resigned"
        amount, text = service.work_out_gratuity(self.srks, emp)
        self.assertEqual(amount, 0)
        self.assertIn("Not due", text)
        emp.employment_type = "Fixed-term"
        self.assertGreater(service.work_out_gratuity(self.srks, emp)[0], 0)
        emp.employment_type, emp.leaving_reason = "Permanent", "Deceased"
        self.assertGreater(service.work_out_gratuity(self.srks, emp)[0], 0)


@override_settings(STORAGES=DATABASE_FILES)
class SettlementFlowTest(DemoTestCase):
    def leave_and_finalise(self, code="E001"):
        emp = self.employee(code)
        emp.status, emp.date_of_leaving, emp.leaving_reason = "RELIEVED", date(2026, 11, 30), "Resigned"
        emp.resignation_date = date(2026, 11, 1)
        emp.save()
        with self.today_is(date(2026, 12, 2)):
            self.finalise_november()
        return emp

    def start(self, emp):
        response = self.client.post(reverse("settlements:for_employee", args=[emp.pk]))
        settlement = Settlement.objects.get(employee=emp)
        self.assertRedirects(response, reverse("settlements:detail", args=[settlement.pk]),
                             fetch_redirect_response=False)
        return settlement

    def test_needs_a_date_of_leaving(self):
        emp = self.employee("E001")
        page = self.client.get(reverse("settlements:for_employee", args=[emp.pk]))
        self.assertContains(page, "Set the date of leaving first")
        self.client.post(reverse("settlements:for_employee", args=[emp.pk]))
        self.assertFalse(Settlement.objects.exists())

    def test_filled_in_from_the_records(self):
        emp = self.leave_and_finalise()
        line = self.run_for().lines.get(employee=emp)
        s = self.start(emp)
        self.assertEqual(s.pending_salary, line.net_pay)
        self.assertEqual(s.advance_recovery, D(4000))  # 5,000 given, 1,000 cut in November
        self.assertEqual(s.leave_days, D(1))  # 26 days present in November
        self.assertEqual(s.leave_day_rate, D(481))  # 12,500 ÷ 26: the salary after November's increment
        self.assertEqual(s.leave_encashment, D(481))
        self.assertEqual(s.gratuity, 0)
        self.assertEqual(s.net_payable, line.net_pay + 481 - 4000)

    def test_owner_amounts_and_print(self):
        emp = self.leave_and_finalise()
        s = self.start(emp)
        url = reverse("settlements:detail", args=[s.pk])
        data = {"statement_date": "2026-12-03", "bonus": "8,000", "incentive": "", "overtime": "500",
                "reimbursements": "1200", "leave_days": "1", "leave_day_rate": "481", "gratuity": "0",
                "notice_pay": "", "other_earnings": "300", "other_earnings_note": "", "advance_recovery": "4000",
                "notice_recovery": "", "tds": "", "other_deductions": "", "other_deductions_note": "", "remarks": ""}
        response = self.client.post(url, data)
        self.assertContains(response, "Write what the other payments are for.")
        data["other_earnings_note"] = "Uniform deposit returned"
        response = self.client.post(url, data)
        self.assertEqual(response.status_code, 302)
        s.refresh_from_db()
        self.assertEqual(s.total_earnings, s.pending_salary + 8000 + 500 + 1200 + 481 + 300)
        self.assertEqual(s.net_payable, s.total_earnings - 4000)
        data["advance_recovery"] = "4500"
        self.assertContains(self.client.post(url, data), "Only ₹4,000 of advance is still outstanding.")
        statement = self.client.get(reverse("settlements:statement", args=[s.pk]))
        self.assertContains(statement, "Full and Final Settlement")
        self.assertContains(statement, "Uniform deposit returned")
        self.assertContains(statement, "DRAFT — not settled")
        self.assertContains(statement, "as the full and final settlement of all my dues")
        self.assertContains(statement, "I will not make any claim in future")
        self.assertContains(statement, "4 years 8 months 0 days")  # 01-04-2022 to 30-11-2026
        for text in ("UAN (PF number)", "ESIC IP number", "Employer's PF code", "Days worked (present)",
                     "Days on paid leave", "Days absent (without pay)", "Balance on the last working day"):
            self.assertContains(statement, text)
        att = statement.context["att"]
        self.assertEqual((att["this_year"]["present"], att["service"]["months"]), (D(26), 1))
        self.assertEqual((att["leave"]["on_leaving"], att["leave"]["paid_out"], att["leave"]["left"]),
                         (D(1), D(1), D(0)))

    def test_settle_and_reopen(self):
        emp = self.leave_and_finalise()
        s = self.start(emp)
        line = self.run_for().lines.get(employee=emp)
        with self.today_is(date(2026, 12, 3)):
            response = self.client.post(reverse("settlements:settle", args=[s.pk]), {
                "paid_on": "2026-12-02", "payment_mode": "Bank", "payment_reference": "UTR123"})
        self.assertEqual(response.status_code, 302)
        s.refresh_from_db()
        line.refresh_from_db()
        self.assertTrue(s.is_settled)
        self.assertEqual((line.paid_amount, line.paid_on), (line.net_pay, date(2026, 12, 2)))
        advance = Advance.objects.get(employee=emp)
        self.assertEqual((advance.outstanding, advance.status), (0, "CLOSED"))
        self.assertEqual(LeaveEntry.objects.get(settlement=s).days, D(-1))
        self.assertEqual(ledger.year_of(self.srks, emp, 2026).balance, 0)
        leave = service.attendance_and_leave(s)["leave"]  # the statement still shows the balance before paying out
        self.assertEqual((leave["on_leaving"], leave["paid_out"], leave["left"]), (D(1), D(1), D(0)))
        # A settled settlement fixes the month and the date of leaving.
        self.assertIn("full and final settlement", payroll.reopen_blockers(self.run_for())[0])
        response = self.client.post(reverse("employees:relieve", args=[emp.pk]), {
            "date_of_leaving": "2026-11-20", "leaving_reason": "Other", "resignation_date": "", "exit_remarks": ""})
        self.assertContains(response, "Reopen the settlement first")
        page = self.client.get(reverse("employees:detail", args=[emp.pk]))
        self.assertContains(page, "Full and final settlement (settled)")
        self.assertNotContains(page, "Remove date of leaving")
        detail = self.client.get(reverse("settlements:detail", args=[s.pk]))
        self.assertContains(detail, "Reopen to change it")
        self.assertContains(detail, "02-12-2026 · Bank transfer · UTR123")
        statement = self.client.get(reverse("settlements:statement", args=[s.pk]))
        self.assertContains(statement, "Paid on 02-12-2026 by Bank transfer")
        self.assertNotContains(statement, "DRAFT")
        with self.today_is(date(2026, 12, 5)):
            from core.notices import notices_for
            self.assertFalse([n for n in notices_for(self.srks) if "Full and final" in n.text])
        # Reopen takes it all back.
        self.client.post(reverse("settlements:reopen", args=[s.pk]))
        s.refresh_from_db()
        line.refresh_from_db()
        self.assertFalse(s.is_settled)
        self.assertEqual(line.paid_amount, 0)
        self.assertEqual(Advance.objects.get(employee=emp).outstanding, D(4000))
        self.assertFalse(AdvanceRecovery.objects.filter(settlement=s).exists())
        self.assertFalse(LeaveEntry.objects.filter(settlement=s).exists())
        self.assertEqual(payroll.reopen_blockers(self.run_for()), [])

    def test_a_draft_month_stops_settling(self):
        emp = self.employee("E005")
        emp.status, emp.date_of_leaving, emp.leaving_reason = "RELIEVED", date(2026, 11, 30), "Retired"
        emp.save()
        s = self.start(emp)
        self.assertEqual(s.gratuity, D("101538"))
        page = self.client.get(reverse("settlements:detail", args=[s.pk]))
        self.assertContains(page, "November 2026 is not finalised yet")
        self.client.post(reverse("settlements:settle", args=[s.pk]),
                         {"paid_on": "2026-11-30", "payment_mode": "Cash", "payment_reference": ""})
        s.refresh_from_db()
        self.assertFalse(s.is_settled)

    def test_signed_copy(self):
        emp = self.leave_and_finalise()
        s = self.start(emp)
        url = reverse("settlements:upload_signed", args=[s.pk])
        self.client.post(url, {"file": SimpleUploadedFile("scan.pdf", b"not a pdf")})
        s.refresh_from_db()
        self.assertFalse(s.signed_copy)
        self.client.post(url, {"file": SimpleUploadedFile("scan.pdf", b"%PDF-1.4 signed")})
        s.refresh_from_db()
        self.assertTrue(s.signed_copy)
        response = self.client.get(reverse("settlements:signed_copy", args=[s.pk]))
        self.assertEqual(b"".join(response.streaming_content), b"%PDF-1.4 signed")
        self.assertContains(self.client.get(reverse("settlements:index")), "Download")

    def test_list_shows_who_still_needs_one(self):
        emp = self.leave_and_finalise()
        page = self.client.get(reverse("settlements:index"))
        self.assertContains(page, "Left, no settlement yet")
        self.assertContains(page, reverse("settlements:for_employee", args=[emp.pk]))
        from core.notices import notices_for

        with self.today_is(date(2026, 12, 5)):
            notice = [n for n in notices_for(self.srks) if "Full and final" in n.text]
        self.assertEqual([n.level for n in notice], ["urgent"])
        self.assertIn("Ramesh Kumar (left 30-11-2026)", notice[0].text)
