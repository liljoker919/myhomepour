"""Household scoping.

Every household-owned model declares how to reach its household:

    HOUSEHOLD_LOOKUP = "household"          # direct FK
    HOUSEHOLD_LOOKUP = "bottle__household"  # via a parent
    HOUSEHOLD_ALLOWS_GLOBAL = True          # household=NULL rows are shared (catalog, classics)

Models without HOUSEHOLD_LOOKUP (e.g. Category) are global reference data.
"""

from django.db.models import Q, QuerySet


def household_ids_for(user) -> list[int]:
    if not user or not user.is_authenticated:
        return []
    cached = getattr(user, "_household_ids_cache", None)
    if cached is None:
        from accounts.models import HouseholdMembership

        cached = list(
            HouseholdMembership.objects.filter(user=user).values_list("household_id", flat=True)
        )
        user._household_ids_cache = cached
    return cached


def is_scoped(model) -> bool:
    return getattr(model, "HOUSEHOLD_LOOKUP", None) is not None


def scope_queryset(qs: QuerySet, user) -> QuerySet:
    """Limit `qs` to rows the user's households own (plus shared global rows).
    Superusers see everything."""
    model = qs.model
    if not is_scoped(model) or (user and user.is_superuser):
        return qs
    lookup = model.HOUSEHOLD_LOOKUP
    condition = Q(**{f"{lookup}__in": household_ids_for(user)})
    if getattr(model, "HOUSEHOLD_ALLOWS_GLOBAL", False):
        condition |= Q(**{f"{lookup}__isnull": True})
    qs = qs.filter(condition)
    if "__" in lookup:
        qs = qs.distinct()
    return qs


def is_global_row(obj) -> bool:
    model = type(obj)
    return (
        getattr(model, "HOUSEHOLD_ALLOWS_GLOBAL", False)
        and getattr(model, "HOUSEHOLD_LOOKUP", None) == "household"
        and obj.household_id is None
    )
