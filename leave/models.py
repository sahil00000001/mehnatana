"""Leave records. Leave taken comes from the salary months (the Paid leave column of the attendance sheet) and
leave earned from the days worked, so only what cannot be read from them is stored here: balances brought in
from before PayCore, corrections by the owner, and leave paid out in a full and final settlement."""
from django.db import models
from django.utils.translation import gettext_lazy as _

from core.models import CompanyOwned


class LeaveEntry(CompanyOwned):
    class Kind(models.TextChoices):
        OPENING = "OPENING", _("Balance brought forward")
        ADJUSTMENT = "ADJUSTMENT", _("Correction")
        ENCASHED = "ENCASHED", _("Paid out (encashed)")

    employee = models.ForeignKey("employees.Employee", on_delete=models.PROTECT, related_name="leave_entries",
                                 verbose_name=_("employee"))
    date = models.DateField(_("date"))
    # Days added (more than 0) or taken away (less than 0). Encashed leave is stored as a negative number.
    days = models.DecimalField(_("days"), max_digits=5, decimal_places=1)
    kind = models.CharField(_("kind"), max_length=10, choices=Kind.choices, default=Kind.ADJUSTMENT)
    note = models.CharField(_("note"), max_length=200, blank=True)
    settlement = models.ForeignKey("settlements.Settlement", null=True, blank=True, on_delete=models.CASCADE,
                                   related_name="leave_entries")

    class Meta:
        db_table = "mtn_leave_entry"
        ordering = ["date", "id"]

    def __str__(self):
        return f"{self.employee.emp_code} {self.date:%d-%m-%Y} {self.kind} {self.days}"
