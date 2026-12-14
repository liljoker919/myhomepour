from django.core.management.base import BaseCommand

from core.households import get_household
from recipes.seed import seed_recipes


class Command(BaseCommand):
    help = "Seed the house recipes (hibiscus syrup and drinks) for a household. Idempotent."

    def add_arguments(self, parser):
        parser.add_argument("--household", help="Household name (optional if only one exists)")

    def handle(self, *args, household, **opts):
        report = seed_recipes(get_household(household))
        self.stdout.write(
            f"Recipes created ({len(report.recipes_created)}): "
            + (", ".join(report.recipes_created) or "none")
        )
        if report.recipes_skipped:
            self.stdout.write(
                f"Recipes already present ({len(report.recipes_skipped)}): "
                + ", ".join(report.recipes_skipped)
            )
        self.stdout.write(
            f"Pantry staples created ({len(report.staples_created)}): "
            + (", ".join(report.staples_created) or "none")
        )
        if report.staples_out_of_stock:
            self.stdout.write(
                "Created out of stock (mark what you have on the Pantry page): "
                + ", ".join(report.staples_out_of_stock)
            )
        if report.staples_matched:
            self.stdout.write("Matched existing pantry items: " + ", ".join(report.staples_matched))
