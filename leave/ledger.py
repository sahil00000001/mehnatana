"""Leave balances, worked out from the records (nothing here is stored).

The leave year is January to December. For each person and year:

    opening   = the balance carried from the year before (at most the company's carry-forward limit)
  + earned    = by the company's rule, from the finalised salary months of the year:
                  1 day for every 20 days present (Labour Code), or
                  a fixed number of days a year, earned month by month for the days employed
  + added     = balances brought forward from before PayCore, and corrections (LeaveEntry)
  − taken     = the Paid leave days of the finalised salary months of the year
  − paid out  = leave encashed in a full and final settlement
  = balance at the end of the year (what is above the carry-forward limit lapses).

Only finalised months count: a draft month can still change. Months worked out by take-home have paid days
calculated from the amount, not attendance; they are counted as written and marked in the reports.
"""
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_FLOOR, Decimal as D

from django.utils import timezone

from payroll import engine
from payroll.models import PayrollLine, PayrollRun

from .models import LeaveEntry

ZERO = D("0")
HALF = D("0.5")


def half_days_down(value):
    """Leave is counted in half days, rounded down."""
    return (D(value) / HALF).to_integral_value(rounding=ROUND_FLOOR) * HALF


@dataclass
class YearLeave:
    year: int
    opening: D = ZERO
    earned: D = ZERO
    added: D = ZERO
    taken: D = ZERO
    paid_out: D = ZERO
    days_worked: D = ZERO
    months: int = 0
    take_home_months: int = 0
    entries: list = field(default_factory=list)
    limit: int | None = None

    @property
    def balance(self):
        return self.opening + self.earned + self.added - self.taken - self.paid_out

    @property
    def carried(self):
        """Balance carried into the next year."""
        if self.limit is not None and self.balance > self.limit:
            return D(self.limit)
        return self.balance

    @property
    def lapsed(self):
        return self.balance - self.carried


def keeps_balances(company):
    return company.leave_rule != company.LeaveRule.NONE


def rule_label(company):
    if company.leave_rule == company.LeaveRule.FIXED:
        return f"{company.leave_days_per_year} days a year, earned month by month"
    return company.get_leave_rule_display()


def _earned(company, lines):
    rule = company.leave_rule
    if rule == company.LeaveRule.PER_20_DAYS:
        return half_days_down(int(sum((l.present for l in lines), ZERO) / 20))
    if rule == company.LeaveRule.FIXED:
        share = ZERO
        for l in lines:
            m = l.run.month
            emp = l.employee
            start, end = engine.employed_span(m.year, m.month, emp.date_of_joining, emp.date_of_leaving)
            employed = (end - start).days + 1 if start and end and end >= start else 0
            share += D(employed) / D(engine.days_in_month(m.year, m.month))
        return half_days_down(D(company.leave_days_per_year) * share / 12)
    return ZERO


def first_year(company, employees):
    years = [company.payroll_start_month.year]
    ids = [e.pk for e in employees]
    entry = LeaveEntry.objects.filter(company=company, employee_id__in=ids).order_by("date").first()
    if entry:
        years.append(entry.date.year)
    line = (PayrollLine.objects.filter(company=company, employee_id__in=ids).select_related("run")
            .order_by("run__month").first())
    if line:
        years.append(line.run.month.year)
    return min(years)


def ledgers(company, employees, last_year):
    """{employee id: [YearLeave from the first year to last_year]} for the given people."""
    employees = list(employees)
    ids = [e.pk for e in employees]
    start = min(first_year(company, employees), last_year)
    lines = defaultdict(lambda: defaultdict(list))
    for line in (PayrollLine.objects.filter(company=company, employee_id__in=ids,
                                            run__status=PayrollRun.Status.FINALISED,
                                            run__month__lte=date(last_year, 12, 1))
                 .select_related("run", "employee").order_by("run__month")):
        lines[line.employee_id][line.run.month.year].append(line)
    entries = defaultdict(lambda: defaultdict(list))
    for e in LeaveEntry.objects.filter(company=company, employee_id__in=ids, date__lte=date(last_year, 12, 31)):
        entries[e.employee_id][e.date.year].append(e)
    limit = company.leave_carry_forward_limit
    out = {}
    for emp in employees:
        years, carried = [], ZERO
        for year in range(start, last_year + 1):
            y_lines, y_entries = lines[emp.pk][year], entries[emp.pk][year]
            y = YearLeave(year=year, opening=carried, limit=limit, entries=y_entries, months=len(y_lines))
            y.earned = _earned(company, y_lines)
            y.taken = sum((l.paid_leave for l in y_lines), ZERO)
            y.days_worked = sum((l.present for l in y_lines), ZERO)
            y.take_home_months = sum(1 for l in y_lines if l.take_home is not None)
            y.added = sum((e.days for e in y_entries if e.kind != LeaveEntry.Kind.ENCASHED), ZERO)
            y.paid_out = -sum((e.days for e in y_entries if e.kind == LeaveEntry.Kind.ENCASHED), ZERO)
            if not keeps_balances(company):
                y.opening = y.earned = ZERO
            years.append(y)
            carried = y.carried if keeps_balances(company) else ZERO
        out[emp.pk] = years
    return out


def year_of(company, employee, year):
    return ledgers(company, [employee], year)[employee.pk][-1]


def balance_on_leaving(company, employee):
    """Leave balance on the last working day (the year it falls in, finalised months only)."""
    day = employee.date_of_leaving or timezone.localdate()
    return year_of(company, employee, day.year).balance
