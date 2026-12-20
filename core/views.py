from django.contrib.auth.decorators import login_not_required
from django.db import connection, transaction
from django.http import HttpResponse, JsonResponse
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


@login_not_required
@household_not_required
@transaction.non_atomic_requests
def healthz(request):
    """Uptime check (#51): 200 while the database answers, 503 otherwise. No
    household data, no login, no session -- deliberately public, like the manifest.

    ATOMIC_REQUESTS wraps every view in a transaction before its body runs, so
    a dead connection would fail opening that transaction and surface as an
    uncaught 500 instead of the 503 below; non_atomic_requests opts this view
    out so the try/except here is what actually handles a down database.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})
