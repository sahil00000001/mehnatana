import os

from django.core.management.base import BaseCommand

from monitoring import keepup


class Command(BaseCommand):
    help = ("Hourly: restore the Supabase project if it is paused, check the database and the site, save a "
            "health reading and email the owner when something changes. Never fails for an outage.")

    def add_arguments(self, parser):
        parser.add_argument("--state", default=".keep-up-state.json",
                            help="File that carries what the last run saw (kept in the GitHub Actions cache).")

    def handle(self, *args, **options):
        s = keepup.run(options["state"])
        yes = {True: "up", False: "DOWN"}
        lines = [
            f"Time: {s['time']}",
            f"Supabase project: {s['supabase']}",
            f"Database: {yes[s['db_up']]}" + (f" ({s['db_ms']} ms)" if s["db_ms"] is not None else ""),
            f"Site: {yes[s['site_up']]}" + (f" ({s['app_ms']} ms)" if s["app_ms"] is not None else ""),
            f"Storage: {s.get('storage', 'not available')}",
            f"Readings waiting to be saved: {s['pending']}",
            f"Emails: {', '.join(s['alerts']) or 'none'}",
        ]
        for line in lines:
            self.stdout.write(line)
        if not s["db_up"]:
            self.stdout.write(f"::error::Database is not answering: {s['note']}")
        if not s["site_up"]:
            self.stdout.write("::error::Site is not answering")
        if s["restored"]:
            self.stdout.write("::warning::Database was paused and has been restored automatically")
        summary_file = os.environ.get("GITHUB_STEP_SUMMARY")
        if summary_file:
            with open(summary_file, "a", encoding="utf-8") as handle:
                handle.write("### Keep the database up\n\n" + "\n".join(f"- {line}" for line in lines) + "\n")
