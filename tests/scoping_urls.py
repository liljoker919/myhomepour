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
    ParentObjectMixin,
)
from inventory.models import Bottle, PantryItem, Tasting
from recipes.models import Recipe, RecipeIngredient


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


class IngredientForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = RecipeIngredient
        fields = ["pantry_item", "amount", "unit"]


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
        "delete": None
        if getattr(model, "NO_DELETE", False)
        else type(
            "X", (PlainText, HouseholdWriteMixin, DeleteView), {**common, "success_url": ok}
        ).as_view(),
        "add": type(
            "C",
            (PlainText, HouseholdCreateMixin, CreateView),
            {**common, "form_class": form_class, "success_url": ok},
        ).as_view(),
    }


class TastingAdd(PlainText, ParentObjectMixin, HouseholdCreateMixin, CreateView):
    model = Tasting
    form_class = TastingForm
    parent_model = Bottle
    parent_field = "bottle"
    success_url = reverse_lazy("done")


class IngredientAdd(PlainText, ParentObjectMixin, HouseholdCreateMixin, CreateView):
    model = RecipeIngredient
    form_class = IngredientForm
    parent_model = Recipe
    parent_field = "recipe"
    success_url = reverse_lazy("done")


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
    ]
    if v["delete"]:
        urlpatterns.append(path(f"{prefix}/<int:pk>/delete/", v["delete"], name=f"{prefix}-delete"))
urlpatterns += [
    path("bottles/<int:parent_pk>/taste/", TastingAdd.as_view(), name="taste"),
    path("recipes/<int:parent_pk>/ingredients/add/", IngredientAdd.as_view(), name="add-ingr"),
]
# The real app (login, onboarding, admin) alongside the test views.
urlpatterns.append(path("", include("config.urls")))
