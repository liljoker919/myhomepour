from django.contrib import messages
from django.db import transaction
from django.db.models import Prefetch, Q
from django.db.models.functions import Lower
from django.shortcuts import get_object_or_404, redirect, render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DetailView, ListView, UpdateView

from core.mixins import (
    HouseholdCreateMixin,
    HouseholdQuerysetMixin,
    HouseholdWriteMixin,
    fill_new_object,
    get_scoped_object_or_404,
)
from core.scoping import scope_queryset

from .filters import DEFAULT_SORT, BottleFilterForm
from .forms import COMMON_SIZES_ML, BottleForm, NewProductForm, PickDetailsForm
from .models import Bottle, Product, Tasting


def is_htmx_partial(request) -> bool:
    """An htmx swap wants just the results; a history restore (Back after the
    cache is gone) or a normal load wants the whole page."""
    return (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-History-Restore-Request") != "true"
    )


class BottleListView(HouseholdQuerysetMixin, ListView):
    """Main inventory screen: search, filters and sort, all in the query string.

    TODO(pagination): fine unpaginated at ~50 bottles. Add paginate_by plus an
    htmx "load more" when a household passes a few hundred.
    """

    model = Bottle
    context_object_name = "bottles"

    def get_queryset(self):
        self.filter_form = BottleFilterForm(self.request.GET, user=self.request.user)
        qs = super().get_queryset().select_related("product__category", "location", "pick_details")
        return self.filter_form.filter(qs)

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["filter_form"] = self.filter_form
        ctx["default_sort"] = DEFAULT_SORT
        return ctx

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        # Same URL serves the full page or the partial: caches must key on HX-Request.
        patch_vary_headers(response, ["HX-Request"])
        return response

    def get_template_names(self):
        if is_htmx_partial(self.request):
            return ["inventory/_bottle_results.html"]
        return ["inventory/bottle_list.html"]


class BottleDetailView(HouseholdQuerysetMixin, DetailView):
    """One physical bottle: product facts, fill, status, pick details, tastings."""

    model = Bottle
    template_name = "inventory/bottle_detail.html"

    def get_queryset(self):
        return (
            super()
            .get_queryset()
            .select_related("product__category", "location", "pick_details", "added_by")
            .prefetch_related(Prefetch("tastings", queryset=Tasting.objects.select_related("user")))
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        bottle = self.object
        ctx["tastings"] = bottle.tastings.all()  # newest first (Tasting.Meta.ordering)
        ctx["fill_percent"] = (
            round(100 * bottle.remaining_ml / bottle.size_ml) if bottle.size_ml else 0
        )
        return ctx


class BottleFormViewMixin:
    """Shared add/edit handling: the bottle form plus the inline new-product form and the
    store-pick form, validated and saved together in one transaction."""

    model = Bottle
    form_class = BottleForm
    template_name = "inventory/bottle_form.html"

    def target_household_id(self):
        return self.object.household_id if self.object else self.request.household.pk

    def product_mode(self):
        return "new" if self.request.POST.get("product_mode") == "new" else "existing"

    def extra_forms(self, data=None):
        pick = getattr(self.object, "pick_details", None) if self.object else None
        return {
            "new_product_form": NewProductForm(
                data, prefix="new_product", household_id=self.target_household_id()
            ),
            "pick_form": PickDetailsForm(data, prefix="pick", instance=pick),
        }

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        for name, form in self.extra_forms().items():
            ctx.setdefault(name, form)
        form = ctx["form"]
        ctx.setdefault("product_mode", "existing")
        ctx["chosen_product"] = _chosen_product(form)
        ctx["product_choices"] = form.fields["product"].queryset.select_related("category")
        ctx["common_sizes"] = COMMON_SIZES_ML
        return ctx

    def post(self, request, *args, **kwargs):
        self.object = self.get_object() if self.editing else None
        form = self.get_form()
        extra = self.extra_forms(request.POST)
        mode = self.product_mode()
        if mode == "new":
            form.fields["product"].required = False
        checks = [form.is_valid(), extra["pick_form"].is_valid()]
        if mode == "new":
            checks.append(extra["new_product_form"].is_valid())
        if not all(checks):
            return self.render_to_response(
                self.get_context_data(form=form, product_mode=mode, **extra)
            )
        with transaction.atomic():
            bottle = form.save(commit=False)
            if mode == "new":
                product = extra["new_product_form"].save()
                bottle.product = product
            if not self.editing:
                fill_new_object(bottle, request)
            notes = form.apply_fill_rules(bottle)
            bottle.save()
            self.save_pick(bottle, extra["pick_form"])
        verb = "Saved" if self.editing else "Added"
        messages.success(request, f"{verb} {bottle.product.name}.")
        for note in notes:
            messages.warning(request, note)
        return redirect("bottle_detail", pk=bottle.pk)

    def save_pick(self, bottle, pick_form):
        existing = getattr(bottle, "pick_details", None) if self.editing else None
        if pick_form.wants_pick:
            pick = pick_form.save(commit=False)
            pick.bottle = bottle
            pick.save()  # first save marks the bottle sipping-only (store-pick default)
        elif existing is not None:
            existing.delete()  # no longer a pick; the bottle itself is never deleted


def _chosen_product(form):
    """The product the picker should show as chosen (bound value or instance)."""
    value = form["product"].value()
    if not value:
        return None
    try:
        return form.fields["product"].queryset.select_related("category").get(pk=value)
    except (Product.DoesNotExist, ValueError, TypeError):
        return None


class BottleCreateView(BottleFormViewMixin, HouseholdCreateMixin, CreateView):
    editing = False


class BottleUpdateView(BottleFormViewMixin, HouseholdWriteMixin, UpdateView):
    editing = True

    def get_queryset(self):
        return super().get_queryset().select_related("product__category", "pick_details")


# --------------------------------------------------------------------------- product picker
# Partials for the htmx product picker on the bottle form. Reads include shared
# (household=NULL) catalog products: picking one for your bottle doesn't modify it.

PICKER_LIMIT = 8


def _products_for(request):
    return scope_queryset(Product.objects.all(), request.user).select_related("category")


def product_search(request):
    q = request.GET.get("product_q", "").strip()
    results = []
    if q:
        qs = _products_for(request)
        for term in q.split():
            qs = qs.filter(Q(name__icontains=term) | Q(brand__icontains=term))
        results = list(qs.order_by(Lower("name"))[:PICKER_LIMIT])
    return render(request, "inventory/_product_results.html", {"results": results, "q": q})


def product_choose(request, pk):
    product = get_object_or_404(_products_for(request), pk=pk)
    return render(request, "inventory/_product_picker.html", {"chosen_product": product})


def product_picker(request):
    return render(request, "inventory/_product_picker.html", {"chosen_product": None})


def product_new_fields(request):
    form = NewProductForm(
        prefix="new_product",
        household_id=request.household.pk,
        initial={"name": request.GET.get("name", "").strip()},
    )
    return render(request, "inventory/_new_product_fields.html", {"new_product_form": form})


@require_POST
def bottle_set_sipping(request, pk):
    """Set (not toggle) sipping_only, so a double submit can't flip it back.

    htmx gets the re-rendered toggle; a plain form post redirects to the bottle.
    """
    bottle = get_scoped_object_or_404(Bottle, request, pk=pk)  # write-safe lookup
    value = request.POST.get("sipping_only") == "on"
    if bottle.sipping_only != value:
        bottle.sipping_only = value
        bottle.save(update_fields=["sipping_only", "updated_at"])
    if request.headers.get("HX-Request") == "true":
        return render(request, "inventory/_sipping_toggle.html", {"bottle": bottle})
    return redirect("bottle_detail", pk=bottle.pk)
