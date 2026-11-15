"""Full and final settlement of a person who has left: everything still owed to them and by them, in one
statement that the person signs. Settling it marks the salary months in it as paid, recovers the advances in
it and records the leave paid out; reopening it takes all of that back."""
from decimal import Decimal

from django.conf import settings
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import CompanyOwned, money

EARNINGS = ["pending_salary", "bonus", "incentive", "overtime", "reimbursements", "leave_encashment", "gratuity",
            "notice_pay", "other_earnings"]
DEDUCTIONS = ["advance_recovery", "notice_recovery", "tds", "other_deductions"]


def signed_copy_path(instance, filename):
    ext = (filename.rsplit(".", 1)[-1] if "." in filename else "pdf").lower()
    return f"private/settlements/{instance.company.code}/{instance.employee.emp_code}_full_and_final_signed.{ext}"


class Settlement(CompanyOwned):
    class Status(models.TextChoices):
        DRAFT = "DRAFT", _("Draft")
        SETTLED = "SETTLED", _("Settled")

    class PaymentMode(models.TextChoices):
        BANK = "Bank", _("Bank transfer")
        CASH = "Cash", _("Cash")
        CHEQUE = "Cheque", _("Cheque")
        UPI = "UPI", _("UPI")

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="settlements",
                                 verbose_name=_("employee"))
    status = models.CharField(max_length=7, choices=Status.choices, default=Status.DRAFT)
    statement_date = models.DateField(_("date of the statement"))

    # ---- to be paid to the person
    pending_salary = money(verbose_name=_("salary not paid yet"))
    # [{"line": id, "month": "YYYY-MM-DD", "amount": "…"}]: the finalised months making up pending_salary
    salary_months = models.JSONField(default=list, blank=True)
    bonus = money(verbose_name=_("bonus"))
    incentive = money(verbose_name=_("incentive"))
    overtime = money(verbose_name=_("overtime not paid yet"))
    reimbursements = money(verbose_name=_("reimbursements"))
    leave_days = models.DecimalField(_("leave days paid out"), max_digits=5, decimal_places=1, default=0)
    leave_day_rate = money(verbose_name=_("pay for one day of leave"))
    leave_encashment = money(verbose_name=_("leave encashment"))
    gratuity = money(verbose_name=_("gratuity"))
    gratuity_working = models.TextField(blank=True)
    notice_pay = money(verbose_name=_("pay in place of notice"))
    other_earnings = money(verbose_name=_("other payments"))
    other_earnings_note = models.CharField(_("what the other payments are for"), max_length=200, blank=True)

    # ---- to be recovered from the person
    advance_recovery = money(verbose_name=_("advance still to be recovered"))
    notice_recovery = money(verbose_name=_("notice period not served"))
    tds = money(verbose_name=_("income tax (TDS)"))
    other_deductions = money(verbose_name=_("other deductions"))
    other_deductions_note = models.CharField(_("what the other deductions are for"), max_length=200, blank=True)

    total_earnings = money()
    total_deductions = money()
    net_payable = models.DecimalField(max_digits=12, decimal_places=2, default=0)  # below 0: the person owes
    remarks = models.TextField(_("remarks"), blank=True)

    # ---- payment and the signed copy
    paid_on = models.DateField(_("paid on"), null=True, blank=True)
    payment_mode = models.CharField(_("paid by"), max_length=6, choices=PaymentMode.choices, blank=True)
    payment_reference = models.CharField(_("cheque / UTR / reference number"), max_length=60, blank=True)
    settled_at = models.DateTimeField(null=True, blank=True)
    settled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name="+")
    signed_copy = models.FileField(upload_to=signed_copy_path, blank=True)
    signed_uploaded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "mtn_settlement"
        ordering = ["-statement_date", "-id"]
        constraints = [models.UniqueConstraint(fields=["company", "employee"], name="mtn_settlement_one_per_person")]

    def __str__(self):
        return f"F&F {self.employee.emp_code} {self.status}"

    @property
    def is_settled(self):
        return self.status == self.Status.SETTLED

    def add_up(self):
        self.total_earnings = sum((getattr(self, f) for f in EARNINGS), Decimal("0"))
        self.total_deductions = sum((getattr(self, f) for f in DEDUCTIONS), Decimal("0"))
        self.net_payable = self.total_earnings - self.total_deductions
