from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from core.households import get_household
from inventory.importers.csv_inventory import InventoryImporter, InventoryImportError
from inventory.sipping import apply_sipping_defaults as run_sipping_defaults

from .apply_sipping_defaults import print_sipping_report


class Command(BaseCommand):
    help = (
        "Import a home-bar inventory CSV (columns: Bottle, Category, Style, Proof, Qty, "
        "Location, Notes, optional ID). Safe to re-run: already-imported rows are skipped."
    )

    def add_arguments(self, parser):
        parser.add_argument("path", help="Path to the CSV file")
        parser.add_argument("--dry-run", action="store_true", help="Report only; write nothing")
        parser.add_argument(
            "--household",
            help="Household name. Created if missing. Optional when exactly one household exists.",
        )
        parser.add_argument(
            "--user", help="Username to record as added_by (and owner of a new household)"
        )
        parser.add_argument(
            "--apply-sipping-defaults",
            action="store_true",
            help="After importing, mark the default sipping-only bottles",
        )

    def handle(self, *args, path, dry_run, household, user, apply_sipping_defaults, **opts):
        user_obj = None
        if user:
            try:
                user_obj = get_user_model().objects.get(username=user)
            except get_user_model().DoesNotExist as exc:
                raise CommandError(f'No user "{user}"') from exc

        importer = InventoryImporter(household_name=household, user=user_obj, dry_run=dry_run)
        try:
            report = importer.run(path)
        except InventoryImportError as exc:
            raise CommandError(str(exc)) from exc

        if dry_run or opts["verbosity"] >= 1:
            title = "Would create:" if dry_run else "Created:"
            if report.actions:
                self.stdout.write(title)
                for action in report.actions:
                    self.stdout.write(f"  {action}")
        self.stdout.write("")
        for line in report.summary_lines():
            self.stdout.write(line)

        if apply_sipping_defaults:
            if dry_run:
                self.stdout.write("\n(--apply-sipping-defaults skipped in a dry run)")
            else:
                self.stdout.write("")
                sipping = run_sipping_defaults(get_household(report.household))
                print_sipping_report(self.stdout, sipping, dry_run=False)
