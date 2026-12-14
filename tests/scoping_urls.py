"""Test-only views exercising the household mixins (the real screens come in #4+).

Responses are plain text so tests can assert on what a view exposed.
"""

from django import forms
from django.http import HttpResponse
from django.urls import include, path, reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView

from core.forms import HouseholdScopedFormMixin
from core.mixins import (
    HouseholdCreateMixin,
    HouseholdQuerysetMixin,
    HouseholdWriteMixin,
    get_scoped_object_or_404,
)
from inventory.models import Bottle, PantryItem, Tasting
from recipes.models import Recipe


class PlainText:
    def render_to_response(self, context, **kwargs):
        if "object_list" in context:
            names = [str(o) for o in context["object_list"]]
            return HttpResponse("\n".join(names), content_type="text/plain")
        if context.get("form") is not None and context["form"].errors:
            return HttpResponse(context["form"].errors.as_json(), status=400)
        obj = context.get("object")
        return HttpResponse(str(obj) if obj else "form")


class BottleForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = Bottle
        fields = ["product", "location", "status", "notes"]


class PantryForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = PantryItem
        fields = ["name", "kind", "location"]


class TastingForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = Tasting
        fields = ["rating", "notes"]


class RecipeForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = Recipe
        fields = ["name", "method"]


def views_for(model, form_class):
    ok = reverse_lazy("done")
    common = {"model": model}
    return {
        "list": type("L", (PlainText, HouseholdQuerysetMixin, ListView), common).as_view(),
        "detail": type("D", (PlainText, HouseholdQuerysetMixin, DetailView), common).as_view(),
        "edit": type(
            "U",
            (PlainText, HouseholdWriteMixin, UpdateView),
            {**common, "form_class": form_class, "success_url": ok},
        ).as_view(),
        "delete": type(
            "X", (PlainText, HouseholdWriteMixin, DeleteView), {**common, "success_url": ok}
        ).as_view(),
        "add": type(
            "C",
            (PlainText, HouseholdCreateMixin, CreateView),
            {**common, "form_class": form_class, "success_url": ok},
        ).as_view(),
    }


class TastingAdd(PlainText, HouseholdCreateMixin, CreateView):
    """Child-row creation: the parent bottle must be fetched through scoping."""

    model = Tasting
    form_class = TastingForm
    success_url = reverse_lazy("done")

    def form_valid(self, form):
        form.instance.bottle = get_scoped_object_or_404(
            Bottle, self.request, pk=self.kwargs["bottle_pk"]
        )
        return super().form_valid(form)


urlpatterns = [path("done/", lambda r: HttpResponse("done"), name="done")]
for prefix, model, form_class in [
    ("bottles", Bottle, BottleForm),
    ("pantry", PantryItem, PantryForm),
    ("tastings", Tasting, TastingForm),
    ("recipes", Recipe, RecipeForm),
]:
    v = views_for(model, form_class)
    urlpatterns += [
        path(f"{prefix}/", v["list"], name=f"{prefix}-list"),
        path(f"{prefix}/add/", v["add"], name=f"{prefix}-add"),
        path(f"{prefix}/<int:pk>/", v["detail"], name=f"{prefix}-detail"),
        path(f"{prefix}/<int:pk>/edit/", v["edit"], name=f"{prefix}-edit"),
        path(f"{prefix}/<int:pk>/delete/", v["delete"], name=f"{prefix}-delete"),
    ]
urlpatterns.append(path("bottles/<int:bottle_pk>/taste/", TastingAdd.as_view(), name="taste"))
# The real app (login, onboarding, admin) alongside the test views.
urlpatterns.append(path("", include("config.urls")))
