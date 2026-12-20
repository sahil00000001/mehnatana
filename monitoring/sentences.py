"""Audit log entries as plain sentences for the daily report.

Only employee codes and names, months, counts, amounts and the *names* of changed fields are used. The values in
"changes", "before", "after", "values" and "inputs" are never read, so a PAN, Aadhaar, bank account, mobile number
or password can never reach an email.
"""
from datetime import date

from django.apps import apps
from django.core.exceptions import FieldDoesNotExist

from core.formatting import indian_format, month_label

MAX_FIELDS = 5


def _model(label):
    try:
        return apps.get_model(label) if label else None
    except (LookupError, ValueError):
        return None


def _object(entry):
    model = _model(entry.object_type)
    if model is None or not entry.object_id:
        return None
    try:
        return model._default_manager.filter(pk=entry.object_id).first()
    except (ValueError, TypeError):
        return None


def _employee(entry, details):
    """'Ramesh Kumar (S001)' from the entry's object or its emp code; the code alone if the person is gone."""
    from employees.models import Employee

    obj = _object(entry)
    emp = obj if isinstance(obj, Employee) else getattr(obj, "employee", None)
    code = details.get("employee")
    if emp is None and code and entry.company_id:
        emp = Employee.objects.filter(company_id=entry.company_id, emp_code=code).first()
    if emp is not None:
        return f"{emp.full_name} ({emp.emp_code})"
    return str(code) if code else "an employee"


def _month(value):
    try:
        return month_label(date.fromisoformat(str(value)[:10]))
    except (TypeError, ValueError):
        return "a month"


def _money(value):
    try:
        return f"₹{indian_format(value)}"
    except (TypeError, ValueError, ArithmeticError):
        return "an amount"


def _count(value, one, many):
    n = len(value) if isinstance(value, (list, tuple)) else value
    try:
        n = int(n)
    except (TypeError, ValueError):
        return many
    return f"{n} {one if n == 1 else many}"


def _field_label(model, name):
    if model is not None:
        try:
            label = str(model._meta.get_field(name).verbose_name)
            return label if any(c.isupper() for c in label) else label.capitalize()
        except FieldDoesNotExist:
            pass
    return name.replace("_", " ").capitalize()


def _fields(entry, details, model_label=None):
    """Names of the changed fields only, e.g. 'PAN, Bank account and 2 more'."""
    changes = details.get("changes")
    if not isinstance(changes, dict) or not changes:
        return ""
    model = _model(model_label or entry.object_type)
    names = [_field_label(model, name) for name in changes]
    shown = ", ".join(names[:MAX_FIELDS])
    if len(names) > MAX_FIELDS:
        shown += f" and {len(names) - MAX_FIELDS} more"
    return shown


def _with_fields(text, fields):
    return f"{text}: {fields}" if fields else text


def _letter_type(value):
    from letters.models import LetterType

    try:
        return str(LetterType(value).label)
    except ValueError:
        return "letter"


def _company_name(entry):
    obj = _object(entry)
    return getattr(obj, "trade_name", None) or "a company"


def _admin_object(entry):
    model = _model(entry.object_type)
    return str(model._meta.verbose_name) if model is not None else "a rate table row"


def describe(entry):
    d = entry.details if isinstance(entry.details, dict) else {}
    a = entry.action
    emp = lambda: _employee(entry, d)  # noqa: E731 - only looked up when the sentence needs it
    month = _month(d.get("month"))

    rules = {
        "payroll.upload": lambda: f"Entered salary for {month} ({_count(d.get('employees'), 'employee', 'employees')})",
        "payroll.finalise": lambda: (f"Finalised salary for {month} ({_count(d.get('employees'), 'employee', 'employees')}"
                                     + (f", net pay {_money(d['net_pay'])}" if d.get("net_pay") is not None else "") + ")"),
        "payroll.reopen": lambda: f"Reopened salary for {month}" + (f" (reason: {str(d['reason'])[:80]})"
                                                                     if d.get("reason") else ""),
        "payroll.delete_month": lambda: f"Deleted the salary month {month}",
        "payroll.payment": lambda: (f"Marked {_count(d.get('employees'), 'employee', 'employees')} as paid for {month}"
                                    + (f" ({_money(d['amount'])})" if d.get("amount") is not None else "")),
        "payroll.payment_undo": lambda: f"Marked {_count(d.get('employees'), 'employee', 'employees')} as not paid for {month}",
        "payroll.line_edit": lambda: f"Changed the {month} salary line of {emp()}",
        "payroll.esi_correction": lambda: f"Corrected employee ESI for {month} ({_count(d.get('employees'), 'employee', 'employees')})",
        "payroll.refresh": lambda: f"Worked out the draft month {month} again with the latest calculation",
        "employee.create": lambda: f"Added employee {emp()}" + (" from Excel" if d.get("source") == "upload" else ""),
        "employee.update": lambda: _with_fields(f"Updated {emp()}", _fields(entry, d, "employees.Employee")),
        "employee.upload": lambda: (f"Uploaded the employee list ({d.get('added', 0)} added, {d.get('updated', 0)} "
                                    f"updated)"),
        "employee.relieve": lambda: f"Recorded the date of leaving of {emp()}",
        "employee.change_leaving": lambda: f"Changed the date of leaving of {emp()}",
        "employee.undo_relieve": lambda: f"Removed the date of leaving of {emp()}",
        "employee.inactive": lambda: f"Made {emp()} inactive",
        "employee.active": lambda: f"Made {emp()} active again",
        "salary.revise": lambda: (f"Revised the salary of {emp()} from {_month(d.get('from'))}"
                                  + (f": {_money(d['old_gross'])} → {_money(d['new_gross'])}"
                                     if d.get("old_gross") is not None and d.get("new_gross") is not None else "")),
        "advance.create": lambda: (f"Gave an advance of {_money(d.get('amount'))} to {emp()}"
                                   + (f" ({_money(d['instalment'])} a month)" if d.get("instalment") else "")),
        "advance.instalment": lambda: f"Changed the monthly advance cut of {emp()}",
        "advance.delete": lambda: f"Deleted an advance of {_money(d.get('amount'))} given to {emp()}",
        "leave.opening": lambda: f"Saved opening leave balances ({_count(d.get('changed'), 'change', 'changes')})",
        "leave.correct": lambda: f"Corrected the leave of {emp()}",
        "leave.delete": lambda: f"Removed a leave entry of {emp()}",
        "settlement.start": lambda: f"Started the full and final settlement of {emp()}",
        "settlement.edit": lambda: f"Edited the full and final settlement of {emp()}",
        "settlement.work_out": lambda: f"Worked out the full and final settlement of {emp()} again",
        "settlement.settle": lambda: (f"Settled the full and final of {emp()}"
                                      + (f" ({_money(d['net_payable'])})" if d.get("net_payable") is not None else "")),
        "settlement.reopen": lambda: f"Reopened the full and final settlement of {emp()}",
        "settlement.delete": lambda: f"Deleted the full and final settlement of {emp()}",
        "settlement.signed_copy": lambda: f"Saved the signed full and final settlement of {emp()}",
        "letter.issue": lambda: f"Issued an {_letter_type(d.get('letter_type'))} to {emp()}".replace("an Relieving",
                                                                                                   "a Relieving"),
        "letter.template_edit": lambda: (f"Restored the original {_letter_type(d.get('letter_type'))} text"
                                         if d.get("reset") else
                                         f"Edited the {_letter_type(d.get('letter_type'))} text"),
        "settings.company": lambda: _with_fields("Changed the company details", _fields(entry, d, "companies.Company")),
        "settings.payroll": lambda: _with_fields("Changed the payroll rules", _fields(entry, d, "companies.Company")),
        "settings.sheet_checks": lambda: "Changed the attendance sheet checks",
        "settings.leave": lambda: _with_fields("Changed the leave rules", _fields(entry, d, "companies.Company")),
        "settings.payslip": lambda: "Changed the payslip design",
        "opening_balance.save": lambda: f"Saved the opening balance of {emp()} for {d.get('tax_year', 'the year')}",
        "opening_balance.upload": lambda: f"Uploaded opening balances ({_count(d.get('rows'), 'row', 'rows')})",
        "minimum_wage.save": lambda: f"Saved minimum wages for {d.get('state', 'a state')} from {d.get('from', '?')}",
        "minimum_wage.delete": lambda: f"Removed minimum wages for {d.get('state', 'a state')} from {d.get('from', '?')}",
        "company.add": lambda: f"Added the company {_company_name(entry)}",
        "company.switch_on": lambda: f"Switched on {_company_name(entry)}",
        "company.switch_off": lambda: f"Switched off {_company_name(entry)}",
        "admin.add": lambda: f"Added {_admin_object(entry)} in the rate tables",
        "admin.change": lambda: _with_fields(f"Changed {_admin_object(entry)} in the rate tables", _fields(entry, d)),
        "admin.delete": lambda: f"Deleted {_admin_object(entry)} from the rate tables",
        "designation.create": lambda: f"Added the designation {d.get('name', '')}".rstrip(),
        "designation.update": lambda: "Changed a designation",
        "department.create": lambda: f"Added the department {d.get('name', '')}".rstrip(),
        "department.update": lambda: "Changed a department",
        "password.change": lambda: "Changed the login password",
    }
    rule = rules.get(a)
    if rule is None:
        return a.replace(".", ": ").replace("_", " ").capitalize()
    return rule()


# Many entries of one kind in a day (an Excel upload of 50 people) read better as one line.
PLURALS = {
    "employee.create": "Added {n} employees",
    "employee.update": "Updated {n} employees",
    "salary.revise": "Revised the salary of {n} employees",
    "payroll.line_edit": "Changed {n} salary lines",
    "advance.create": "Gave {n} advances",
    "leave.correct": "Corrected leave {n} times",
    "opening_balance.save": "Saved {n} opening balances",
    "letter.issue": "Issued {n} letters",
}
GROUP_FROM = 4


def summarise(entries):
    """Sentences for one company's entries, in time order, grouping 4 or more of a kind into one line."""
    by_action = {}
    for entry in entries:
        by_action.setdefault(entry.action, []).append(entry)
    lines, done = [], set()
    for entry in entries:
        group = by_action[entry.action]
        if len(group) >= GROUP_FROM:
            if entry.action in done:
                continue
            done.add(entry.action)
            codes = [c for c in (e.details.get("employee") if isinstance(e.details, dict) else None for e in group) if c]
            if not codes and group[0].object_type == "employees.Employee":
                codes = [_employee(e, {}).rsplit("(", 1)[-1].rstrip(")") for e in group]
            head = PLURALS.get(entry.action, "{first} and {more} more like it").format(
                n=len(group), first=describe(group[0]), more=len(group) - 1)
            sample = ", ".join(codes[:5]) + (f", +{len(codes) - 5} more" if len(codes) > 5 else "")
            lines.append(f"{head} ({sample})" if sample else head)
        else:
            lines.append(describe(entry))
    return lines
