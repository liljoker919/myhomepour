from django.contrib.auth.decorators import login_not_required
from django.http import HttpResponse
from django.shortcuts import redirect
from django.template.loader import render_to_string

from accounts.middleware import household_not_required


def home(request):
    """The bottle list is the app's main screen."""
    return redirect("bottle_list")


@login_not_required
@household_not_required
def manifest(request):
    """The web app manifest, so a phone can add myhomepour to its home screen (#15).

    A rendered template rather than a file in core/static/ for three reasons: the
    icon URLs go through {% static %}, so they pick up the hashed names production's
    manifest storage gives them; serving it from the site root keeps the app's scope
    at "/" rather than "/static/"; and the browser fetches it from the login page, so
    it has to work before the user has signed in or created a household.
    """
    body = render_to_string("core/manifest.json", request=request)
    return HttpResponse(body, content_type="application/manifest+json")
