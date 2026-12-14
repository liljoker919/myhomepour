"""Review queue (#12): bottles and pantry items flagged needs_review (mostly by the
CSV importer), across all of the user's households."""

from django.db.models.functions import Lower

from core.scoping import scope_queryset

from .models import Bottle, PantryItem


def flagged_bottles(user):
    return (
        scope_queryset(Bottle.objects.filter(needs_review=True), user, include_global=False)
        .select_related("product__category", "location", "household")
        .order_by(Lower("product__name"), "pk")
    )


def flagged_pantry_items(user):
    return (
        scope_queryset(PantryItem.objects.filter(needs_review=True), user, include_global=False)
        .select_related("location", "household")
        .order_by(Lower("name"), "pk")
    )


def review_count(user) -> int:
    return flagged_bottles(user).count() + flagged_pantry_items(user).count()
