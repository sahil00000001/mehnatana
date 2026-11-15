"""Full and final settlement screens: start, fill, print the statement, settle, upload the signed copy."""
from datetime import date
from decimal import Decimal as D

from django.contrib import messages
from django.db import IntegrityError
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.translation import gettext as _
from django.utils.translation import gettext_lazy
from django.views.decorators.http import require_POST

from core.audit import audit, diff, snapshot
from core.formatting import fmt_date, indian_format, month_label, plain_number
from core.tenancy import company_get, company_required, page
from core.views import _send_private_file
from employees.models import Employee
from payroll import engine

from . import service
from .forms import SettleForm, SettlementForm, SignedCopyForm
from .models import DEDUCTIONS, EARNINGS, Settlement

LABELS = {
    "pending_salary": gettext_lazy("Salary not paid yet"),
    "bonus": gettext_lazy("Bonus"),
    "incentive": gettext_lazy("Incentive"),
    "overtime": gettext_lazy("Overtime"),
    "reimbursements": gettext_lazy("Reimbursements"),
    "leave_encashment": gettext_lazy("Leave encashment"),
    "gratuity": gettext_lazy("Gratuity"),
    "notice_pay": gettext_lazy("Pay in place of notice"),
    "other_earnings": gettext_lazy("Other payments"),
    "advance_recovery": gettext_lazy("Advance recovered"),
    "notice_recovery": gettext_lazy("Notice period not served"),
    "tds": gettext_lazy("Income tax (TDS)"),
    "other_deductions": gettext_lazy("Other deductions"),
}


def _items(settlement, fields):
    rows = []
    for f in fields:
        amount = getattr(settlement, f)
        detail = ""
        if f == "pending_salary" and settlement.salary_months:
            detail = ", ".join(f"{month_label(date.fromisoformat(i['month']))} ₹{indian_format(D(i['amount']))}"
                               for i in settlement.salary_months)
        elif f == "leave_encashment" and settlement.leave_days:
            detail = _("%(days)s days × ₹%(rate)s") % {"days": plain_number(settlement.leave_days),
                                                       "rate": indian_format(settlement.leave_day_rate)}
        elif f == "gratuity" and amount:
            detail = settlement.gratuity_working
        elif f == "other_earnings":
            detail = settlement.other_earnings_note
        elif f == "other_deductions":
            detail = settlement.other_deductions_note
        rows.append({"key": f, "label": LABELS[f], "amount": amount, "detail": detail})
    return rows


def _settlement(request, pk):
    return company_get(request, Settlement.objects.select_related("employee", "employee__designation"), pk=pk)


@company_required
def index(request):
    company = request.company
    settlements = list(Settlement.objects.filter(company=company).select_related("employee")
                       .order_by("status", "-statement_date"))
    done = {s.employee_id for s in settlements}
    waiting = [e for e in Employee.objects.filter(company=company, date_of_leaving__isnull=False)
               .order_by("-date_of_leaving") if e.pk not in done]
    return page(request, "settlements/index.html", _("Full and final settlements"),
                _("Everyone who has left: their settlement, or a button to start one."),
                settlements=settlements, waiting=waiting)


@company_required
def for_employee(request, emp_id):
    """Open the person's settlement, or start one."""
    emp = company_get(request, Employee, pk=emp_id)
    existing = emp.settlements.first()
    if existing:
        return redirect("settlements:detail", pk=existing.pk)
    if request.method == "POST":
        if not emp.date_of_leaving:
            messages.error(request, _("Set the date of leaving first."))
            return redirect("employees:detail", pk=emp.pk)
        try:
            settlement = service.start(request.company, emp, request.user, request=request)
        except IntegrityError:  # started twice at the same moment
            return redirect("settlements:for_employee", emp_id=emp.pk)
        messages.success(request, _("PayCore has filled in what it can work out. Check each amount, add the rest "
                                    "and press Save."))
        return redirect("settlements:detail", pk=settlement.pk)
    return page(request, "settlements/start.html", _("Full and final settlement — %(name)s") % {"name": emp.full_name},
                _("One statement of everything still owed to and by the person who left. The person signs it."),
                emp=emp)


@company_required
def detail(request, pk):
    settlement = _settlement(request, pk)
    form = None
    if not settlement.is_settled:
        before = (settlement.pending_salary, settlement.salary_months)
        service.refresh_salary(settlement)  # months may have been finalised or paid since
        if (settlement.pending_salary, settlement.salary_months) != before:
            settlement.add_up()
            settlement.save()
        form = SettlementForm(request.POST or None, instance=settlement)
        if request.method == "POST" and form.is_valid():
            old = snapshot(Settlement.objects.get(pk=settlement.pk))
            settlement = form.save()
            audit(request, "settlement.edit", settlement, {"changes": diff(old, snapshot(settlement))})
            messages.success(request, _("Saved. Net amount: ₹%(net)s.") % {"net": indian_format(settlement.net_payable)})
            return redirect("settlements:detail", pk=settlement.pk)
    emp = settlement.employee
    return page(request, "settlements/detail.html", _("Full and final settlement — %(name)s") % {"name": emp.full_name},
                _("Check each amount and press Save. Then print the statement, pay, and press Settle."),
                s=settlement, emp=emp, form=form, notes=service.notes(settlement),
                earnings=_items(settlement, EARNINGS), deductions=_items(settlement, DEDUCTIONS),
                settle_form=SettleForm(settlement=settlement), blockers=service.settle_blockers(settlement),
                signed_form=SignedCopyForm(), length=service.service_ymd(emp.date_of_joining, emp.date_of_leaving),
                att=service.attendance_and_leave(settlement))


@require_POST
@company_required
def work_out_again(request, pk):
    settlement = _settlement(request, pk)
    if settlement.is_settled:
        messages.error(request, _("It is settled. Reopen it first."))
    else:
        service.work_out(settlement)
        settlement.save()
        audit(request, "settlement.work_out", settlement, {"employee": settlement.employee.emp_code})
        messages.success(request, _("Salary, gratuity, leave and advance are worked out again from the records. "
                                    "Your other amounts are kept."))
    return redirect("settlements:detail", pk=settlement.pk)


@require_POST
@company_required
def settle(request, pk):
    settlement = _settlement(request, pk)
    form = SettleForm(request.POST, settlement=settlement)
    if not form.is_valid():
        for errors in form.errors.values():
            for e in errors:
                messages.error(request, e)
        return redirect("settlements:detail", pk=settlement.pk)
    try:
        settlement = service.settle(settlement, form.cleaned_data["paid_on"], form.cleaned_data["payment_mode"],
                                    form.cleaned_data["payment_reference"], request.user, request=request)
    except service.SettlementError as exc:
        messages.error(request, str(exc))
        return redirect("settlements:detail", pk=settlement.pk)
    text = _("Settled on %(date)s: ₹%(net)s.") % {"date": fmt_date(settlement.paid_on),
                                                  "net": indian_format(abs(settlement.net_payable))}
    if settlement.salary_months:
        text += " " + _("The salary months in it are marked paid.")
    messages.success(request, text)
    if not settlement.signed_copy:
        messages.info(request, _("Print the statement, get it signed by the person, and upload the signed copy."))
    return redirect("settlements:detail", pk=settlement.pk)


@require_POST
@company_required
def reopen(request, pk):
    settlement = _settlement(request, pk)
    try:
        service.reopen(settlement, request.user, request=request)
    except service.SettlementError as exc:
        messages.error(request, str(exc))
    else:
        messages.success(request, _("Reopened. The salary months are marked not paid again, and the advance "
                                    "recovered and the leave paid out are taken back."))
    return redirect("settlements:detail", pk=settlement.pk)


@require_POST
@company_required
def delete(request, pk):
    settlement = _settlement(request, pk)
    if settlement.is_settled:
        messages.error(request, _("A settled settlement cannot be deleted. Reopen it first."))
        return redirect("settlements:detail", pk=settlement.pk)
    emp = settlement.employee
    audit(request, "settlement.delete", settlement, {"employee": emp.emp_code})
    if settlement.signed_copy:
        settlement.signed_copy.delete(save=False)
    settlement.delete()
    messages.success(request, _("The draft settlement of %(name)s is deleted.") % {"name": emp.full_name})
    return redirect("employees:detail", pk=emp.pk)


@require_POST
@company_required
def upload_signed(request, pk):
    settlement = _settlement(request, pk)
    form = SignedCopyForm(request.POST, request.FILES)
    if not form.is_valid():
        for errors in form.errors.values():
            for e in errors:
                messages.error(request, e)
        return redirect("settlements:detail", pk=settlement.pk)
    upload = form.cleaned_data["file"]
    if settlement.signed_copy:
        settlement.signed_copy.delete(save=False)
    settlement.signed_copy.save(upload.name, upload, save=False)
    settlement.signed_uploaded_at = timezone.now()
    settlement.save(update_fields=["signed_copy", "signed_uploaded_at", "updated_at"])
    audit(request, "settlement.signed_copy", settlement, {"employee": settlement.employee.emp_code,
                                                          "file": settlement.signed_copy.name})
    messages.success(request, _("The signed copy is saved with the settlement."))
    return redirect("settlements:detail", pk=settlement.pk)


@company_required
def signed_copy(request, pk):
    settlement = _settlement(request, pk)
    ext = settlement.signed_copy.name.rsplit(".", 1)[-1] if settlement.signed_copy else "pdf"
    name = f"{request.company.code}_{settlement.employee.emp_code}_full_and_final_signed.{ext}"
    return _send_private_file(settlement.signed_copy, download_name=name)


@company_required
def statement(request, pk):
    settlement = _settlement(request, pk)
    emp = settlement.employee
    net = settlement.net_payable
    years, months, days = service.service_ymd(emp.date_of_joining, emp.date_of_leaving)
    return page(request, "settlements/statement.html",
                _("Full and final settlement — %(name)s") % {"name": emp.full_name},
                s=settlement, emp=emp, company=request.company,
                earnings=[i for i in _items(settlement, EARNINGS) if i["amount"]],
                deductions=[i for i in _items(settlement, DEDUCTIONS) if i["amount"]],
                net=abs(net), owes=net < 0, words=engine.amount_in_words(abs(net)), years=years, months=months,
                days=days, att=service.attendance_and_leave(settlement),
                back_url=reverse("settlements:detail", args=[settlement.pk]))
