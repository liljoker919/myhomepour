from django import forms
from django.contrib import admin
from django.db.models import Count, Q

from core.admin import (
    HouseholdScopedAdmin,
    ScopedStackedInline,
    ScopedTabularInline,
    fill_ownership,
)
from core.scoping import household_ids_for

from .forms import BottlePhotoMixin
from .models import Bottle, Category, Location, PantryItem, PickDetails, Pour, Product, Tasting

# --------------------------------------------------------------------------- filters


class HasPickFilter(admin.SimpleListFilter):
    title = "store pick"
    parameter_name = "is_pick"

    def lookups(self, request, model_admin):
        return [("yes", "Store pick"), ("no", "Standard release")]

    def queryset(self, request, queryset):
        if self.value() == "yes":
            return queryset.filter(pick_details__isnull=False)
        if self.value() == "no":
            return queryset.filter(pick_details__isnull=True)
        return queryset


# --------------------------------------------------------------------------- inlines


class PickDetailsInline(ScopedStackedInline):
    model = PickDetails
    extra = 0
    max_num = 1
    can_delete = True
    verbose_name_plural = "Store pick details (leave empty for standard releases)"


class TastingInline(ScopedStackedInline):
    model = Tasting
    extra = 0
    fields = [("tasted_on", "user", "rating"), "nose", "palate", "finish", "notes"]


class BottleInline(ScopedTabularInline):
    model = Bottle
    extra = 0
    can_delete = False  # bottles are never deleted
    fields = [
        "proof",
        "size_ml",
        "remaining_ml",
        "location",
        "status",
        "sipping_only",
        "needs_review",
    ]
    show_change_link = True


# --------------------------------------------------------------------------- admins


@admin.register(Category)
class CategoryAdmin(admin.ModelAdmin):
    list_display = ["name", "parent", "slug"]
    list_filter = [("parent", admin.RelatedOnlyFieldListFilter)]
    search_fields = ["name", "slug"]
    prepopulated_fields = {"slug": ["name"]}


@admin.register(Location)
class LocationAdmin(HouseholdScopedAdmin):
    list_display = ["name", "household"]
    search_fields = ["name"]


@admin.register(Product)
class ProductAdmin(HouseholdScopedAdmin):
    list_display = [
        "name",
        "category",
        "style",
        "default_proof",
        "age_years",
        "is_bottled_in_bond",
        "is_barrel_proof",
        "bottle_count",
    ]
    list_filter = [
        ("category", admin.RelatedOnlyFieldListFilter),
        "is_bottled_in_bond",
        "is_barrel_proof",
    ]
    search_fields = ["name", "brand", "distillery", "style"]
    list_select_related = ["category"]
    inlines = [BottleInline]
    fieldsets = [
        (None, {"fields": ["household", "name", "brand", "category", "style"]}),
        (
            "Details",
            {
                "fields": [
                    ("age_years", "default_proof"),
                    "mashbill",
                    "distillery",
                    ("is_bottled_in_bond", "is_barrel_proof"),
                ]
            },
        ),
    ]

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        bottle_filter = Q()
        if not request.user.is_superuser:
            bottle_filter = Q(bottles__household__in=household_ids_for(request.user))
        return qs.annotate(_bottle_count=Count("bottles", filter=bottle_filter, distinct=True))

    @admin.display(description="bottles", ordering="_bottle_count")
    def bottle_count(self, obj):
        return obj._bottle_count


class BottleAdminForm(BottlePhotoMixin, forms.ModelForm):
    """Admin uploads get the same processing. No Meta: the admin supplies model and fields."""


@admin.register(Bottle)
class BottleAdmin(HouseholdScopedAdmin):
    form = BottleAdminForm
    list_display = [
        "__str__",
        "category",
        "display_proof",
        "location",
        "status",
        "fill",
        "sipping_only",
        "is_pick",
        "needs_review",
    ]
    list_filter = [
        ("product__category", admin.RelatedOnlyFieldListFilter),
        ("location", admin.RelatedOnlyFieldListFilter),
        "status",
        "sipping_only",
        HasPickFilter,
        "needs_review",
    ]
    search_fields = [
        "product__name",
        "product__brand",
        "pick_details__pick_name",
        "pick_details__barrel_no",
        "notes",
    ]
    list_select_related = ["product__category", "location", "pick_details"]
    autocomplete_fields = ["product"]
    readonly_fields = ["added_by", "import_key", "created_at", "updated_at"]

    def save_model(self, request, obj, form, change):
        fill_ownership(obj, request.user)  # the photo path needs the household
        form.apply_photo(obj)
        super().save_model(request, obj, form, change)

    inlines = [PickDetailsInline, TastingInline]
    actions = ["mark_reviewed"]
    fieldsets = [
        (
            None,
            {
                "fields": [
                    "household",
                    "product",
                    ("proof", "size_ml", "remaining_ml"),
                    "location",
                    ("status", "opened_on"),
                    "sipping_only",
                ]
            },
        ),
        ("Review", {"fields": [("needs_review", "review_note")]}),
        ("Purchase", {"fields": [("purchase_price", "purchased_on")]}),
        ("Notes & photo", {"fields": ["notes", "photo"]}),
        (
            "Record",
            {
                "classes": ["collapse"],
                "fields": ["added_by", "import_key", ("created_at", "updated_at")],
            },
        ),
    ]

    @admin.display(description="category", ordering="product__category__name")
    def category(self, obj):
        return obj.product.category

    @admin.display(description="proof", ordering="proof")
    def display_proof(self, obj):
        return obj.effective_proof

    @admin.display(description="fill", ordering="remaining_ml")
    def fill(self, obj):
        return obj.fill_label

    @admin.display(description="pick", boolean=True)
    def is_pick(self, obj):
        return obj.is_pick

    def has_delete_permission(self, request, obj=None):
        # Bottles are never deleted (not even by superusers): this also removes the
        # "delete selected" bulk action and the delete link. Set status instead.
        return False

    @admin.action(description="Mark selected bottles as reviewed")
    def mark_reviewed(self, request, queryset):
        updated = queryset.update(needs_review=False, review_note="")
        self.message_user(request, f"{updated} bottle(s) marked as reviewed.")


@admin.register(PickDetails)
class PickDetailsAdmin(HouseholdScopedAdmin):
    list_display = ["bottle", "pick_name", "store", "barrel_no", "warehouse", "bottled_on"]
    search_fields = ["pick_name", "store", "barrel_no", "bottle__product__name"]
    list_select_related = ["bottle__product"]
    autocomplete_fields = ["bottle"]


@admin.register(Tasting)
class TastingAdmin(HouseholdScopedAdmin):
    list_display = ["bottle", "user", "tasted_on", "rating"]
    list_filter = ["tasted_on"]
    search_fields = ["bottle__product__name", "nose", "palate", "finish", "notes"]
    list_select_related = ["bottle__product", "user"]
    autocomplete_fields = ["bottle"]


@admin.register(Pour)
class PourAdmin(HouseholdScopedAdmin):
    list_display = ["bottle", "amount_oz", "user", "poured_at"]
    list_select_related = ["bottle__product", "user"]
    autocomplete_fields = ["bottle"]

    def get_form(self, request, obj=None, **kwargs):
        form = super().get_form(request, obj, **kwargs)
        form.base_fields["amount_oz"].help_text = (
            "Saving a pour here does not change the bottle's fill level "
            "(Bottle.record_pour does; the pour UI comes in a later phase)."
        )
        return form


@admin.register(PantryItem)
class PantryItemAdmin(HouseholdScopedAdmin):
    list_display = [
        "name",
        "kind",
        "in_stock",
        "quantity",
        "location",
        "house_recipe",
        "needs_review",
    ]
    list_filter = [
        "kind",
        "in_stock",
        ("location", admin.RelatedOnlyFieldListFilter),
        "needs_review",
    ]
    search_fields = ["name", "notes"]
    list_select_related = ["location", "house_recipe"]
    readonly_fields = ["added_by", "import_key"]
