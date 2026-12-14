"""Class-based-view mixins that enforce household scoping.

Rules:
- Reads cover ALL of the user's households; creates go to `request.household`
  (or, for a child row, to its parent's household).
- Form choices are limited to ONE household: the object's (edit) or the target's (create).
- Shared household=NULL rows are read-only: write views and parent lookups exclude them.
- Superusers get no special access in views (that is admin-only).
- Models with NO_DELETE = True (Bottle) can't be used with a DeleteView: change their
  status instead (Bottle: finished / gifted).

    class BottleList(HouseholdQuerysetMixin, ListView): model = Bottle
    class BottleDetail(HouseholdQuerysetMixin, DetailView): model = Bottle
    class BottleEdit(HouseholdWriteMixin, UpdateView): model = Bottle; form_class = BottleForm
    class BottleAdd(HouseholdCreateMixin, CreateView): model = Bottle; form_class = BottleForm
    class TastingAdd(ParentObjectMixin, HouseholdCreateMixin, CreateView):
        model = Tasting; parent_model = Bottle; parent_field = "bottle"

Object lookups go through get_queryset, so another household's pk is a 404.
Forms used with the write/create mixins should include HouseholdScopedFormMixin.
"""

from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import ImproperlyConfigured
from django.shortcuts import get_object_or_404
from django.views.generic.edit import DeletionMixin

from core.forms import HouseholdScopedFormMixin
from core.scoping import household_id_of, scope_queryset


class HouseholdQuerysetMixin(LoginRequiredMixin):
    """Read views (List/Detail): rows from any of the user's households, plus shared
    household=NULL rows for models that allow them."""

    include_global = True

    def get_queryset(self):
        return scope_queryset(
            super().get_queryset(), self.request.user, include_global=self.include_global
        )


class HouseholdFormViewMixin:
    """Pass the target household to HouseholdScopedFormMixin forms so FK choices are
    limited to that one household."""

    def get_form_household(self):
        """The household a new object will belong to. Edits use the instance's own
        household (the form works that out); child-create views override this."""
        return self.request.household

    def get_form_kwargs(self):
        kwargs = super().get_form_kwargs()
        if issubclass(self.get_form_class(), HouseholdScopedFormMixin):
            kwargs["household"] = self.get_form_household()
        return kwargs


class HouseholdWriteMixin(HouseholdFormViewMixin, HouseholdQuerysetMixin):
    """Update views, and Delete views for models that allow deletion. Same households
    as reads, but shared rows are read-only. Refuses DeleteView on NO_DELETE models."""

    include_global = False

    @classmethod
    def as_view(cls, **initkwargs):
        model = initkwargs.get("model", getattr(cls, "model", None))
        if issubclass(cls, DeletionMixin) and getattr(model, "NO_DELETE", False):
            raise ImproperlyConfigured(
                f"{model.__name__} rows are never deleted (NO_DELETE). "
                "Change their status instead of using a DeleteView."
            )
        return super().as_view(**initkwargs)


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


class ParentObjectMixin:
    """For views that create or list children of a parent (a Tasting on a Bottle, an
    ingredient on a Recipe). The parent is fetched write-safely: another household's
    parent, or a shared household=NULL parent, is a 404 before anything else runs.
    The child's form choices are scoped to the parent's household.
    """

    parent_model = None
    parent_field = None  # FK name on the child, e.g. "bottle"
    parent_url_kwarg = "parent_pk"

    def dispatch(self, request, *args, **kwargs):
        if not request.user.is_authenticated:
            return super().dispatch(request, *args, **kwargs)  # login redirect, not a 404
        self.parent = get_scoped_object_or_404(
            self.parent_model, request, pk=kwargs[self.parent_url_kwarg]
        )
        return super().dispatch(request, *args, **kwargs)

    def get_form_household(self):
        return household_id_of(self.parent)

    def form_valid(self, form):
        setattr(form.instance, self.parent_field, self.parent)
        return super().form_valid(form)


def get_scoped_object_or_404(model_or_qs, request, *, include_global=False, **lookup):
    """404 unless the object belongs to one of the user's households.

    Write-safe by default: shared household=NULL rows are excluded, so a child can't
    be attached to (and thereby modify) a shared recipe or catalog product. Pass
    include_global=True only for read-only lookups.
    """
    qs = model_or_qs if hasattr(model_or_qs, "model") else model_or_qs._default_manager.all()
    return get_object_or_404(
        scope_queryset(qs, request.user, include_global=include_global), **lookup
    )
