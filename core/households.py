from django.core.management.base import CommandError

from accounts.models import Household


def get_household(name: str | None) -> Household:
    """--household NAME, or the only household if there is exactly one."""
    if name:
        household = Household.objects.filter(name__iexact=name).first()
        if household is None:
            raise CommandError(f'No household named "{name}".')
        return household
    households = list(Household.objects.all()[:2])
    if len(households) == 1:
        return households[0]
    if not households:
        raise CommandError(
            "No household exists yet. Create one (or run import_inventory with --household NAME)."
        )
    raise CommandError("More than one household exists. Pass --household NAME.")
