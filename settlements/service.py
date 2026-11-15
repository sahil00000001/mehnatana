"""Full and final settlement: what PayCore works out, and settling / reopening.

PayCore fills in what it can read from the records; the owner types the rest and can change any amount:
- salary not paid yet: net pay of the finalised months not marked paid (Salary payments page);
- gratuity (Code on Social Security, 2020): 15 days' wages for every completed year of service, and for a last
  part year of more than six months; wages = monthly wages ÷ 26. Due after 5 years of continuous service; for a
  fixed-term employee after 1 year; on death without the 5 years. At most ₹20,00,000;
- leave encashment: the leave balance on the last working day × one day's pay (Basic + DA ÷ 26);
- advance still to be recovered: what is outstanding on the person's advances.
"""
from datetime import timedelta
from decimal import Decimal as D

from django.db import transaction
from django.utils import timezone
from django.utils.translation import gettext as _

from advances.models import Advance, AdvanceRecovery
from core.audit import audit
from core.formatting import add_months, fmt_date, indian_format, month_label, month_start, plain_number
from leave import ledger
from leave.models import LeaveEntry
from payroll import engine
from payroll.models import PayrollLine, PayrollRun
from statutory.rates import value_on

from .models import Settlement

ZERO = D("0")
GRATUITY_CEILING = D("2000000")
DAYS_FOR_ONE_MONTH = D("26")


class SettlementError(Exception):
    pass


# ---------------------------------------------------------------- service and wages
def add_years(day, years):
    try:
        return day.replace(year=day.year + years)
    except ValueError:  # 29 February
        return day.replace(year=day.year + years, day=28)


def service_length(doj, dol):
    """(completed years, extra months, years counted for gratuity). A last part year counts if it is more than six
    months."""
    years = dol.year - doj.year - ((dol.month, dol.day) < (doj.month, doj.day))
    years = max(years, 0)
    anniversary = add_years(doj, years)
    after = dol + timedelta(days=1)
    months = (after.year - anniversary.year) * 12 + after.month - anniversary.month - (after.day < anniversary.day)
    counted = years + (1 if after > add_months(anniversary, 6) else 0)
    return years, max(months, 0), counted


def service_ymd(doj, dol):
    """Length of service as (years, months, days), counting both the joining day and the last working day."""
    after = dol + timedelta(days=1)
    years, months, days = after.year - doj.year, after.month - doj.month, after.day - doj.day
    if days < 0:  # borrow the days of the month before
        months -= 1
        days += (after.replace(day=1) - timedelta(days=1)).day
    if months < 0:
        years -= 1
        months += 12
    if years < 0:
        return 0, 0, 0
    return years, months, days


def monthly_wages(company, emp, on):
    """Wages for one month on the day: Basic + DA (+ other allowance), never less than half of the monthly salary
    (the Labour Code's 50% rule). With the minimum-wage split, Basic is the minimum wage (or the salary, if lower).
    Returns (wages, how)."""
    from companies.models import Company, MinimumWage

    rev = emp.structure_on(on)
    if rev is None:
        return ZERO, _("no salary in the profile")
    min_pct = value_on("CODE_WAGE_MIN_PCT", on) or D("50")
    if company.amount_paid_mode == Company.AmountPaid.GROSS:
        monthly = rev.gross
        rates = MinimumWage.in_force(company.state, month_start(on))
        minimum = rates.for_skill(emp.skill_category) if rates else None
        basic = min(monthly, minimum) if minimum else monthly
        structure = engine.Structure(basic=basic, incentive=monthly - basic)
    else:
        structure = engine.Structure(rev.basic, rev.da, rev.hra, rev.conveyance, rev.other_allowance)
    wages = engine.rupee(engine.code_wages(structure.wage_part(), structure.gross(), min_pct))
    how = _("Basic + DA ₹%(wage)s of the monthly salary ₹%(gross)s") % {
        "wage": indian_format(structure.wage_part()), "gross": indian_format(structure.gross())}
    if wages > structure.wage_part():
        how += _(", raised to %(pct)s%% of it by the Labour Code") % {"pct": plain_number(min_pct)}
    return wages, how


def work_out_gratuity(company, emp):
    """(amount, explanation)."""
    dol = emp.date_of_leaving
    years, months, counted = service_length(emp.date_of_joining, dol)
    length = _("%(y)s years and %(m)s months") % {"y": years, "m": months}
    fixed_term = emp.employment_type == emp.EmploymentType.FIXED_TERM
    died = emp.leaving_reason == emp.LeavingReason.DECEASED
    if years < 5 and not died and not (fixed_term and years >= 1):
        why = (_("a fixed-term employee needs 1 year") if fixed_term else _("gratuity is due after 5 years"))
        return ZERO, _("Not due: service of %(length)s (%(why)s).") % {"length": length, "why": why}
    wages, how = monthly_wages(company, emp, dol)
    amount = engine.rupee(wages * 15 * counted / DAYS_FOR_ONE_MONTH)
    text = _("Service %(length)s: %(n)s years counted. Monthly wages ₹%(wages)s (%(how)s). ₹%(wages)s × 15 ÷ 26 × "
             "%(n)s = ₹%(amount)s.") % {"length": length, "n": counted, "wages": indian_format(wages), "how": how,
                                       "amount": indian_format(amount)}
    if amount > GRATUITY_CEILING:
        amount = GRATUITY_CEILING
        text += " " + _("Limited to ₹20,00,000.")
    if emp.leaving_reason in (emp.LeavingReason.TERMINATED, emp.LeavingReason.ABSCONDING):
        text += " " + _("If the person was dismissed for misconduct that caused loss, the law allows it to be held "
                        "back in part or in full: change the amount if so.")
    return amount, text


def leave_day_rate(company, emp):
    wages, _how = monthly_wages(company, emp, emp.date_of_leaving)
    rev = emp.structure_on(emp.date_of_leaving)
    if rev is None:
        return ZERO
    from companies.models import Company

    basic_da = wages if company.amount_paid_mode == Company.AmountPaid.GROSS else rev.basic + rev.da
    return engine.rupee(basic_da / DAYS_FOR_ONE_MONTH)


# ---------------------------------------------------------------- salary and advances
def unpaid_lines(company, emp):
    return [l for l in PayrollLine.objects.filter(company=company, employee=emp,
                                                  run__status=PayrollRun.Status.FINALISED)
            .select_related("run").order_by("run__month") if l.pending > 0]


def draft_months(company, emp):
    return list(PayrollLine.objects.filter(company=company, employee=emp, run__status=PayrollRun.Status.DRAFT)
                .order_by("run__month").values_list("run__month", flat=True))


def outstanding_advances(company, emp):
    return sum((a.outstanding for a in Advance.objects.filter(company=company, employee=emp,
                                                              status=Advance.Status.OPEN)), ZERO)


def refresh_salary(settlement):
    lines = unpaid_lines(settlement.company, settlement.employee)
    settlement.salary_months = [{"line": l.pk, "month": l.run.month.isoformat(), "amount": str(l.pending)}
                                for l in lines]
    settlement.pending_salary = sum((l.pending for l in lines), ZERO)


def work_out(settlement):
    """Fill in (again) everything PayCore can read from the records. The owner's own amounts are kept."""
    company, emp = settlement.company, settlement.employee
    refresh_salary(settlement)
    settlement.gratuity, settlement.gratuity_working = work_out_gratuity(company, emp)
    if ledger.keeps_balances(company):
        settlement.leave_days = max(ledger.balance_on_leaving(company, emp), ZERO)
    else:
        settlement.leave_days = ZERO
    settlement.leave_day_rate = leave_day_rate(company, emp)
    settlement.leave_encashment = engine.rupee(settlement.leave_days * settlement.leave_day_rate)
    settlement.advance_recovery = outstanding_advances(company, emp)
    settlement.add_up()


def start(company, emp, user, request=None):
    if not emp.date_of_leaving:
        raise SettlementError(_("Set the date of leaving first."))
    settlement = Settlement(company=company, employee=emp, statement_date=timezone.localdate(), created_by=user)
    work_out(settlement)
    settlement.save()
    audit(request, "settlement.start", settlement, {"employee": emp.emp_code}, company=company)
    return settlement


def notes(settlement):
    """Things the owner should know before settling."""
    company, emp = settlement.company, settlement.employee
    out = []
    drafts = draft_months(company, emp)
    if drafts:
        out.append(_("%(months)s is not finalised yet. Finalise it first: its salary is then added here.")
                   % {"months": ", ".join(month_label(m) for m in drafts)})
    last_month = month_start(emp.date_of_leaving)
    if not PayrollLine.objects.filter(company=company, employee=emp, run__month=last_month).exists() \
            and last_month >= company.payroll_start_month:
        out.append(_("There is no salary for %(month)s (the month of leaving) in PayCore yet. Work out that month "
                     "first, or write the salary under Other payments.") % {"month": month_label(last_month)})
    if emp.date_of_leaving > timezone.localdate():
        out.append(_("The date of leaving (%(date)s) is still to come.") % {"date": fmt_date(emp.date_of_leaving)})
    return out


def settle_blockers(settlement):
    out = []
    if settlement.is_settled:
        out.append(_("It is already settled."))
    if not settlement.employee.date_of_leaving:
        out.append(_("The person has no date of leaving."))
    drafts = draft_months(settlement.company, settlement.employee)
    if drafts:
        out.append(_("%(months)s is not finalised yet. Finalise it first, so that its salary is in the settlement.")
                   % {"months": ", ".join(month_label(m) for m in drafts)})
    return out


def settle(settlement, paid_on, payment_mode, reference, user, request=None):
    """Mark the salary months in it paid, recover the advances, record the leave paid out, and lock it."""
    with transaction.atomic():
        settlement = Settlement.objects.select_for_update().get(pk=settlement.pk)
        problems = settle_blockers(settlement)
        if problems:
            raise SettlementError(problems[0])
        refresh_salary(settlement)  # the months may have been marked paid meanwhile
        settlement.add_up()
        company, emp = settlement.company, settlement.employee
        for item in settlement.salary_months:
            line = PayrollLine.objects.select_for_update().get(pk=item["line"], company=company)
            line.paid_amount, line.paid_on = line.net_pay, paid_on
            line.save(update_fields=["paid_amount", "paid_on", "updated_at"])
        remaining = settlement.advance_recovery
        if remaining > outstanding_advances(company, emp):
            raise SettlementError(_("The advance to recover (₹%(amount)s) is more than what is still outstanding "
                                    "(₹%(left)s).") % {"amount": indian_format(remaining),
                                                       "left": indian_format(outstanding_advances(company, emp))})
        for adv in (Advance.objects.select_for_update().filter(company=company, employee=emp,
                                                              status=Advance.Status.OPEN).order_by("date_given", "id")):
            if remaining <= 0:
                break
            take = min(adv.outstanding, remaining)
            if take <= 0:
                continue
            AdvanceRecovery.objects.create(company=company, advance=adv, settlement=settlement,
                                           month=month_start(paid_on), amount=take, created_by=user)
            remaining -= take
            adv.refresh_status()
        if settlement.leave_days > 0:
            LeaveEntry.objects.create(company=company, employee=emp, date=emp.date_of_leaving,
                                      days=-settlement.leave_days, kind=LeaveEntry.Kind.ENCASHED,
                                      note=_("Full and final settlement"), settlement=settlement, created_by=user)
        settlement.status = Settlement.Status.SETTLED
        settlement.paid_on, settlement.payment_mode, settlement.payment_reference = paid_on, payment_mode, reference
        settlement.settled_at, settlement.settled_by = timezone.now(), user
        settlement.save()
        audit(request, "settlement.settle", settlement, {
            "employee": emp.emp_code, "paid_on": str(paid_on), "net_payable": settlement.net_payable,
            "salary_months": [i["month"] for i in settlement.salary_months]}, company=company)
    return settlement


def reopen(settlement, user, request=None):
    """Take back what settling did. The amounts are kept; the signed copy too."""
    with transaction.atomic():
        settlement = Settlement.objects.select_for_update().get(pk=settlement.pk)
        if not settlement.is_settled:
            raise SettlementError(_("It is not settled."))
        for item in settlement.salary_months:
            line = PayrollLine.objects.filter(pk=item["line"], company=settlement.company,
                                              paid_on=settlement.paid_on).first()
            if line:
                line.paid_amount, line.paid_on = ZERO, None
                line.save(update_fields=["paid_amount", "paid_on", "updated_at"])
        recoveries = AdvanceRecovery.objects.filter(settlement=settlement)
        advance_ids = set(recoveries.values_list("advance_id", flat=True))
        recoveries.delete()
        for adv in Advance.objects.filter(pk__in=advance_ids):
            adv.refresh_status()
        LeaveEntry.objects.filter(settlement=settlement).delete()
        settlement.status = Settlement.Status.DRAFT
        settlement.settled_at = settlement.settled_by = None
        settlement.save()
        audit(request, "settlement.reopen", settlement, {"employee": settlement.employee.emp_code},
              company=settlement.company)
    return settlement


def settled_with_salary_of(run):
    """Settled settlements that paid salary of this month (it cannot be reopened or deleted while they stand)."""
    ids = set(run.lines.values_list("pk", flat=True))
    return [s for s in Settlement.objects.filter(company=run.company, status=Settlement.Status.SETTLED)
            .select_related("employee") if any(item["line"] in ids for item in s.salary_months)]


# ---------------------------------------------------------------- attendance and leave on the statement
def attendance_and_leave(settlement):
    """Days worked, on leave and absent (finalised salary months), and the leave account on the last working day.

    year: the leave year of leaving (January to the last working day); service: every month in PayCore."""
    company, emp = settlement.company, settlement.employee
    dol = emp.date_of_leaving
    lines = list(PayrollLine.objects.filter(company=company, employee=emp, run__status=PayrollRun.Status.FINALISED)
                 .select_related("run").order_by("run__month"))

    def add_up(chosen):
        return {"months": len(chosen), "present": sum((l.present for l in chosen), ZERO),
                "paid_leave": sum((l.paid_leave for l in chosen), ZERO),
                "week_off_holiday": sum((l.week_off_holiday for l in chosen), ZERO),
                "lop": sum((l.lop for l in chosen), ZERO), "paid_days": sum((l.paid_days for l in chosen), ZERO)}

    year_lines = [l for l in lines if l.run.month.year == dol.year]
    out = {"year": dol.year, "this_year": add_up(year_lines), "service": add_up(lines),
           "first_month": lines[0].run.month if lines else None, "keeps": ledger.keeps_balances(company)}
    y = ledger.year_of(company, emp, dol.year)
    paid_out_here = -sum((e.days for e in LeaveEntry.objects.filter(settlement=settlement)), ZERO)
    on_leaving = y.balance + paid_out_here  # before this settlement paid any of it out
    out["leave"] = {"opening": y.opening, "earned": y.earned, "added": y.added, "taken": y.taken,
                    "on_leaving": on_leaving, "paid_out": settlement.leave_days,
                    "left": on_leaving - settlement.leave_days}
    return out
