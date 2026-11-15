from decimal import Decimal as D

from django import forms
from django.core.exceptions import ValidationError
from django.utils import timezone
from django.utils.translation import gettext_lazy as _

from core.forms import IndianDatesMixin

HALF = D("0.5")


def check_half_days(value, allow_negative=False):
    if value is None:
        return value
    if value % HALF:
        raise ValidationError(_("Use whole or half days, like 3 or 2.5."))
    if not allow_negative and value < 0:
        raise ValidationError(_("Cannot be a negative number."))
    if abs(value) > 365:
        raise ValidationError(_("This looks too big. Please check."))
    return value


class DaysField(forms.DecimalField):
    def __init__(self, allow_negative=False, **kwargs):
        self.allow_negative = allow_negative
        kwargs.setdefault("widget", forms.NumberInput(attrs={"step": "0.5", "inputmode": "decimal"}))
        super().__init__(max_digits=5, decimal_places=1, **kwargs)

    def to_python(self, value):
        if isinstance(value, str):
            value = value.replace(",", ".").strip()
        return super().to_python(value)

    def validate(self, value):
        super().validate(value)
        check_half_days(value, self.allow_negative)


class CorrectionForm(IndianDatesMixin, forms.Form):
    date = forms.DateField(label=_("Date"))
    days = DaysField(allow_negative=True, label=_("Days to add (use a minus sign to take away)"),
                     help_text=_("For example 2 adds two days of leave, -1.5 takes away one and a half days."))
    note = forms.CharField(label=_("Why"), max_length=200,
                           help_text=_("For example: leave given for Diwali, or a mistake in an earlier month."))

    def __init__(self, *args, employee=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.employee = employee
        if not self.is_bound:
            self.initial.setdefault("date", timezone.localdate())

    def clean_days(self):
        value = self.cleaned_data["days"]
        if value == 0:
            raise ValidationError(_("Write the number of days, other than 0."))
        return value

    def clean_date(self):
        value = self.cleaned_data["date"]
        if self.employee and value < self.employee.date_of_joining:
            raise ValidationError(_("The date cannot be before the date of joining."))
        return value
