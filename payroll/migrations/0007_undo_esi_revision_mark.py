"""The ESI correction of 15-11-2026 marked the months it corrected as revised (revision number + 1, with its note as
the reopen reason). They were not reopened, and the owner does not want them shown as "Revised": take the mark off,
and put back the reason of an earlier real reopening, if there was one."""
from django.db import migrations

ESI_CORRECTION_NOTE = ("Employee ESI corrected to 0.75% of each person's ESI wages, as on the ESIC portal (it was a "
                       "fixed Rs 158 by take-home). Paid days, Basic, ESI wages and take-home are as before.")


def undo_mark(apps, schema_editor):
    PayrollRun = apps.get_model("payroll", "PayrollRun")
    AuditLog = apps.get_model("core", "AuditLog")
    for run in PayrollRun.objects.filter(reopen_reason=ESI_CORRECTION_NOTE):
        run.revision_no = max(run.revision_no - 1, 0)
        reason = ""
        if run.revision_no:
            earlier = (AuditLog.objects.filter(action="payroll.reopen", object_type="payroll.PayrollRun",
                                               object_id=str(run.pk)).order_by("-created_at", "-id"))
            for entry in earlier:
                if (entry.details or {}).get("revision_no") == run.revision_no:
                    reason = (entry.details or {}).get("reason", "")
                    break
        run.reopen_reason = reason
        run.save(update_fields=["revision_no", "reopen_reason"])


class Migration(migrations.Migration):
    dependencies = [
        ("payroll", "0006_take_home"),
        ("core", "0002_stored_file"),
    ]

    operations = [migrations.RunPython(undo_mark, migrations.RunPython.noop)]
