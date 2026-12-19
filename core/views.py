from django.contrib.auth.decorators import login_not_required
from django.db import connection
from django.http import JsonResponse
from django.shortcuts import redirect

from accounts.middleware import household_not_required


def home(request):
    """The bottle list is the app's main screen."""
    return redirect("bottle_list")


@login_not_required
@household_not_required
def healthz(request):
    """Uptime check (#51): 200 while the database answers, 503 otherwise. No
    household data, no login, no session -- the one deliberately public view."""
    try:
        with connection.cursor() as cursor:
            cursor.execute("SELECT 1")
    except Exception:
        return JsonResponse({"status": "error"}, status=503)
    return JsonResponse({"status": "ok"})
