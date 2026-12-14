from .review import review_count


def review(request):
    """`review_count` for the nav badge (#12). A callable, so templates only run the
    two COUNT queries when they render the nav (not for htmx partials)."""
    user = getattr(request, "user", None)
    if user is None or not user.is_authenticated:
        return {}
    cache = {}

    def count():
        if "n" not in cache:
            cache["n"] = review_count(user)
        return cache["n"]

    return {"review_count": count}
