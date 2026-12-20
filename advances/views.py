from decimal import Decimal

from django.contrib import messages
from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.db.models.functions import Coalesce
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.translation import gettext as _
from django.views.decorators.http import require_POST

from core.audit import audit
from core.formatting import add_months, fmt_date, indian_format, month_end, month_label
from core.tenancy import company_get, company_required, page
from employees.models import Employee
from payroll import service

from .forms import AdvanceForm, InstalmentForm
from .models import Advance


def _follow(request, employee, advance=None):
    """Bring the draft salary months up to date with this person's advances, and say what happened."""
    for item in service.follow_advances(request.company, employee):
        month = item["run"].month
        if item["problem"]:
            url = reverse("payroll:line_edit", args=[month, item["line"].pk])
            messages.warning(request, format_html(
                _("The advance cut of ₹{due} could not be put in {name}'s salary for {month}: {problem} "
                  "<a href=\"{url}\">Change the row for {month}</a>."),
                due=indian_format(item["due"]), name=employee.full_name, month=month_label(month),
                problem=item["problem"], url=url))
        elif item["due"]:
            messages.info(request, _("₹%(due)s advance is cut from %(name)s's salary for %(month)s.") % {
                "due": indian_format(item["due"]), "name": employee.full_name, "month": month_label(month)})
        elif item["changed"]:
            messages.info(request, _("No advance is cut from %(name)s's salary for %(month)s now.") % {
                "name": employee.full_name, "month": month_label(month)})
        if advance is not None and advance.date_given > month_end(month):
            messages.info(request, _("This advance was given on %(date)s, after %(month)s, so it is cut from the "
                                     "salary for %(next)s onwards.") % {
                "date": fmt_date(advance.date_given), "month": month_label(month),
                "next": month_label(add_months(month, 1))})
    if advance is not None and advance.status == Advance.Status.OPEN and not advance.monthly_installment:
        messages.warning(request, _("The monthly cut is ₹0, so nothing will be cut from salary. Set a monthly cut "
                                    "below when it should start."))


def _advances(request):
    return (Advance.objects.filter(company=request.company).select_related("employee")
            .annotate(recovered_sum=Coalesce(Sum("recoveries__amount"), Decimal("0"))))


@company_required
def advance_list(request):
    qs = _advances(request).order_by("-date_given", "-id")
    status = request.GET.get("status", "OPEN")
    fix = request.GET.get("fix", "")
    fix_label = ""
    if fix:
        from reports.fixes import fix_querysets

        fixes = fix_querysets(request.company, timezone.localdate())
        if fix in fixes:
            fix_label, fix_qs = fixes[fix]
            qs = qs.filter(pk__in=fix_qs.values("pk"))
    if status in ("OPEN", "CLOSED"):
        qs = qs.filter(status=status)
    rows = [{"adv": a, "recovered": a.recovered_sum, "outstanding": a.amount - a.recovered_sum} for a in qs]
    total = sum((r["outstanding"] for r in rows), Decimal("0"))
    return page(request, "advances/list.html", _("Advances"),
                _("Money given to staff before salary. It is cut from salary month by month."),
                rows=rows, status=status, total=total, fix=fix, fix_label=fix_label)


def _already_saved(request, token):
    """The advance this form already saved (the Save button pressed twice), or None."""
    if not token:
        return None
    return Advance.objects.filter(company=request.company, submit_token=token).first()


@company_required
def advance_add(request):
    initial = {"date_given": timezone.localdate()}
    if request.GET.get("employee", "").isdigit():
        emp = company_get(request, Employee, pk=int(request.GET["employee"]))
        initial["employee"] = emp.pk
    form = AdvanceForm(request.POST or None, company=request.company, initial=initial)
    if request.method == "POST":
        done = _already_saved(request, form.data.get("submit_token"))
        if done is not None:
            messages.info(request, _("This advance was already saved. It is shown below."))
            return redirect("advances:detail", pk=done.pk)
    if request.method == "POST" and form.is_valid():
        adv = form.save(commit=False)
        adv.created_by = request.user
        try:
            with transaction.atomic():
                adv.save()
        except IntegrityError:  # the same form sent twice at the same moment: the first one saved it
            done = _already_saved(request, adv.submit_token)
            if done is None:
                raise
            messages.info(request, _("This advance was already saved. It is shown below."))
            return redirect("advances:detail", pk=done.pk)
        audit(request, "advance.create", adv, {"employee": adv.employee.emp_code, "amount": adv.amount,
                                               "instalment": adv.monthly_installment})
        messages.success(request, _("Advance of ₹%(amount)s given to %(name)s. ₹%(cut)s will be cut every month.") % {
            "amount": indian_format(adv.amount), "name": adv.employee.full_name, "cut": indian_format(adv.monthly_installment)})
        _follow(request, adv.employee, adv)
        return redirect("advances:detail", pk=adv.pk)
    return page(request, "advances/form.html", _("Give advance"),
                _("Fill this form and press Save."), form=form)


@company_required
def advance_detail(request, pk):
    adv = company_get(request, Advance.objects.select_related("employee"), pk=pk)
    form = InstalmentForm(request.POST or None, initial={"monthly_installment": adv.monthly_installment})
    if request.method == "POST" and adv.status == Advance.Status.OPEN and form.is_valid():
        new = form.cleaned_data["monthly_installment"]
        if new > adv.outstanding:
            form.add_error("monthly_installment", _("The monthly cut cannot be more than what is still to be recovered."))
        else:
            old = adv.monthly_installment
            adv.monthly_installment = new
            adv.save(update_fields=["monthly_installment", "updated_at"])
            audit(request, "advance.instalment", adv, {"before": old, "after": new})
            messages.success(request, _("Monthly cut changed to ₹%(cut)s.") % {"cut": indian_format(new)})
            _follow(request, adv.employee, adv)
            return redirect("advances:detail", pk=adv.pk)
    recoveries = adv.recoveries.select_related("payroll_line__run").order_by("month")
    return page(request, "advances/detail.html",
                _("Advance — %(name)s") % {"name": adv.employee.full_name},
                _("What was given and what has been cut so far."), adv=adv, recoveries=recoveries, form=form,
                can_delete=not recoveries.exists())


@require_POST
@company_required
def advance_delete(request, pk):
    """Delete an advance given by mistake (for example saved twice). Only while nothing has been cut from it in a
    finalised month or a full and final settlement; the draft months are brought up to date."""
    adv = company_get(request, Advance.objects.select_related("employee"), pk=pk)
    if adv.recoveries.exists():
        messages.error(request, _("₹%(cut)s of this advance is already cut in a finalised month or a full and final "
                                  "settlement, so it cannot be deleted. Reopen that month first.") % {
            "cut": indian_format(adv.recovered)})
        return redirect("advances:detail", pk=adv.pk)
    employee = adv.employee
    audit(request, "advance.delete", adv, {"employee": employee.emp_code, "amount": adv.amount,
                                           "date_given": adv.date_given})
    adv.delete()
    messages.success(request, _("The advance of ₹%(amount)s given to %(name)s on %(date)s is deleted.") % {
        "amount": indian_format(adv.amount), "name": employee.full_name, "date": fmt_date(adv.date_given)})
    _follow(request, employee)
    return redirect("advances:list")
