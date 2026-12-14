from django.shortcuts import redirect


def home(request):
    """The bottle list is the app's main screen."""
    return redirect("bottle_list")
