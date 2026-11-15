"""Leave records: balances of everyone for a year, balances brought in from before PayCore, corrections."""
from datetime import date
from decimal import Decimal as D

from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect
from django.utils import timezone
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.audit import audit
from core.formatting import fmt_date, plain_number
from core.tenancy import company_get, company_required, page
from employees.models import Employee
from employees.rules import STAFF_CHOICES, filter_staff
from excel_io.common import as_number, table_workbook, xlsx_response
from payroll.models import PayrollRun

from . import ledger
from .forms import CorrectionForm, DaysField
from .models import LeaveEntry


def year_choices(company):
    today = timezone.localdate()
    first = min(company.payroll_start_month.year, today.year)
    return list(range(today.year, first - 1, -1))


def _year(request, company):
    choices = year_choices(company)
    value = request.GET.get("year", "")
    return int(value) if value.isdigit() and int(value) in choices else choices[0], choices


def draft_months(company, year):
    return list(PayrollRun.objects.filter(company=company, status=PayrollRun.Status.DRAFT, month__year=year)
                .order_by("month").values_list("month", flat=True))


@company_required
def balances(request):
    company = request.company
    year, years = _year(request, company)
    staff = request.GET.get("staff") if request.GET.get("staff") in dict(STAFF_CHOICES) else "working"
    people = list(filter_staff(Employee.objects.filter(company=company, date_of_joining__lte=date(year, 12, 31)),
                               staff, timezone.localdate()).select_related("designation"))
    by_person = ledger.ledgers(company, people, year)
    rows = [{"emp": emp, "y": by_person[emp.pk][-1]} for emp in people]
    keeps = ledger.keeps_balances(company)
    totals = {f: sum((getattr(r["y"], f) for r in rows), D("0"))
              for f in ("opening", "earned", "added", "taken", "paid_out", "balance")}
    if request.GET.get("format") == "xlsx":
        headers = ["Emp No.", "Name", "Designation", "Date of Joining", "Date of Leaving", "From Last Year",
                   "Earned", "Added / Corrected", "Taken", "Paid Out", "Balance", "Days Present"]
        body = [[r["emp"].emp_code, r["emp"].full_name, str(r["emp"].designation), r["emp"].date_of_joining,
                 r["emp"].date_of_leaving]
                + [as_number(getattr(r["y"], f)) for f in ("opening", "earned", "added", "taken", "paid_out",
                                                          "balance", "days_worked")] for r in rows]
        wb = table_workbook(f"Leave {year}", headers, body, widths={"Name": 24, "Designation": 18},
                            totals=["", "Total", "", "", ""] + [as_number(totals[f]) for f in
                                                               ("opening", "earned", "added", "taken", "paid_out",
                                                                "balance")] + [""])
        for row in wb.active.iter_rows(min_row=2, max_row=len(body) + 1):
            row[3].number_format = row[4].number_format = "DD-MM-YYYY"
        return xlsx_response(wb, f"{company.code}_leave_{year}.xlsx")
    return page(request, "leave/balances.html", _("Leave records — %(year)s") % {"year": year},
                _("Leave earned, taken and left for each person, January to December. Leave taken comes from the "
                  "Paid leave column of each finalised month."),
                rows=rows, totals=totals, year=year, years=years, staff=staff, staff_choices=STAFF_CHOICES,
                keeps=keeps, rule=ledger.rule_label(company), drafts=draft_months(company, year),
                limit=company.leave_carry_forward_limit, past=year < timezone.localdate().year)


def opening_date(company, year):
    start = company.payroll_start_month
    return start if start.year == year else date(year, 1, 1)


@company_required
def opening(request):
    """Leave balances brought in from before PayCore, for everyone in one go."""
    company = request.company
    years = year_choices(company)
    value = request.POST.get("year") or request.GET.get("year") or ""
    year = int(value) if value.isdigit() and int(value) in years else company.payroll_start_month.year
    if year not in years:
        year = years[-1]
    on = opening_date(company, year)
    people = list(Employee.objects.filter(company=company, date_of_joining__lte=date(year, 12, 31))
                  .exclude(date_of_leaving__lt=date(year, 1, 1)))
    saved = {e.employee_id: e for e in LeaveEntry.objects.filter(company=company, kind=LeaveEntry.Kind.OPENING,
                                                                  date__year=year)}
    field = DaysField(required=False)
    rows, errors = [], 0
    for emp in people:
        entry = saved.get(emp.pk)
        row = {"emp": emp, "name": f"days_{emp.pk}", "value": plain_number(entry.days) if entry else "",
               "error": ""}
        if request.method == "POST":
            row["value"] = request.POST.get(row["name"], "").strip()
            try:
                row["days"] = field.clean(row["value"])
            except Exception as exc:  # ValidationError: shown next to the person
                row["error"] = " ".join(getattr(exc, "messages", [str(exc)]))
                errors += 1
        rows.append(row)
    if request.method == "POST" and not errors:
        changed = 0
        with transaction.atomic():
            for row in rows:
                emp, days, entry = row["emp"], row.get("days"), saved.get(row["emp"].pk)
                if not days:
                    if entry:
                        entry.delete()
                        changed += 1
                    continue
                if entry and entry.days == days:
                    continue
                if entry:
                    entry.days, entry.date = days, on
                    entry.save(update_fields=["days", "date", "updated_at"])
                else:
                    LeaveEntry.objects.create(company=company, employee=emp, date=on, days=days,
                                              kind=LeaveEntry.Kind.OPENING, note=_("Balance before PayCore"),
                                              created_by=request.user)
                changed += 1
            audit(request, "leave.opening", None, {"year": year, "changed": changed})
        messages.success(request, _("Leave balances on %(date)s saved (%(n)s changed).")
                         % {"date": fmt_date(on), "n": changed})
        return redirect(f"{_url('leave:balances')}?year={year}")
    return page(request, "leave/opening.html", _("Leave balances before PayCore"),
                _("Write the leave each person had on %(date)s, from your old records. Leave it empty for 0.")
                % {"date": fmt_date(on)},
                rows=rows, year=year, years=years, on=on, errors=errors)


def _url(name, *args):
    from django.urls import reverse

    return reverse(name, args=args)


@company_required
def correct(request, emp_id):
    company = request.company
    emp = company_get(request, Employee, pk=emp_id)
    form = CorrectionForm(request.POST or None, employee=emp)
    if request.method == "POST" and form.is_valid():
        entry = LeaveEntry.objects.create(company=company, employee=emp, date=form.cleaned_data["date"],
                                          days=form.cleaned_data["days"], kind=LeaveEntry.Kind.ADJUSTMENT,
                                          note=form.cleaned_data["note"], created_by=request.user)
        audit(request, "leave.correct", entry, {"employee": emp.emp_code, "days": entry.days, "note": entry.note})
        messages.success(request, _("%(days)s days of leave %(how)s for %(name)s.") % {
            "days": plain_number(abs(entry.days)), "how": _("added") if entry.days > 0 else _("taken away"),
            "name": emp.full_name})
        return redirect(f"{_url('reports:employee_history', emp.pk)}?year={entry.date.year}#leave")
    return page(request, "leave/correct.html", _("Correct leave — %(name)s") % {"name": emp.full_name},
                _("Add or take away days of leave, with the reason. Leave taken is read from the attendance "
                  "sheet; use this only for what is not there."), form=form, emp=emp)


@require_POST
@company_required
def delete_entry(request, entry_id):
    entry = company_get(request, LeaveEntry, pk=entry_id)
    year, emp = entry.date.year, entry.employee
    if entry.settlement_id:
        messages.error(request, _("This leave was paid out in the full and final settlement. Reopen the "
                                  "settlement to change it."))
    else:
        audit(request, "leave.delete", entry, {"employee": emp.emp_code, "days": entry.days, "kind": entry.kind})
        entry.delete()
        messages.success(request, _("The leave entry of %(date)s is removed.") % {"date": fmt_date(entry.date)})
    return redirect(f"{_url('reports:employee_history', emp.pk)}?year={year}#leave")
