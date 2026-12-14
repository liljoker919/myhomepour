"""Form helpers for household-scoped data."""

from django import forms

from core.scoping import household_id_of, is_scoped, scope_to_household


class HouseholdScopedFormMixin:
    """Limit every FK / M2M choice to ONE household: the instance's household when
    editing, or the `household` passed in when creating (request.household, or the
    parent's household for a child row). Shared household=NULL rows stay selectable
    where the model allows them (e.g. a catalog Product).

    Without this a user could submit another household's Location or Product id,
    including one from a second household they also belong to.
    The household-scoped view mixins pass `household=` automatically.
    """

    def __init__(self, *args, household, **kwargs):
        super().__init__(*args, **kwargs)
        instance = getattr(self, "instance", None)
        existing = household_id_of(instance) if instance is not None and instance.pk else None
        self.household_id = (
            existing if existing is not None else getattr(household, "pk", household)
        )
        from accounts.models import Household

        for field in self.fields.values():
            if not isinstance(field, forms.ModelChoiceField):  # includes ModelMultipleChoiceField
                continue
            model = field.queryset.model
            if model is Household:
                field.queryset = field.queryset.filter(pk=self.household_id)
            elif is_scoped(model):
                field.queryset = scope_to_household(field.queryset, self.household_id)
