"""Test settings: fast hashing, temp media. Uses DATABASE_URL (Postgres)."""

import tempfile

from .dev import *  # noqa: F403

PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]
MEDIA_ROOT = tempfile.mkdtemp(prefix="myhomepour-test-media-")
