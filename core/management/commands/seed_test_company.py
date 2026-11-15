from django.core.management.base import BaseCommand, CommandError

from companies.models import Company
from core.demo import delete_company
from core.test_company import CODE, STAFF, create_test_company, test_company


class Command(BaseCommand):
    help = ("Create the test business Keshav Bhaiya Pvt Ltd (KBPL) with 28 staff and every detail filled in "
            "(made-up numbers). It is opened with the one login, from All companies.")

    def add_arguments(self, parser):
        parser.add_argument("--reset", action="store_true",
                            help="Delete the test business with everything in it and create it again.")
        parser.add_argument("--delete", action="store_true", help="Delete the test business and stop.")

    def handle(self, *args, reset=False, delete=False, **options):
        existing = test_company()
        if delete or reset:
            if existing:
                delete_company(existing)
                self.stdout.write(f"Deleted {existing.trade_name} ({CODE}) with everything in it.")
            elif delete:
                self.stdout.write("There was no test business to delete.")
            if delete:
                return
        elif existing:
            raise CommandError(f"{existing.trade_name} ({CODE}) already exists. Use reset to delete it and create "
                               "it again.")
        if Company.objects.filter(code=CODE).exists():  # a real company with this code is never touched
            raise CommandError(f"Another company already uses the code {CODE}. Nothing was created.")
        company = create_test_company()
        self.stdout.write(self.style.SUCCESS(
            f"Created {company.trade_name} ({company.code}) with {len(STAFF)} staff, salary from October 2026."))
        self.stdout.write("Log in with the one login and press Open on All companies.")
