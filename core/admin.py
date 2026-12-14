"""Admin base classes that make the admin household-aware.

Non-superusers only see rows belonging to their households (plus shared global
rows, read-only), only get their own households' rows in FK dropdowns, and get
`household` / `added_by` / `user` filled in automatically.
"""

from django.contrib import admin

from core.scoping import household_ids_for, is_global_row, is_scoped, scope_queryset


def default_household_id(user):
    ids = household_ids_for(user)
    return ids[0] if len(ids) == 1 else None


class HouseholdScopedMixin:
    """Shared by ModelAdmin and inlines."""

    def get_queryset(self, request):
        return scope_queryset(super().get_queryset(request), request.user, superuser_sees_all=True)

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        related = db_field.related_model
        if not request.user.is_superuser:
            from accounts.models import Household

            if related is Household:
                kwargs["queryset"] = Household.objects.filter(
                    pk__in=household_ids_for(request.user)
                )
                if (hid := default_household_id(request.user)) is not None:
                    kwargs.setdefault("initial", hid)
            elif is_scoped(related):
                kwargs["queryset"] = scope_queryset(
                    related._default_manager.all(), request.user, superuser_sees_all=True
                )
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def _readonly_global(self, request, obj):
        return obj is not None and not request.user.is_superuser and is_global_row(obj)

    def has_change_permission(self, request, obj=None):
        if self._readonly_global(request, obj):
            return False
        return super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        if self._readonly_global(request, obj):
            return False
        return super().has_delete_permission(request, obj)


def fill_ownership(obj, user, parent=None):
    """Fill household / added_by / user on a new object if they are empty."""
    field_names = {f.name for f in obj._meta.fields}
    if "household" in field_names and obj.household_id is None:
        parent_household = getattr(parent, "household_id", None)
        if parent_household is not None:
            obj.household_id = parent_household
        elif not getattr(type(obj), "HOUSEHOLD_ALLOWS_GLOBAL", False) or not user.is_superuser:
            obj.household_id = default_household_id(user)
    for name in ("added_by", "user"):
        if name in field_names and getattr(obj, f"{name}_id") is None and obj._state.adding:
            setattr(obj, name, user)


class HouseholdScopedAdmin(HouseholdScopedMixin, admin.ModelAdmin):
    def save_model(self, request, obj, form, change):
        fill_ownership(obj, request.user)
        super().save_model(request, obj, form, change)

    def save_formset(self, request, form, formset, change):
        instances = formset.save(commit=False)
        for obj in instances:
            fill_ownership(obj, request.user, parent=form.instance)
            obj.save()
        for obj in formset.deleted_objects:
            obj.delete()
        formset.save_m2m()


class ScopedTabularInline(HouseholdScopedMixin, admin.TabularInline):
    pass


class ScopedStackedInline(HouseholdScopedMixin, admin.StackedInline):
    pass
