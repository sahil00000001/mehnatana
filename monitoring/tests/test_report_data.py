"""What the daily report says: the 11 PM to 11 PM window, real work only, plain sentences, health and storage."""
from datetime import date, datetime, timedelta, timezone as dt_timezone

from django.test import TestCase

from accounts.models import User
from companies.models import Company
from core.demo import create_demo
from core.models import AuditLog
from employees.models import Employee
from monitoring import report_data, sentences
from monitoring.models import HealthCheck

UTC = dt_timezone.utc
DAY = date(2026, 12, 18)
START = datetime(2026, 12, 17, 17, 30, tzinfo=UTC)  # 23:00 IST on the 17th
NOON = datetime(2026, 12, 18, 6, 30, tzinfo=UTC)    # 12:00 IST on the 18th


class WindowTest(TestCase):
    def test_window_is_eleven_pm_to_eleven_pm_india_time(self):
        self.assertEqual(report_data.window(DAY), (START, datetime(2026, 12, 18, 17, 30, tzinfo=UTC)))

    def test_late_start_after_midnight_still_reports_the_intended_day(self):
        # GitHub started the 22:00 job at 01:26 IST on 20-12-2026; hours late must still report the day before
        self.assertEqual(report_data.default_day(datetime(2026, 12, 18, 19, 56, tzinfo=UTC)), DAY)  # 01:26 IST
        self.assertEqual(report_data.default_day(datetime(2026, 12, 19, 5, 29, tzinfo=UTC)), DAY)   # 10:59 IST

    def test_on_time_start_reports_today(self):
        self.assertEqual(report_data.default_day(datetime(2026, 12, 18, 17, 31, tzinfo=UTC)), DAY)  # 23:01 IST

    def test_a_test_run_in_the_afternoon_reports_today(self):
        self.assertEqual(report_data.default_day(datetime(2026, 12, 18, 9, 0, tzinfo=UTC)), DAY)  # 14:30 IST


class ReportDataTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        demo = create_demo()
        # SRKS stands in for a real company; ANPS stays a demo company (LIN DEMO-LIN-…).
        Company.objects.filter(pk=demo["SRKS"].pk).update(lin="KA/BLR/0012345")
        cls.real = Company.objects.get(pk=demo["SRKS"].pk)
        cls.demo = demo["ANPS"]
        cls.user = User.objects.create_superuser("manager", password="manager-test-pass-1")
        cls.emp = Employee.objects.filter(company=cls.real).order_by("emp_code").first()

    def log(self, action, company=None, details=None, obj=None, user="default", when=NOON):
        entry = AuditLog.objects.create(
            company=company if company is not None else self.real, user=self.user if user == "default" else user,
            action=action, details=details or {},
            object_type=obj._meta.label if obj is not None else "", object_id=str(obj.pk) if obj is not None else "")
        AuditLog.objects.filter(pk=entry.pk).update(created_at=when)
        entry.refresh_from_db()
        return entry

    def test_a_day_with_only_logins_is_quiet(self):
        self.log("login")
        self.assertTrue(report_data.build(DAY).quiet)

    def test_a_day_with_only_demo_or_test_company_work_is_quiet(self):
        self.log("advance.create", company=self.demo, details={"employee": "A001", "amount": 3000})
        Company.objects.filter(pk=self.demo.pk).update(lin="TEST-LIN-KBPL")
        self.log("advance.create", company=self.demo, details={"employee": "A001", "amount": 3000})
        self.assertTrue(report_data.build(DAY).quiet)

    def test_work_outside_the_window_is_left_out(self):
        self.log("advance.create", details={"employee": self.emp.emp_code, "amount": 5000},
                 when=START - timedelta(minutes=1))
        self.assertTrue(report_data.build(DAY).quiet)

    def test_real_work_is_counted_and_described(self):
        self.log("login")
        self.log("payroll.finalise", details={"month": "2026-11-01", "employees": 7, "net_pay": "123456.00"})
        self.log("advance.create", details={"employee": self.emp.emp_code, "amount": 5000, "instalment": 1000})
        report = report_data.build(DAY)
        self.assertFalse(report.quiet)
        self.assertEqual((report.kpis["changes"], report.kpis["companies"], report.logins), (2, 1, 1))
        [section] = report.sections
        self.assertEqual(section.company, self.real.trade_name)
        self.assertTrue(any(line.startswith("Finalised salary for November 2026 (7 employees")
                            for line in section.lines), section.lines)
        self.assertTrue(any("₹5,000" in line and self.emp.full_name in line for line in section.lines), section.lines)
        self.assertEqual(sum(report.changes_by_hour), 2)
        self.assertEqual(report.changes_by_hour[13], 2)  # 12:00 IST is 13 hours after 23:00

    def test_changed_values_are_never_shown_only_field_names(self):
        entry = self.log("employee.update", obj=self.emp, details={"changes": {
            "pan": ["ABCDE1234F", "PQRSX6789Z"], "bank_account": ["123456789012", "998877665544"]}})
        line = sentences.describe(entry)
        for secret in ("ABCDE1234F", "PQRSX6789Z", "123456789012", "998877665544"):
            self.assertNotIn(secret, line)
        self.assertIn("PAN", line)
        self.assertIn(self.emp.emp_code, line)

    def test_an_entry_whose_employee_was_deleted_still_reads(self):
        entry = self.log("employee.update", details={"changes": {"mobile": ["1", "2"]}},
                         obj=self.emp)
        AuditLog.objects.filter(pk=entry.pk).update(object_id="999999")
        entry.refresh_from_db()
        self.assertIn("an employee", sentences.describe(entry))

    def test_github_job_changes_count_and_show_as_github_job(self):
        self.log("payroll.delete_month", user=None, details={"month": "2026-10-01"})
        report = report_data.build(DAY)
        self.assertFalse(report.quiet)
        self.assertEqual(report.timeline[0].user, "GitHub job")
        self.assertIn("October 2026", report.timeline[0].what)

    def test_many_similar_changes_are_grouped(self):
        employees = Employee.objects.filter(company=self.real)[:5]
        for emp in employees:
            self.log("employee.create", obj=emp, details={"source": "upload"})
        [section] = report_data.build(DAY).sections
        self.assertIn(f"Added {len(employees)} employees", section.lines[0])

    def test_health_from_readings(self):
        for minutes, ok in ((60, True), (120, False), (180, True)):
            HealthCheck.objects.create(source="github", ok=ok, db_ms=10 if ok else None, app_ms=200,
                                       checked_at=START + timedelta(minutes=minutes))
        HealthCheck.objects.create(source="web", ok=True, db_ms=5, checked_at=START + timedelta(minutes=30))
        health = report_data.build(DAY).health
        self.assertEqual((health.checks, health.failed), (3, 1))
        self.assertAlmostEqual(health.uptime_pct, 66.7, places=1)
        self.assertEqual(health.avg_db_ms, 10)
        self.assertEqual(len(health.points), 3)

    def test_storage_is_not_available_on_sqlite_and_the_report_still_builds(self):
        self.log("advance.create", details={"employee": self.emp.emp_code, "amount": 5000})
        report = report_data.build(DAY)
        self.assertIsNone(report.storage.used)
        self.assertEqual(report.storage.limit, 500 * 1024 * 1024)
