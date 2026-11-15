"""One-off correction (15-11-2026): employee ESI in months worked out by take-home was a fixed ₹158 a person.

Finalised months: each take-home person gets the correct ESI (0.75% of their ESI wages, rounded up, as on the ESIC
portal) and an incentive adjusted so their take-home stays exactly the same. Paid days, Basic, ESI wages, PF and
taxes are kept as filed. Draft months are worked out again with the current rules.
"""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from companies.models import Company
from core.formatting import indian_format
from payroll import service
from payroll.models import PayrollRun

ZERO = service.ZERO


class DryRun(Exception):
    pass


def challan(run):
    t = run.totals()
    return t["esi_wage"], t["ee_esi"], t["er_esi_challan"], t["esi_challan"]


def rupees(value):
    return "Rs " + indian_format(value)


class Command(BaseCommand):
    help = ("Correct employee ESI of months worked out by take-home (it was a fixed Rs 158 a person): finalised "
            "months keep their days, wages and take-home; draft months are worked out again.")

    def add_arguments(self, parser):
        parser.add_argument("--company", action="append", default=[], metavar="CODE",
                            help="Only this company (repeat for more). Default: every company.")
        parser.add_argument("--dry-run", action="store_true", help="Only show what would change.")

    def handle(self, *args, company, dry_run, **options):
        companies = Company.objects.order_by("code")
        if company:
            codes = [c.upper() for c in company]
            companies = companies.filter(code__in=codes)
            unknown = sorted(set(codes) - set(companies.values_list("code", flat=True)))
            if unknown:
                raise CommandError(f"No company with code {', '.join(unknown)}.")
        out = self.stdout.write
        try:
            with transaction.atomic():
                skipped_any = self.correct(companies, out)
                if dry_run:
                    raise DryRun
        except DryRun:
            out("DRY RUN: nothing was changed.")
            return
        out("Done." + (" Some people were left unchanged: see above." if skipped_any else ""))

    def correct(self, companies, out):
        skipped_any = False
        for comp in companies:
            runs = PayrollRun.objects.filter(company=comp, lines__take_home__isnull=False).distinct().order_by("month")
            for run in runs:
                before = challan(run)
                if run.is_final:
                    changed, skipped = service.correct_take_home_esi(run)
                    for line, why in skipped:
                        skipped_any = True
                        out(f"  {comp.code} {run.label}: {line.code} {line.name} left unchanged ({why})")
                    if not changed:
                        out(f"{comp.code} {run.label} (finalised): nothing to correct.")
                        continue
                    run.refresh_from_db()
                    what = f"{len(changed)} people corrected"
                else:
                    old_days = {l.employee_id: l.paid_days for l in run.lines.all()}
                    try:
                        service.recompute_run(run)
                    except Exception as exc:  # reported, the draft stays as it was
                        skipped_any = True
                        out(f"{comp.code} {run.label} (draft): could not be worked out again: {exc}")
                        continue
                    moved = [f"{l.code} {old_days.get(l.employee_id)} -> {l.paid_days}"
                             for l in run.lines.all() if old_days.get(l.employee_id) != l.paid_days]
                    what = "worked out again" + (f"; paid days changed: {', '.join(moved)}" if moved else "")
                after = challan(run)
                out(f"{comp.code} {run.label} ({'finalised' if run.is_final else 'draft'}): {what}. "
                    f"ESI wages {rupees(before[0])} -> {rupees(after[0])}; employee ESI {rupees(before[1])} -> "
                    f"{rupees(after[1])}; employer ESI {rupees(after[2])}; challan {rupees(before[3])} -> "
                    f"{rupees(after[3])}")
        return skipped_any
