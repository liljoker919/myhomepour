from django.utils.cache import patch_vary_headers
from django.views.generic import DetailView, ListView

from core.mixins import HouseholdQuerysetMixin

from .filters import DEFAULT_SORT, BottleFilterForm
from .models import Bottle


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
    """Placeholder until #5 builds the real detail page."""

    model = Bottle
    template_name = "inventory/bottle_detail.html"

    def get_queryset(self):
        return super().get_queryset().select_related("product__category", "location")
