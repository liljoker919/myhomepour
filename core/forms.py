"""Form helpers for household-scoped data."""

from django import forms

from core.scoping import household_ids_for, is_scoped, scope_queryset


class HouseholdScopedFormMixin:
    """Limit every FK / M2M choice to rows the user's households own.

    Without this a user could POST another household's Location or Product id.
    Pass `user=` when building the form (HouseholdFormViewMixin does this). Shared
    (household=NULL) rows stay selectable, e.g. a catalog Product.
    """

    def __init__(self, *args, user, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user
        from accounts.models import Household

        for field in self.fields.values():
            if not isinstance(field, forms.ModelChoiceField):  # includes ModelMultipleChoiceField
                continue
            model = field.queryset.model
            if model is Household:
                field.queryset = field.queryset.filter(pk__in=household_ids_for(user))
            elif is_scoped(model):
                field.queryset = scope_queryset(field.queryset, user)
