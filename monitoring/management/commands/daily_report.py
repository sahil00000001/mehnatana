from datetime import date

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from monitoring import report_data, report_email


class Command(BaseCommand):
    help = ("Email the daily report for the 24 hours up to 11 PM IST (to REPORT_EMAIL_TO, copied to REPORT_EMAIL_CC), "
            "only if real work was done. Run every day at 11 PM IST by the GitHub job \"Daily report\".")

    def add_arguments(self, parser):
        parser.add_argument("--date", help="Report day as YYYY-MM-DD (default: today, India time).")
        parser.add_argument("--send-even-if-quiet", action="store_true", help="Send even if nothing was changed.")
        parser.add_argument("--only-to-owner", action="store_true",
                            help="Send to ALERT_EMAIL_TO only (for a test, without emailing the client).")
        parser.add_argument("--save-html", metavar="PATH", help="Write the email as an HTML file and send nothing.")

    def handle(self, *args, **options):
        try:
            day = date.fromisoformat(options["date"]) if options["date"] else report_data.default_day()
        except ValueError:
            raise CommandError("--date must look like 2026-12-18.")
        report = report_data.build(day)
        if options["save_html"]:
            with open(options["save_html"], "w", encoding="utf-8") as handle:
                handle.write(report_email.preview_html(report))
            self.stdout.write(f"Saved {options['save_html']} ({report.kpis['changes']} changes); nothing sent.")
            return
        if report.quiet and not options["send_even_if_quiet"]:
            self.stdout.write(f"No work on {day:%d-%m-%Y}; no email.")
            return
        to = settings.ALERT_EMAIL_TO if options["only_to_owner"] else settings.REPORT_EMAIL_TO
        if not to:
            raise CommandError("No one to send to: set the GitHub secret "
                               + ("ALERT_EMAIL_TO." if options["only_to_owner"] else "REPORT_EMAIL_TO."))
        cc = [] if options["only_to_owner"] else settings.REPORT_EMAIL_CC  # a test is not copied to anyone
        message = report_email.compose(report, to, cc=cc)
        message.send()
        count = len(to) + len(cc)
        self.stdout.write(f"Sent \"{message.subject}\" to {count} "
                          f"{'person' if count == 1 else 'people'}.")  # addresses are not printed: public logs
