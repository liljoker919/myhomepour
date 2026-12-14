from django.db.models import Prefetch
from django.shortcuts import redirect, render
from django.utils.cache import patch_vary_headers
from django.views.decorators.http import require_POST
from django.views.generic import DetailView, ListView

from core.mixins import HouseholdQuerysetMixin, HouseholdWriteMixin, get_scoped_object_or_404

from .filters import DEFAULT_SORT, BottleFilterForm
from .models import Bottle, Tasting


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


class BottleEditPlaceholderView(HouseholdWriteMixin, DetailView):
    """Placeholder until #6 builds the edit form. Write-scoped: another household's
    bottle is a 404 here too."""

    model = Bottle
    template_name = "inventory/bottle_edit_placeholder.html"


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
