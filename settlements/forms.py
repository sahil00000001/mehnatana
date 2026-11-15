from django import forms
from django.conf import settings
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.forms import IndianDatesMixin, ModelErrorsOnPage, whole_rupees
from core.formatting import fmt_date, indian_format
from leave.forms import DaysField
from payroll import engine

from .models import Settlement
from .service import outstanding_advances

MONEY = {
    "bonus": (_("Bonus ₹"), _("Bonus still due for this year or earlier years.")),
    "incentive": (_("Incentive ₹"), _("Any incentive or commission still due.")),
    "overtime": (_("Overtime ₹"), _("Overtime worked but not paid in any salary month.")),
    "reimbursements": (_("Reimbursements ₹"), _("Travel, phone or other expenses the person paid for the business.")),
    "leave_day_rate": (_("Pay for one day of leave ₹"), _("PayCore uses (Basic + DA) ÷ 26.")),
    "gratuity": (_("Gratuity ₹"), ""),
    "notice_pay": (_("Pay in place of notice ₹"),
                   _("If the business ended the job without the notice period, the pay for those days.")),
    "other_earnings": (_("Other payments ₹"), ""),
    "advance_recovery": (_("Advance still to be recovered ₹"), ""),
    "notice_recovery": (_("Notice period not served ₹"),
                        _("If the person left without serving the notice period, the pay for the days not served.")),
    "tds": (_("Income tax (TDS) ₹"), _("Tax to cut on this settlement, if any.")),
    "other_deductions": (_("Other deductions ₹"), ""),
}


class SettlementForm(ModelErrorsOnPage, IndianDatesMixin, forms.ModelForm):
    class Meta:
        model = Settlement
        fields = ["statement_date", "bonus", "incentive", "overtime", "reimbursements", "leave_days",
                  "leave_day_rate", "gratuity", "notice_pay", "other_earnings", "other_earnings_note",
                  "advance_recovery", "notice_recovery", "tds", "other_deductions", "other_deductions_note",
                  "remarks"]
        widgets = {"remarks": forms.Textarea(attrs={"rows": 2})}

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        for name, (label, help_text) in MONEY.items():
            self.fields[name] = whole_rupees(label, required=False, help_text=help_text)
        self.fields["leave_days"] = DaysField(required=False, label=_("Leave days paid out"))
        self.fields["gratuity"].help_text = self.instance.gratuity_working
        left = outstanding_advances(self.instance.company, self.instance.employee)
        self.fields["advance_recovery"].help_text = _("Still outstanding on the person's advances: ₹%(left)s.") % {
            "left": indian_format(left)}
        self.outstanding = left

    def clean(self):
        data = super().clean()
        for name in list(MONEY) + ["leave_days"]:
            if data.get(name) is None and name not in self.errors:
                data[name] = 0
        if data.get("other_earnings") and not data.get("other_earnings_note"):
            self.add_error("other_earnings_note", _("Write what the other payments are for."))
        if data.get("other_deductions") and not data.get("other_deductions_note"):
            self.add_error("other_deductions_note", _("Write what the other deductions are for."))
        if data.get("advance_recovery") and data["advance_recovery"] > self.outstanding:
            self.add_error("advance_recovery", _("Only ₹%(left)s of advance is still outstanding.")
                           % {"left": indian_format(self.outstanding)})
        return data

    def save(self, commit=True):
        settlement = super().save(commit=False)
        settlement.leave_encashment = engine.rupee(settlement.leave_days * settlement.leave_day_rate)
        settlement.add_up()
        if commit:
            settlement.save()
        return settlement


class SettleForm(IndianDatesMixin, forms.Form):
    paid_on = forms.DateField(label=_("Paid on"))
    payment_mode = forms.ChoiceField(label=_("Paid by"), choices=Settlement.PaymentMode.choices)
    payment_reference = forms.CharField(label=_("Cheque / UTR / reference number"), max_length=60, required=False)

    def __init__(self, *args, settlement=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.settlement = settlement
        if not self.is_bound:
            self.initial.setdefault("paid_on", timezone.localdate())
            mode = settlement.employee.payment_mode if settlement else ""
            if mode in dict(Settlement.PaymentMode.choices):
                self.initial.setdefault("payment_mode", mode)

    def clean_paid_on(self):
        value = self.cleaned_data["paid_on"]
        if value > timezone.localdate():
            raise ValidationError(_("The payment date cannot be in the future."))
        joined = self.settlement.employee.date_of_joining if self.settlement else None
        if joined and value < joined:
            raise ValidationError(_("The payment date cannot be before the date of joining (%(date)s).")
                                  % {"date": fmt_date(joined)})
        return value


SIGNED_TYPES = {"pdf": "application/pdf", "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png"}


class SignedCopyForm(forms.Form):
    file = forms.FileField(label=_("Signed statement (PDF, JPG or PNG)"),
                           help_text=_("A scan or a clear photo of the statement signed by the person. Up to 4 MB."))

    def clean_file(self):
        upload = self.cleaned_data["file"]
        ext = upload.name.rsplit(".", 1)[-1].lower() if "." in upload.name else ""
        if ext not in SIGNED_TYPES:
            raise ValidationError(_("Choose a PDF, JPG or PNG file."))
        if upload.size > getattr(settings, "MAX_SIGNED_COPY_BYTES", 4 * 1024 * 1024):
            raise ValidationError(_("The file is bigger than 4 MB. Scan it at a lower quality, or as a PDF."))
        head = upload.read(8)
        upload.seek(0)
        looks = {"pdf": head.startswith(b"%PDF"), "png": head.startswith(b"\x89PNG"),
                 "jpg": head.startswith(b"\xff\xd8"), "jpeg": head.startswith(b"\xff\xd8")}[ext]
        if not looks:
            raise ValidationError(_("This file does not look like a %(ext)s file.") % {"ext": ext.upper()})
        return upload
