import re

from django.contrib import messages
from django.core.files.storage import default_storage
from django.db import transaction
from django.db.models import Count, Prefetch, Q
from django.db.models.functions import Lower
from django.http import FileResponse, Http404, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.template.defaultfilters import pluralize
from django.urls import reverse
from django.utils import timezone
from django.utils.cache import patch_vary_headers
from django.utils.http import url_has_allowed_host_and_scheme
from django.utils.text import slugify
from django.views.decorators.http import require_POST
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from core.mixins import (
    HouseholdCreateMixin,
    HouseholdQuerysetMixin,
    HouseholdWriteMixin,
    ParentObjectMixin,
    fill_new_object,
    get_scoped_object_or_404,
)
from core.scoping import scope_queryset

from . import review, rules
from .exporters.csv_inventory import write_csv
from .filters import DEFAULT_SORT, NO_LOCATION, ON_THE_SHELF, BottleFilterForm, PantryFilterForm
from .forms import (
    COMMON_SIZES_ML,
    BottleForm,
    BottleMoveForm,
    LocationDeleteForm,
    LocationForm,
    NewProductForm,
    PantryItemForm,
    PickDetailsForm,
    ProductForm,
    TastingForm,
)
from .models import Bottle, Location, PantryItem, Product, Tasting


def is_htmx_partial(request) -> bool:
    """An htmx swap wants just the results; a history restore (Back after the
    cache is gone) or a normal load wants the whole page."""
    return (
        request.headers.get("HX-Request") == "true"
        and request.headers.get("HX-History-Restore-Request") != "true"
    )


_PHOTO_PATH = re.compile(r"bottles/(?P<household_id>\d+)/[^/]+")


def bottle_photo(request, path):
    """Serve a bottle photo (HouseholdPhotoStorage.url()). Login is required by the
    default middleware; this also checks the uploading household is one of the
    signed-in user's, so a bottle photo is never reachable across households."""
    match = _PHOTO_PATH.fullmatch(path)
    if not match or not request.user.households.filter(pk=match["household_id"]).exists():
        raise Http404
    if not default_storage.exists(path):
        raise Http404
    return FileResponse(default_storage.open(path))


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
        tastings = list(self.object.tastings.all())  # newest first (Tasting.Meta.ordering)
        ratings = [t.rating for t in tastings if t.rating is not None]
        ctx["tastings"] = tastings
        ctx["rating_count"] = len(ratings)
        # Half up (86.5 -> 87); round() would give the even neighbour.
        ctx["average_rating"] = (
            (2 * sum(ratings) + len(ratings)) // (2 * len(ratings)) if ratings else None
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
            form.apply_photo(bottle)  # after fill_new_object: the path uses the household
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


# ---------------------------------------------------------------- quick fill / status (#7)

QUICK_TEMPLATES = {"shelf": "inventory/_bottle_shelf.html", "row": "inventory/_bottle_row.html"}
QUICK_FIELDS = ["remaining_ml", "status", "opened_on", "remaining_before_finish", "updated_at"]


def _quick_update(request, pk, change):
    """Apply `change(bottle) -> (error, notes)` to a locked, write-scoped bottle.

    The rules live in inventory.rules (shared with the bottle form). htmx gets the
    re-rendered card or list row, with any error or note inline; a plain post
    redirects back to `next` with the same text as messages.
    """
    view = request.POST.get("view")
    view = view if view in QUICK_TEMPLATES else "shelf"
    qs = Bottle.objects.select_for_update(of=("self",)).select_related(
        "product__category", "location", "pick_details"
    )
    with transaction.atomic():
        bottle = get_scoped_object_or_404(qs, request, pk=pk)
        error, notes = change(bottle)
        if not error:
            bottle.save(update_fields=QUICK_FIELDS)

    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        next_url = reverse("bottle_detail", args=[bottle.pk])

    if request.headers.get("HX-Request") == "true":
        ctx = {
            "bottle": bottle,
            "quick_error": error,
            "quick_notes": notes,
            "quick_next": next_url,
            "quick_open": True,  # keep the list row's controls expanded
            "quick_oob": view == "shelf",  # also refresh the header status badge
        }
        return render(request, QUICK_TEMPLATES[view], ctx)
    if error:
        messages.error(request, error)
    for note in notes:
        messages.warning(request, note)
    return redirect(next_url)


@require_POST
def bottle_set_fill(request, pk):
    """Set remaining_ml to full / ¾ / ½ / ¼ / empty of the bottle's size."""
    level = request.POST.get("level")
    if level not in rules.FILL_LEVELS:
        return HttpResponseBadRequest("Unknown fill level.")
    return _quick_update(request, pk, lambda b: (rules.set_fill(b, level), []))


@require_POST
def bottle_set_status(request, pk):
    """Change status (sealed / open / finished / gifted) with the form's rules."""
    status = request.POST.get("status")
    if status not in Bottle.Status.values:
        return HttpResponseBadRequest("Unknown status.")
    return _quick_update(request, pk, lambda b: rules.change_status(b, status))


# ---------------------------------------------------------------------------- tastings (#8)


class TastingCreateView(ParentObjectMixin, HouseholdCreateMixin, CreateView):
    """Add a tasting from the bottle page. The bottle lookup is write-safe."""

    model = Tasting
    form_class = TastingForm
    parent_model = Bottle
    parent_field = "bottle"
    parent_url_kwarg = "bottle_pk"
    template_name = "inventory/tasting_form.html"

    def get_context_data(self, **kwargs):
        return super().get_context_data(bottle=self.parent, **kwargs)

    def form_valid(self, form):
        response = super().form_valid(form)
        messages.success(self.request, "Tasting added.")
        return response

    def get_success_url(self):
        return reverse("bottle_detail", args=[self.parent.pk]) + "#tastings"


class OwnTastingMixin(HouseholdWriteMixin):
    """Only the person who wrote a tasting can edit or delete it: anyone else gets a 404."""

    model = Tasting

    def get_queryset(self):
        return (
            super().get_queryset().filter(user=self.request.user).select_related("bottle__product")
        )

    def get_context_data(self, **kwargs):
        return super().get_context_data(bottle=self.object.bottle, **kwargs)

    def get_success_url(self):
        return reverse("bottle_detail", args=[self.object.bottle_id]) + "#tastings"


class TastingUpdateView(OwnTastingMixin, UpdateView):
    form_class = TastingForm
    template_name = "inventory/tasting_form.html"

    def form_valid(self, form):
        messages.success(self.request, "Tasting updated.")
        return super().form_valid(form)


class TastingDeleteView(OwnTastingMixin, DeleteView):
    """Tastings can be deleted (bottles can't). GET shows a confirm page, POST deletes."""

    template_name = "inventory/tasting_confirm_delete.html"

    def form_valid(self, form):
        messages.success(self.request, "Tasting deleted.")
        return super().form_valid(form)


# ---------------------------------------------------------------------------- pantry (#9)


class PantryListView(HouseholdQuerysetMixin, ListView):
    """Mixers, bitters, syrups, citrus and botanicals: search, kind and stock filters
    in the query string, grouped by kind. Same htmx partial pattern as the bottle list."""

    model = PantryItem
    context_object_name = "items"

    def get_queryset(self):
        self.filter_form = PantryFilterForm(self.request.GET)
        return self.filter_form.filter(super().get_queryset().select_related("location"))

    def get_context_data(self, **kwargs):
        return super().get_context_data(filter_form=self.filter_form, **kwargs)

    def get_template_names(self):
        if is_htmx_partial(self.request):
            return ["inventory/_pantry_results.html"]
        return ["inventory/pantry_list.html"]

    def render_to_response(self, context, **response_kwargs):
        response = super().render_to_response(context, **response_kwargs)
        patch_vary_headers(response, ["HX-Request"])
        return response


class PantryItemCreateView(HouseholdCreateMixin, CreateView):
    model = PantryItem
    form_class = PantryItemForm
    template_name = "inventory/pantry_form.html"

    def form_valid(self, form):
        messages.success(self.request, f"Added {form.instance.name}.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("pantry_list")


class PantryItemUpdateView(HouseholdWriteMixin, UpdateView):
    """Edit, including marking it out of stock. Pantry items are never deleted here:
    recipes point at them, and out of stock is the way to retire one."""

    model = PantryItem
    form_class = PantryItemForm
    template_name = "inventory/pantry_form.html"

    def form_valid(self, form):
        messages.success(self.request, f"Saved {form.instance.name}.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("pantry_list")


@require_POST
def pantry_set_stock(request, pk):
    """Set (not toggle) in_stock, so a double tap can't flip it back.

    htmx gets the re-rendered row; a plain post redirects back to `next`.
    """
    qs = PantryItem.objects.select_related("location")
    item = get_scoped_object_or_404(qs, request, pk=pk)
    value = request.POST.get("in_stock") == "on"
    if item.in_stock != value:
        item.in_stock = value
        item.save(update_fields=["in_stock", "updated_at"])
    next_url = request.POST.get("next", "")
    if not url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        next_url = reverse("pantry_list")
    if request.headers.get("HX-Request") == "true":
        return render(request, "inventory/_pantry_row.html", {"item": item, "next": next_url})
    return redirect(next_url)


# ---------------------------------------------------------------------------- locations (#10)


def _safe_next(request, fallback):
    next_url = request.POST.get("next") or request.GET.get("next") or ""
    if url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return next_url
    return fallback


def _in_several_households(user):
    return user.households.count() > 1


class LocationListView(HouseholdQuerysetMixin, ListView):
    """Every location with its counts. Bottle counts are on-the-shelf bottles (sealed
    or open), matching what the bottle list shows by default."""

    model = Location
    context_object_name = "locations"
    template_name = "inventory/location_list.html"

    def get_queryset(self):
        on_shelf = Q(bottles__status__in=ON_THE_SHELF)
        return (
            super()
            .get_queryset()
            .select_related("household")
            .annotate(
                shelf_count=Count("bottles", filter=on_shelf, distinct=True),
                pantry_count=Count("pantry_items", distinct=True),
            )
            .order_by(Lower("household__name"), Lower("name"))
        )

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        user = self.request.user
        bottles = scope_queryset(Bottle.objects.filter(location__isnull=True), user)
        ctx["unplaced_count"] = bottles.filter(status__in=ON_THE_SHELF).count()
        ctx["several_households"] = _in_several_households(user)
        ctx["no_location"] = NO_LOCATION
        return ctx


class LocationCreateView(HouseholdCreateMixin, CreateView):
    model = Location
    form_class = LocationForm
    template_name = "inventory/location_form.html"

    def form_valid(self, form):
        messages.success(self.request, f"Added {form.instance.name}.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("location_list")


class LocationUpdateView(HouseholdWriteMixin, UpdateView):
    model = Location
    form_class = LocationForm
    template_name = "inventory/location_form.html"

    def form_valid(self, form):
        messages.success(self.request, f"Renamed to {form.instance.name}.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("location_list")


class LocationDeleteView(HouseholdWriteMixin, DeleteView):
    """Delete a location after moving what's in it. Bottles are never deleted: they move
    to another location in the same household, or to no location."""

    model = Location
    form_class = LocationDeleteForm
    template_name = "inventory/location_confirm_delete.html"

    def get_form_kwargs(self):
        return {**super().get_form_kwargs(), "location": self.object}

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        ctx["bottle_count"] = self.object.bottles.count()
        ctx["retired_count"] = self.object.bottles.exclude(status__in=ON_THE_SHELF).count()
        ctx["pantry_count"] = self.object.pantry_items.count()
        return ctx

    def form_valid(self, form):
        dest = form.cleaned_data["move_to"]
        now = timezone.now()
        location = self.object
        with transaction.atomic():
            bottles = location.bottles.update(location=dest, updated_at=now)
            pantry = location.pantry_items.update(location=dest, updated_at=now)
            location.delete()
        where = dest.name if dest else "no location"
        moved = []
        if bottles:
            moved.append(f"{bottles} bottle{pluralize(bottles)}")
        if pantry:
            moved.append(f"{pantry} pantry item{pluralize(pantry)}")
        tail = f" Moved {' and '.join(moved)} to {where}." if moved else ""
        messages.success(self.request, f"Deleted {location.name}.{tail}")
        return redirect("location_list")


def bottle_move(request):
    """Bulk move (#10): tick bottles, pick a location, move them all at once.

    GET takes the bottle list's filters (search, location, status...) to decide which
    bottles to offer. POST keeps that query string, so errors re-show the same list,
    and success goes back to the bottle list with those filters.
    """
    user = request.user
    writable = scope_queryset(
        Bottle.objects.select_related("product__category", "location", "household"),
        user,
        include_global=False,
    )
    several = _in_several_households(user)
    locations = scope_queryset(Location.objects.select_related("household"), user).order_by(
        Lower("household__name"), Lower("name")
    )
    data = request.POST if request.method == "POST" else None
    initial = {}
    if (to := request.GET.get("to", "")).isdigit():
        initial["to_location"] = to
    form = BottleMoveForm(data, bottles=writable, locations=locations, initial=initial)
    if several:
        form.fields["to_location"].label_from_instance = lambda loc: (
            f"{loc.name} ({loc.household.name})"
        )
    query = request.GET.copy()
    query.pop("to", None)
    back = reverse("bottle_list") + (f"?{query.urlencode()}" if query else "")

    if request.method == "POST" and form.is_valid():
        chosen = form.cleaned_data["bottles"]
        dest = form.cleaned_data["to_location"]
        moved = Bottle.objects.filter(pk__in=[b.pk for b in chosen]).update(
            location=dest, updated_at=timezone.now()
        )
        where = dest.name if dest else "no location"
        messages.success(request, f"Moved {moved} bottle{pluralize(moved)} to {where}.")
        return redirect(_safe_next(request, back))

    filter_form = BottleFilterForm(request.GET, user=user)
    shown = filter_form.filter(writable)
    selected = set(request.POST.getlist("bottles")) if data else set()
    return render(
        request,
        "inventory/bottle_move.html",
        {
            "form": form,
            "filter_form": filter_form,
            "bottles": shown,
            "selected": selected,
            "back": back,
            "several_households": several,
        },
    )


# ---------------------------------------------------------------------------- products (#30)


class ProductDetailView(HouseholdQuerysetMixin, DetailView):
    """A product and every bottle of it in the user's households. Shared catalog
    products (household=NULL) can be viewed but not edited."""

    model = Product
    template_name = "inventory/product_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("category__parent", "household")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        product = self.object
        bottles = scope_queryset(product.bottles.all(), self.request.user).select_related(
            "location", "pick_details"
        )
        on_shelf = [b for b in bottles if b.status in ON_THE_SHELF]
        ctx["bottles"] = on_shelf + [b for b in bottles if b.status not in ON_THE_SHELF]
        ctx["on_shelf_count"] = len(on_shelf)
        ctx["can_edit"] = product.household_id is not None
        return ctx


class ProductUpdateView(HouseholdWriteMixin, UpdateView):
    """Edit product-level facts. Write-safe: shared catalog products are a 404."""

    model = Product
    form_class = ProductForm
    template_name = "inventory/product_form.html"

    def get_queryset(self):
        return super().get_queryset().select_related("category")

    def get_context_data(self, **kwargs):
        ctx = super().get_context_data(**kwargs)
        bottles = self.object.bottles.all()
        ctx["bottle_count"] = bottles.count()
        ctx["inherits_proof_count"] = bottles.filter(proof__isnull=True).count()
        return ctx

    def form_valid(self, form):
        messages.success(self.request, f"Saved {form.instance.name}.")
        return super().form_valid(form)

    def get_success_url(self):
        return reverse("product_detail", args=[self.object.pk])


# ---------------------------------------------------------------------------- review queue (#12)


def review_queue(request):
    """Bottles and pantry items flagged needs_review, across the user's households."""
    return render(
        request,
        "inventory/review_queue.html",
        {
            "bottles": review.flagged_bottles(request.user),
            "pantry_items": review.flagged_pantry_items(request.user),
            "several_households": _in_several_households(request.user),
        },
    )


def _mark_reviewed(request, model, pk, name_of):
    obj = get_scoped_object_or_404(model, request, pk=pk)  # write-safe lookup
    if obj.needs_review or obj.review_note:
        obj.needs_review = False
        obj.review_note = ""  # it described the problem, which is now dealt with
        obj.save(update_fields=["needs_review", "review_note", "updated_at"])
    if request.headers.get("HX-Request") == "true":
        # Empty main content removes the row; the nav badge and summary update out of band.
        return render(request, "inventory/_review_done.html", {"oob": True})
    messages.success(request, f"Marked {name_of(obj)} reviewed.")
    return redirect("review_queue")


@require_POST
def review_bottle_done(request, pk):
    return _mark_reviewed(
        request, Bottle.objects.select_related("product"), pk, lambda b: b.product.name
    )


@require_POST
def review_pantry_done(request, pk):
    return _mark_reviewed(request, PantryItem.objects.all(), pk, lambda i: i.name)


# ---------------------------------------------------------------------------- CSV export (#13)


def inventory_export(request):
    """Download the household's bottles and pantry items as CSV (a backup).

    Exports one household: ?household=<id> (one of the user's), else the current one.
    The file re-imports with `import_inventory` without creating duplicates.
    """
    households = request.user.households
    household = request.household
    if hh_id := request.GET.get("household", ""):
        household = get_object_or_404(households, pk=hh_id) if hh_id.isdigit() else None
        if household is None:
            return HttpResponseBadRequest("Unknown household.")
    response = HttpResponse(content_type="text/csv; charset=utf-8")
    stamp = timezone.localdate().isoformat()
    filename = f"myhomepour-{slugify(household.name) or 'household'}-{stamp}.csv"
    response["Content-Disposition"] = f'attachment; filename="{filename}"'
    response["Cache-Control"] = "no-store"  # personal data: don't keep it in caches
    response.write("﻿")  # BOM so Excel reads UTF-8 (the importer accepts it)
    write_csv(household, response)
    return response
