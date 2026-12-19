from django.db import models
from django.utils import timezone


class HealthCheck(models.Model):
    """One health reading: did the database answer, how fast, and how big it is.

    Saved by the hourly keep-up job (GitHub), by Vercel Cron through /health/, and by other visits to /health/
    (at most once every 10 minutes per source). The daily report draws its server-health charts from these rows.
    """

    class Source(models.TextChoices):
        GITHUB = "github", "GitHub keep-up job"
        VERCEL = "vercel", "Vercel Cron"
        WEB = "web", "Health page"

    class Event(models.TextChoices):
        NONE = "", "—"
        RESTORED = "restored", "Restored automatically"
        RESTORE_FAILED = "restore_failed", "Automatic restore failed"

    checked_at = models.DateTimeField(default=timezone.now, db_index=True)
    source = models.CharField(max_length=10, choices=Source.choices)
    ok = models.BooleanField(default=True, help_text="The database answered.")
    site_ok = models.BooleanField(null=True, blank=True, help_text="The live site's /health/ answered.")
    db_ms = models.PositiveIntegerField(null=True, blank=True)
    app_ms = models.PositiveIntegerField(null=True, blank=True)
    connections = models.PositiveIntegerField(null=True, blank=True)
    db_bytes = models.BigIntegerField(null=True, blank=True)
    app_bytes = models.BigIntegerField(null=True, blank=True)
    event = models.CharField(max_length=20, choices=Event.choices, blank=True, default="")
    note = models.CharField(max_length=200, blank=True, default="")

    class Meta:
        db_table = "mtn_health_check"
        ordering = ["-checked_at"]

    def __str__(self):
        return f"{self.checked_at:%d-%m-%Y %H:%M} {self.source} {'ok' if self.ok else 'DOWN'}"


class StorageSnapshot(models.Model):
    """Where the database storage goes (monitoring/storage.py), measured by the hourly keep-up job.

    One row per India day, overwritten every hour: the Home overview reads today's, the report and the System page
    compare days. A row is a few kilobytes, so a year of them is well under 1 MB.
    """

    day = models.DateField(unique=True)
    measured_at = models.DateTimeField()
    data = models.JSONField(default=dict)

    class Meta:
        db_table = "mtn_storage_snapshot"
        ordering = ["-day"]

    def __str__(self):
        return f"Storage on {self.day:%d-%m-%Y}"
