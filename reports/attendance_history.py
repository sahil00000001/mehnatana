"""
Attendance for any months (one month, a year, a financial year, any range), and each person's complete
attendance and leave history. Former staff are included. Read from the stored salary months only: nothing is
recalculated. Draft months are shown and marked, because they can still change; months worked out by take-home
are marked too, because their paid days are calculated from the amount paid, not from attendance.
"""
import re
from collections import defaultdict
from datetime import date
from decimal import Decimal as D

from django.utils import timezone
from django.utils.translation import gettext as _

from core.formatting import add_months, month_label, month_short, month_start
from core.tenancy import company_get, company_required, page
from employees.models import Department, Employee
from employees.rules import STAFF_CHOICES, filter_staff
from excel_io.common import add_table_sheet, as_number, table_workbook, xlsx_response
from leave import ledger
from leave.models import LeaveEntry
from payroll import engine
from payroll.models import PayrollLine, PayrollRun

ZERO = D("0")
DAY_FIELDS = ["present", "paid_leave", "week_off_holiday", "lop", "paid_days", "ot_hours"]
MAX_MONTHS = 120


def _month(value):
    match = re.fullmatch(r"(\d{4})-(\d{1,2})", value or "")
    if not match:
        return None
    year, month = int(match.group(1)), int(match.group(2))
    if not (2000 <= year <= 2100 and 1 <= month <= 12):
        return None
    return date(year, month, 1)


def month_range(request):
    """?from=YYYY-MM&to=YYYY-MM; default: January of this year to this month."""
    today = timezone.localdate()
    start = _month(request.GET.get("from")) or date(today.year, 1, 1)
    end = _month(request.GET.get("to")) or month_start(today)
    if end < start:
        start, end = end, start
    if (end.year - start.year) * 12 + end.month - start.month >= MAX_MONTHS:
        start = add_months(end, -(MAX_MONTHS - 1))
    return start, end


def quick_ranges(today):
    this_month = month_start(today)
    fy = today.year if today.month >= 4 else today.year - 1
    return [
        (_("This month"), this_month, this_month),
        (_("Last month"), add_months(this_month, -1), add_months(this_month, -1)),
        (_("This year"), date(today.year, 1, 1), date(today.year, 12, 1)),
        (_("Last year"), date(today.year - 1, 1, 1), date(today.year - 1, 12, 1)),
        (_("This financial year"), date(fy, 4, 1), date(fy + 1, 3, 1)),
    ]


def employed_days(line):
    m, emp = line.run.month, line.employee
    start, end = engine.employed_span(m.year, m.month, emp.date_of_joining, emp.date_of_leaving)
    return (end - start).days + 1 if start and end and end >= start else 0


def month_row(line, weekly_off):
    m, emp = line.run.month, line.employee
    return {
        "month": m, "line": line, "draft": not line.run.is_final, "take_home": line.take_home is not None,
        "days_in_month": line.days_in_month,
        "employed": employed_days(line),
        "working_days": engine.working_days_employed(m.year, m.month, emp.date_of_joining, emp.date_of_leaving,
                                                     weekly_off),
        **{f: getattr(line, f) for f in DAY_FIELDS},
    }


def add_up(rows):
    totals = {f: sum((r[f] for r in rows), ZERO) for f in DAY_FIELDS}
    totals["working_days"] = sum(r["working_days"] for r in rows)
    totals["employed"] = sum(r["employed"] for r in rows)
    totals["month_count"] = len(rows)
    return totals


def _lines(company, start, end, employee_ids):
    return (PayrollLine.objects.filter(company=company, employee_id__in=employee_ids, run__month__gte=start,
                                       run__month__lte=end)
            .select_related("run", "employee", "employee__designation", "employee__department")
            .order_by("employee__emp_code", "run__month"))


# ---------------------------------------------------------------- everyone, any months
@company_required
def attendance_report(request):
    company = request.company
    today = timezone.localdate()
    start, end = month_range(request)
    staff = request.GET.get("staff") if request.GET.get("staff") in dict(STAFF_CHOICES) else "all"
    dept = request.GET.get("dept", "")
    chosen = request.GET.get("employee", "")
    people = filter_staff(Employee.objects.filter(company=company), staff, today)
    if dept.isdigit() and len(dept) < 10:
        people = people.filter(department_id=int(dept))
    everyone = list(Employee.objects.filter(company=company).order_by("emp_code"))
    person = None
    if chosen.isdigit() and len(chosen) < 10:
        person = next((e for e in everyone if e.pk == int(chosen)), None)
        if person:
            people = Employee.objects.filter(pk=person.pk)
    weekly_off = company.weekly_off
    by_person = defaultdict(list)
    for line in _lines(company, start, end, list(people.values_list("pk", flat=True))):
        by_person[line.employee_id].append(month_row(line, weekly_off))
    rows = []
    for emp_id, months in by_person.items():
        emp = months[0]["line"].employee
        rows.append({"emp": emp, "months": months, **add_up(months),
                     "drafts": sum(1 for m in months if m["draft"]),
                     "take_home": sum(1 for m in months if m["take_home"])})
    rows.sort(key=lambda r: r["emp"].emp_code)
    totals = add_up([m for r in rows for m in r["months"]])
    months = []
    m = start
    while m <= end:
        months.append(m)
        m = add_months(m, 1)
    runs = {r.month: r for r in PayrollRun.objects.filter(company=company, month__gte=start, month__lte=end)}
    drafts = [mm for mm in months if mm in runs and not runs[mm].is_final]
    missing = [mm for mm in months if mm not in runs and mm <= month_start(today)]
    if request.GET.get("format") == "xlsx":
        return xlsx_response(_report_workbook(company, start, end, months, rows, totals),
                             f"{company.code}_attendance_{start:%Y-%m}_to_{end:%Y-%m}.xlsx")
    period = month_label(start) if start == end else _("%(start)s to %(end)s") % {
        "start": month_label(start), "end": month_label(end)}
    return page(
        request, "reports/attendance_history.html", _("Attendance report"),
        _("Days present, absent and on leave for any month or year. Choose the months and who to show, then press "
          "Show. Download it as Excel."),
        rows=rows, totals=totals, start=start, end=end, period=period, staff=staff, staff_choices=STAFF_CHOICES,
        dept=dept, departments=Department.objects.filter(company=company), everyone=everyone, person=person,
        chosen=chosen, drafts=drafts, missing=missing, quick=quick_ranges(today), single=start == end,
    )


def _report_workbook(company, start, end, months, rows, totals):
    headers = ["Emp No.", "Name", "Designation", "Department", "Date of Joining", "Date of Leaving", "Months",
               "Working Days", "Present", "Paid Leave", "Weekly Off + Holidays", "Absent (LOP)", "Paid Days",
               "OT Hours"]
    body = [[r["emp"].emp_code, r["emp"].full_name, str(r["emp"].designation), str(r["emp"].department or ""),
             r["emp"].date_of_joining, r["emp"].date_of_leaving, r["month_count"], r["working_days"]]
            + [as_number(r[f]) for f in DAY_FIELDS] for r in rows]
    total = ["", "Total", "", "", "", "", "", totals["working_days"]] + [as_number(totals[f]) for f in DAY_FIELDS]
    title = f"Attendance {month_short(start)}" + ("" if start == end else f" to {month_short(end)}")
    wb = table_workbook(title[:31], headers, body, totals=total,
                        widths={"Name": 24, "Designation": 18, "Department": 16, "Date of Joining": 14,
                                "Date of Leaving": 14, "Weekly Off + Holidays": 12})
    for row in wb.active.iter_rows(min_row=2, max_row=len(body) + 1):
        row[4].number_format = row[5].number_format = "DD-MM-YYYY"

    detail_headers = ["Emp No.", "Name", "Month", "Status", "Days in Month", "Working Days", "Present", "Paid Leave",
                      "Weekly Off + Holidays", "Absent (LOP)", "Paid Days", "OT Hours", "Note"]
    detail = []
    for r in rows:
        for m in r["months"]:
            note = []
            if m["draft"]:
                note.append("Draft: can still change")
            if m["take_home"]:
                note.append("Paid days calculated from take-home")
            if m["line"].remarks:
                note.append(m["line"].remarks)
            detail.append([r["emp"].emp_code, r["emp"].full_name, month_short(m["month"]),
                           "Draft" if m["draft"] else "Finalised", m["days_in_month"], m["working_days"]]
                          + [as_number(m[f]) for f in DAY_FIELDS] + ["; ".join(note)])
    add_table_sheet(wb, "Month by month", detail_headers, detail, widths={"Name": 24, "Note": 36})

    if len(months) > 1:
        heads = ["Emp No.", "Name"] + [month_short(m) for m in months] + ["Total"]
        for field, sheet in (("present", "Present by month"), ("lop", "Absent by month"),
                             ("paid_leave", "Leave by month")):
            grid = []
            for r in rows:
                by_month = {m["month"]: m[field] for m in r["months"]}
                cells = [by_month.get(m) for m in months]
                grid.append([r["emp"].emp_code, r["emp"].full_name] + [as_number(c) for c in cells]
                            + [as_number(sum((c for c in cells if c is not None), ZERO))])
            add_table_sheet(wb, sheet, heads, grid, widths={"Name": 24})
    return wb


# ---------------------------------------------------------------- one person, every year
def history_years(emp, first_line_month):
    today = timezone.localdate()
    first = min([emp.date_of_joining.year] + ([first_line_month.year] if first_line_month else []))
    last = min(today.year, emp.date_of_leaving.year) if emp.date_of_leaving else today.year
    last = max(last, first)
    return list(range(last, first - 1, -1))


@company_required
def employee_history(request, pk):
    company = request.company
    emp = company_get(request, Employee.objects.select_related("designation", "department"), pk=pk)
    weekly_off = company.weekly_off
    all_rows = [month_row(line, weekly_off) for line in
                PayrollLine.objects.filter(company=company, employee=emp).select_related("run", "employee")
                .order_by("run__month")]
    years = history_years(emp, all_rows[0]["month"] if all_rows else None)
    value = request.GET.get("year", "")
    year = int(value) if value.isdigit() and int(value) in years else years[0]
    leave_years = {y.year: y for y in ledger.ledgers(company, [emp], years[0])[emp.pk]}
    by_year = defaultdict(list)
    for r in all_rows:
        by_year[r["month"].year].append(r)
    year_rows = []
    for y in years:
        totals = add_up(by_year[y])
        year_rows.append({"year": y, **totals, "leave": leave_years.get(y),
                          "drafts": sum(1 for r in by_year[y] if r["draft"])})
    if request.GET.get("format") == "xlsx":
        return xlsx_response(_history_workbook(company, emp, all_rows, year_rows),
                             f"{company.code}_{emp.emp_code}_attendance_and_leave.xlsx")
    rows = by_year[year]
    entries = (LeaveEntry.objects.filter(company=company, employee=emp, date__year=year)
               .select_related("settlement").order_by("date", "id"))
    return page(
        request, "reports/employee_history.html",
        _("Attendance and leave — %(name)s") % {"name": emp.full_name},
        _("Every month this person was in the salary sheet, and their leave, year by year. Choose a year, or "
          "download the whole history as Excel."),
        emp=emp, year=year, years=years, rows=rows, totals=add_up(rows), year_rows=year_rows,
        leave=leave_years.get(year), keeps=ledger.keeps_balances(company), rule=ledger.rule_label(company),
        entries=entries, limit=company.leave_carry_forward_limit,
    )


def _history_workbook(company, emp, all_rows, year_rows):
    headers = ["Month", "Status", "Days in Month", "Working Days", "Present", "Paid Leave", "Weekly Off + Holidays",
               "Absent (LOP)", "Paid Days", "OT Hours", "Note"]
    body = []
    for m in all_rows:
        note = []
        if m["draft"]:
            note.append("Draft: can still change")
        if m["take_home"]:
            note.append("Paid days calculated from take-home")
        if m["line"].remarks:
            note.append(m["line"].remarks)
        body.append([month_short(m["month"]), "Draft" if m["draft"] else "Finalised", m["days_in_month"],
                     m["working_days"]] + [as_number(m[f]) for f in DAY_FIELDS] + ["; ".join(note)])
    totals = add_up(all_rows)
    wb = table_workbook(f"{emp.emp_code} attendance"[:31], headers, body, widths={"Note": 36},
                        totals=["Total", "", "", totals["working_days"]] + [as_number(totals[f]) for f in DAY_FIELDS]
                        + [""])
    leave_headers = ["Year", "Months", "Present", "Paid Leave", "Absent (LOP)", "Paid Days", "Leave From Last Year",
                     "Leave Earned", "Added / Corrected", "Leave Taken", "Paid Out", "Leave Balance"]
    leave_rows = []
    for y in sorted(year_rows, key=lambda r: r["year"]):
        lv = y["leave"]
        leave_rows.append([y["year"], y["month_count"], as_number(y["present"]), as_number(y["paid_leave"]),
                           as_number(y["lop"]), as_number(y["paid_days"])]
                          + ([as_number(getattr(lv, f)) for f in ("opening", "earned", "added", "taken", "paid_out",
                                                                   "balance")] if lv else [""] * 6))
    add_table_sheet(wb, "By year", leave_headers, leave_rows)
    entries = [[e.date, e.get_kind_display(), as_number(e.days), e.note]
               for e in LeaveEntry.objects.filter(company=company, employee=emp).order_by("date", "id")]
    add_table_sheet(wb, "Leave entries", ["Date", "Kind", "Days", "Note"], entries, widths={"Note": 40})
    for row in wb.worksheets[-1].iter_rows(min_row=2, max_row=len(entries) + 1):
        row[0].number_format = "DD-MM-YYYY"
    person = [["Emp No.", emp.emp_code], ["Name", emp.full_name], ["Designation", str(emp.designation)],
              ["Department", str(emp.department or "")], ["Date of Joining", emp.date_of_joining],
              ["Date of Leaving", emp.date_of_leaving or ""], ["Reason for Leaving", emp.get_leaving_reason_display()],
              ["Leave rule", ledger.rule_label(company)]]
    add_table_sheet(wb, "Person", ["Detail", "Value"], person, widths={"Detail": 20, "Value": 40})
    for row in wb.worksheets[-1].iter_rows(min_row=2):
        if hasattr(row[1].value, "year"):
            row[1].number_format = "DD-MM-YYYY"
    return wb
