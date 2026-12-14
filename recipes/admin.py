from django.contrib import admin

from core.admin import HouseholdScopedAdmin, ScopedTabularInline

from .models import Recipe, RecipeIngredient


class RecipeIngredientInline(ScopedTabularInline):
    model = RecipeIngredient
    extra = 1
    fields = [
        "order",
        "amount",
        "unit",
        "category",
        "required_style",
        "requires_bottled_in_bond",
        "requires_barrel_proof",
        "product",
        "pantry_item",
        "optional_flag",
        "note",
    ]
    autocomplete_fields = ["product", "pantry_item"]


@admin.register(Recipe)
class RecipeAdmin(HouseholdScopedAdmin):
    list_display = ["name", "glass", "is_house_recipe", "household"]
    list_filter = ["is_house_recipe", "glass"]
    search_fields = ["name", "method", "source"]
    inlines = [RecipeIngredientInline]
