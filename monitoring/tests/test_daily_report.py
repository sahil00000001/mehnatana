"""The daily report email and the daily_report command."""
import os
import tempfile
from datetime import datetime, timezone as dt_timezone
from io import StringIO

from django.core import mail
from django.core.management import CommandError, call_command
from django.test import TestCase, override_settings

from accounts.models import User
from companies.models import Company
from core.demo import create_demo
from core.models import AuditLog
from employees.models import Employee

NOON = datetime(2026, 12, 18, 6, 30, tzinfo=dt_timezone.utc)  # 12:00 IST
OWNER, CLIENT, COPY = "owner@example.com", "client@example.com", "copy@example.com"


@override_settings(REPORT_EMAIL_TO=[OWNER, CLIENT], REPORT_EMAIL_CC=[COPY], ALERT_EMAIL_TO=[OWNER], EMAIL_HOST_USER="reports@example.com",
                   DEVELOPER_NAME="Sahil", DEVELOPER_EMAIL="dev@example.com", DEVELOPER_PHONE="+91 90000 00000")
class DailyReportTest(TestCase):
    @classmethod
    def setUpTestData(cls):
        demo = create_demo()
        Company.objects.filter(pk=demo["SRKS"].pk).update(lin="KA/BLR/0012345")
        cls.real = Company.objects.get(pk=demo["SRKS"].pk)
        cls.user = User.objects.create_superuser("manager", password="manager-test-pass-1")
        cls.emp = Employee.objects.filter(company=cls.real).order_by("emp_code").first()

    def work(self, action="advance.create", details=None, obj=None):
        entry = AuditLog.objects.create(company=self.real, user=self.user, action=action,
                                        details=details or {"employee": self.emp.emp_code, "amount": 5000},
                                        object_type=obj._meta.label if obj else "", object_id=str(obj.pk) if obj else "")
        AuditLog.objects.filter(pk=entry.pk).update(created_at=NOON)

    def report(self, *args):
        out = StringIO()
        call_command("daily_report", "--date", "2026-12-18", *args, stdout=out)
        return out.getvalue()

    def test_busy_day_sends_one_professional_email_to_owner_and_client(self):
        self.work()
        self.report()
        [message] = mail.outbox
        self.assertEqual(message.to, [OWNER, CLIENT])
        self.assertEqual(message.cc, [COPY])
        self.assertEqual(message.subject, "PayCore daily report · Fri 18 Dec 2026 · 1 change · All systems healthy")
        html = message.alternatives[0][0]
        for words in ("What was done", "Activity through the day", "Server health", "Database storage",
                      self.real.trade_name, "₹5,000"):
            self.assertIn(words, html)
        images = [part for part in message.attachments if getattr(part, "get_content_type", lambda: "")() == "image/png"]
        self.assertEqual(sorted(p["Content-ID"] for p in images), ["<activity>", "<health>"])
        self.assertIn("cid:activity", html)

    def test_developer_credit_is_in_the_email(self):
        self.work()
        self.report()
        html, text = mail.outbox[0].alternatives[0][0], mail.outbox[0].body
        for part in (html, text):
            self.assertIn("Developed by Sahil", part)
            self.assertIn("dev@example.com", part)
            self.assertIn("+91 90000 00000", part)

    def test_quiet_day_sends_nothing(self):
        self.assertIn("No work on 18-12-2026; no email.", self.report())
        self.assertEqual(mail.outbox, [])

    def test_quiet_day_can_be_sent_on_request(self):
        self.report("--send-even-if-quiet")
        self.assertEqual(len(mail.outbox), 1)
        self.assertIn("No changes", mail.outbox[0].alternatives[0][0])

    def test_test_run_goes_to_the_owner_only(self):
        self.work()
        self.report("--only-to-owner")
        self.assertEqual(mail.outbox[0].to, [OWNER])
        self.assertEqual(mail.outbox[0].cc, [])  # a test is not copied to anyone

    def test_no_id_or_bank_numbers_reach_the_email(self):
        self.work("employee.update", {"changes": {"pan": ["ABCDE1234F", "PQRSX6789Z"],
                                                  "bank_account": ["123456789012", "998877665544"]}}, obj=self.emp)
        self.report()
        message = mail.outbox[0]
        for secret in ("ABCDE1234F", "PQRSX6789Z", "123456789012", "998877665544"):
            self.assertNotIn(secret, message.body)
            self.assertNotIn(secret, message.alternatives[0][0])

    def test_save_html_writes_a_preview_and_sends_nothing(self):
        self.work()
        path = os.path.join(tempfile.mkdtemp(), "report.html")
        self.report("--save-html", path)
        self.assertEqual(mail.outbox, [])
        with open(path, encoding="utf-8") as handle:
            self.assertIn("data:image/png;base64,", handle.read())

    @override_settings(REPORT_EMAIL_TO=[])
    def test_no_recipients_is_an_error(self):
        self.work()
        with self.assertRaises(CommandError):
            self.report()
