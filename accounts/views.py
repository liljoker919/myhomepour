from django.contrib import messages
from django.db import transaction
from django.shortcuts import redirect, render

from .forms import HouseholdForm
from .middleware import household_not_required
from .models import HouseholdMembership


@household_not_required
def household_create(request):
    """First-login step: a user with no household creates one and owns it.

    Phase 1 is create-only; other members are added by the owner in the admin.
    """
    if request.user.default_household() is not None:
        return redirect("home")
    form = HouseholdForm(request.POST or None)
    if request.method == "POST" and form.is_valid():
        with transaction.atomic():
            household = form.save()
            HouseholdMembership.objects.create(
                user=request.user, household=household, role=HouseholdMembership.Role.OWNER
            )
        messages.success(request, f"Welcome to {household.name}.")
        return redirect("home")
    return render(request, "accounts/household_create.html", {"form": form})
