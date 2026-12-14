"""Class-based-view mixins that enforce household scoping.

Rule: reads cover ALL of the user's households; creates go to `request.household`.
Superusers get no special access in views (that is admin-only).

    class BottleList(HouseholdQuerysetMixin, ListView): model = Bottle
    class BottleDetail(HouseholdQuerysetMixin, DetailView): model = Bottle
    class BottleEdit(HouseholdWriteMixin, UpdateView): model = Bottle; form_class = BottleForm
    class BottleAdd(HouseholdCreateMixin, CreateView): model = Bottle; form_class = BottleForm

Object lookups go through get_queryset, so another household's pk is a 404.
Forms used with the write/create mixins should include HouseholdScopedFormMixin.
"""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import get_object_or_404

from core.forms import HouseholdScopedFormMixin
from core.scoping import scope_queryset


class HouseholdQuerysetMixin(LoginRequiredMixin):
    """Read views (List/Detail): rows from any of the user's households, plus shared
    household=NULL rows for models that allow them."""

    include_global = True

    def get_queryset(self):
        return scope_queryset(
            super().get_queryset(), self.request.user, include_global=self.include_global
        )


class HouseholdFormViewMixin:
    """Pass the user to HouseholdScopedFormMixin forms so FK choices are scoped."""

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        form_class = self.get_form_class()
        if issubclass(form_class, HouseholdScopedFormMixin):
            kwargs["user"] = self.request.user
        return kwargs


class HouseholdWriteMixin(HouseholdFormViewMixin, HouseholdQuerysetMixin):
    """Update/Delete views: same households as reads, but shared rows are read-only."""

    include_global = False


def fill_new_object(obj, request):
    """Stamp a new object with the current household and the acting user."""
    field_names = {f.name for f in obj._meta.fields}
    if "household" in field_names and obj.household_id is None:
        obj.household_id = request.household.pk
    for name in ("added_by", "user"):
        if name in field_names and getattr(obj, f"{name}_id") is None:
            setattr(obj, name, request.user)
    return obj


class HouseholdCreateMixin(HouseholdFormViewMixin, LoginRequiredMixin):
    """Create views: the new row belongs to request.household and records the user."""

    def form_valid(self, form):
        fill_new_object(form.instance, self.request)
        return super().form_valid(form)


def get_scoped_object_or_404(model_or_qs, request, *, include_global=True, **lookup):
    """Function-view equivalent: 404 unless the object belongs to the user's households.

    Use it to fetch the parent when creating a child row (e.g. the Bottle for a new
    Tasting), so a forged parent id can't attach data to someone else's bottle.
    """
    qs = model_or_qs if hasattr(model_or_qs, "model") else model_or_qs._default_manager.all()
    return get_object_or_404(
        scope_queryset(qs, request.user, include_global=include_global), **lookup
    )
