from django.core.management.base import BaseCommand

from core.households import get_household
from inventory.sipping import SIPPING_DEFAULTS, apply_sipping_defaults


def print_sipping_report(out, report, *, dry_run):
    verb = "Would mark" if dry_run else "Marked"
    out.write(f"Sipping-only defaults: {verb} {report.changed} bottle(s)")
    for rule, bottle, changed in report.matched:
        state = ("would set" if dry_run else "set") if changed else "already sipping-only"
        out.write(f"  - [{rule}] {bottle} ({state})")
    for label in report.unmatched_rules:
        out.write(f"  - [{label}] no matching bottle")


class Command(BaseCommand):
    help = (
        "Mark default sipping-only bottles: "
        + ", ".join(label for label, _ in SIPPING_DEFAULTS)
        + ", plus every store pick."
    )

    def add_arguments(self, parser):
        parser.add_argument("--household", help="Household name (optional if only one exists)")
        parser.add_argument("--dry-run", action="store_true")

    def handle(self, *args, household, dry_run, **opts):
        report = apply_sipping_defaults(get_household(household), dry_run=dry_run)
        print_sipping_report(self.stdout, report, dry_run=dry_run)
