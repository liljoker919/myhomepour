"""Attach the current household to each request and send household-less users
to the create-household step.

`request.household` is the user's default household (owned first). It is a
SimpleLazyObject: test it for truthiness (`if request.household:`), never with
`is None`, which is always False for the wrapper.
Views that must work without a household (auth, onboarding, admin) are exempt:
mark a view with @household_not_required to exempt it.
"""

from django.shortcuts import redirect
from django.utils.functional import SimpleLazyObject

EXEMPT_NAMESPACES = {"admin"}
EXEMPT_URL_NAMES = {
    "login",
    "logout",
    "password_change",
    "password_change_done",
    "password_reset",
    "password_reset_done",
    "password_reset_confirm",
    "password_reset_complete",
}


def household_not_required(view_func):
    view_func.household_not_required = True
    return view_func


def _household_for(request):
    user = request.user
    if not user.is_authenticated:
        return None
    return user.default_household()


class HouseholdMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.household = SimpleLazyObject(lambda: _household_for(request))
        return self.get_response(request)

    def process_view(self, request, view_func, view_args, view_kwargs):
        if not request.user.is_authenticated:
            return None
        if getattr(view_func, "household_not_required", False):
            return None
        match = request.resolver_match
        if match and (match.namespace in EXEMPT_NAMESPACES or match.url_name in EXEMPT_URL_NAMES):
            return None
        if not request.household:
            return redirect("household_create")
        return None
