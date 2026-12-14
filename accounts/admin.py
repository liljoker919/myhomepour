from django.contrib import admin
from django.contrib.auth.admin import UserAdmin as BaseUserAdmin

from core.admin import HouseholdScopedAdmin, HouseholdScopedMixin, ScopedTabularInline

from .models import Household, HouseholdMembership, User


class MembershipInline(ScopedTabularInline):
    model = HouseholdMembership
    extra = 0
    autocomplete_fields = ["user"]


@admin.register(User)
class UserAdmin(HouseholdScopedMixin, BaseUserAdmin):
    list_display = ["username", "email", "first_name", "last_name", "is_staff"]


@admin.register(Household)
class HouseholdAdmin(HouseholdScopedAdmin):
    list_display = ["name", "created_at"]
    search_fields = ["name"]
    inlines = [MembershipInline]


@admin.register(HouseholdMembership)
class HouseholdMembershipAdmin(HouseholdScopedAdmin):
    list_display = ["user", "household", "role", "joined_at"]
    list_filter = ["role"]
    autocomplete_fields = ["user"]
