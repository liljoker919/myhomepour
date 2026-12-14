import io

from django.core.management.base import BaseCommand

from core.households import get_household
from inventory.exporters.csv_inventory import write_csv


class Command(BaseCommand):
    help = (
        "Export a household's bottles and pantry items to CSV (a backup). The file "
        "re-imports with import_inventory without creating duplicates."
    )

    def add_arguments(self, parser):
        parser.add_argument("--household", help="Household name (optional if only one exists)")
        parser.add_argument("-o", "--output", help="File to write (default: stdout)")

    def handle(self, *args, household, output, **opts):
        hh = get_household(household)
        if output:
            with open(output, "w", newline="", encoding="utf-8-sig") as fh:
                n = write_csv(hh, fh)
        else:
            buf = io.StringIO()
            n = write_csv(hh, buf)
            self.stdout.write(buf.getvalue(), ending="")
        self.stderr.write(f"Exported {n} rows for {hh.name}" + (f" to {output}" if output else ""))
