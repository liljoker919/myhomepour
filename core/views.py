from django.contrib.auth.decorators import login_not_required
from django.db import connection, transaction
from django.http import JsonResponse
from django.shortcuts import redirect

from accounts.middleware import household_not_required


def home(request):
    """The bottle list is the app's main screen."""
    return redirect("bottle_list")


@login_not_required
@household_not_required
@transaction.non_atomic_requests
def healthz(request):
    """Uptime check (#51): 200 while the database answers, 503 otherwise. No
    household data, no login, no session -- the one deliberately public view.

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
