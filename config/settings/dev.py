"""Development defaults: debug on, permissive hosts, insecure key allowed."""

from .base import *  # noqa: F403
from .base import env

DEBUG = env.bool("DJANGO_DEBUG", default=True)
SECRET_KEY = env("DJANGO_SECRET_KEY", default="dev-insecure-key-do-not-use-in-production")
ALLOWED_HOSTS = env.list(
    "DJANGO_ALLOWED_HOSTS",
    default=["localhost", "127.0.0.1", "0.0.0.0"],  # nosec B104 -- dev-only Host header allowlist, not a socket bind
)

# Serve static files straight from app directories; no collectstatic needed in dev.
WHITENOISE_USE_FINDERS = True
WHITENOISE_AUTOREFRESH = True
