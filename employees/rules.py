"""Small rules about employees that need the statutory tables."""
import re

from core.formatting import add_months, month_end, month_start
from payroll import engine
from statutory.rates import value_on


def default_eps_member(date_of_birth, date_of_joining, structure):
    """README §4.4: EPS yes if PF wages at joining are within the PF ceiling and age is under 58."""
    ceiling = value_on("PF_WAGE_CEILING", date_of_joining)
    min_pct = value_on("CODE_WAGE_MIN_PCT", date_of_joining) or 0
    max_age = value_on("EPS_MAX_AGE", date_of_joining) or 58
    if ceiling is None:
        return True
    wages = engine.code_wages(structure.wage_part(), structure.gross(), min_pct)
    young = date_of_birth is None or engine.age_on(date_of_birth, date_of_joining) < int(max_age)
    return engine.rupee(wages) <= ceiling and young


def first_revision_month(company, date_of_joining):
    """The first salary structure starts in the joining month, or the first app month if they joined earlier."""
    return max(month_start(date_of_joining), company.payroll_start_month)


def next_emp_code(company):
    from .models import Employee

    numbers = []
    for code in Employee.objects.filter(company=company).values_list("emp_code", flat=True):
        match = re.fullmatch(r"E(\d+)", code)
        if match:
            numbers.append(int(match.group(1)))
    return f"E{(max(numbers) + 1) if numbers else 1:03d}"


def code_locked(employee):
    """Emp code cannot change once a finalised month contains the employee."""
    return employee.payroll_lines.filter(run__status="FINALISED").exists()


def finalised_after(employee, month):
    """Finalised months after `month` in which this employee was paid."""
    return employee.payroll_lines.filter(run__status="FINALISED", run__month__gt=month_start(month))


def finalised_month_after(company, day):
    """The first finalised salary month after the month of `day`, or None (blocks Remove date of leaving)."""
    from payroll.models import PayrollRun

    return (PayrollRun.objects.filter(company=company, status=PayrollRun.Status.FINALISED,
                                      month__gt=month_start(day)).order_by("month").first())


def leaving_date_problem(employee, day):
    """Why `day` cannot be saved as the person's date of leaving (last working day), or None if it can.

    The same rules apply on the Date of leaving page and in the employee Excel upload. A finalised month is
    never changed, so the date must agree with the months already finalised:
    - not before the date of joining;
    - not before a later finalised month in which the person was paid;
    - in a finalised month, not before the days the person was paid for;
    - when an earlier date is moved later, no month from the old date to the new one may be finalised (the
      person was left out of those months).
    """
    import math
    from datetime import timedelta

    from django.utils.translation import gettext as _

    from core.formatting import fmt_date, month_label, plain_number
    from payroll.models import PayrollRun

    if day < employee.date_of_joining:
        return _("The date of leaving cannot be before the date of joining (%(date)s).") % {
            "date": fmt_date(employee.date_of_joining)}
    if employee.status == employee.Status.INACTIVE and employee.inactive_from and day >= employee.inactive_from:
        # Relieving ends "inactive", so a later date would put the person back into those months' salary.
        return _("%(name)s is inactive from %(month)s (left out of the salary). Choose a date of leaving before "
                 "%(month)s, or make them active first.") % {"name": employee.first_name,
                                                              "month": month_label(employee.inactive_from)}
    if employee.pk and day != employee.date_of_leaving and settled_settlement(employee):
        return _("The full and final settlement is settled with the date of leaving %(date)s. Reopen the "
                 "settlement first.") % {"date": fmt_date(employee.date_of_leaving)}
    old = employee.date_of_leaving if employee.pk else None
    if old and day > old:
        # The month of the old date changes only if the person did not work to its end.
        first = month_start(old) if old < month_end(old) else add_months(month_start(old), 1)
        locked = (PayrollRun.objects.filter(company=employee.company, status=PayrollRun.Status.FINALISED,
                                            month__gte=first, month__lte=month_start(day))
                  .order_by("month").first())
        if locked:
            return _("%(month)s is finalised with the old date of leaving (%(old)s). Reopen %(month)s first to "
                     "move the date later.") % {"month": locked.label, "old": fmt_date(old)}
    if not employee.pk:
        return None
    paid_later = finalised_after(employee, day).select_related("run").order_by("run__month").first()
    if paid_later:
        return _("%(name)s was paid in %(month)s, which is finalised. The date of leaving cannot be before that "
                 "month.") % {"name": employee.first_name, "month": paid_later.run.label}
    paid_that_month = (employee.payroll_lines.filter(run__status="FINALISED", run__month=month_start(day))
                       .select_related("run").first())
    first_day = max(month_start(day), employee.date_of_joining)
    if paid_that_month and paid_that_month.paid_days > (day - first_day).days + 1:
        earliest = first_day + timedelta(days=math.ceil(paid_that_month.paid_days) - 1)
        return _("%(month)s is finalised and paid %(name)s for %(paid)s days. Choose a date of leaving on or "
                 "after %(day)s, or reopen %(month)s first.") % {
                     "month": paid_that_month.run.label, "name": employee.first_name,
                     "paid": plain_number(paid_that_month.paid_days), "day": fmt_date(earliest)}
    return None


def month_of_leaving_paid(employee, day):
    """True if the month of `day` is finalised with this person in it (their last salary is already worked out)."""
    return employee.payroll_lines.filter(run__status="FINALISED", run__month=month_start(day)).exists()


from django.utils.translation import gettext_lazy as _lazy  # noqa: E402

STAFF_CHOICES = [("working", _lazy("Working now")), ("left", _lazy("Left")), ("all", _lazy("Everyone"))]


def filter_staff(queryset, staff, today):
    """working: no date of leaving, or one still to come; left: the date of leaving has passed; all: everyone."""
    from django.db.models import Q

    if staff == "working":
        return queryset.filter(Q(date_of_leaving__isnull=True) | Q(date_of_leaving__gte=today))
    if staff == "left":
        return queryset.filter(date_of_leaving__lt=today)
    return queryset


def settled_settlement(employee):
    """The person's full and final settlement, if it is settled (it fixes the date of leaving)."""
    return employee.settlements.filter(status="SETTLED").first()
