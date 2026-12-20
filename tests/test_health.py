"""#51 (item 1): /healthz/ is the one deliberately public view, used by the
production HEALTHCHECK and uptime monitoring."""

import pytest
from django.db import connection
from django.test import override_settings
from django.urls import reverse

pytestmark = pytest.mark.django_db


def test_healthz_ok_without_login(client):
    resp = client.get(reverse("healthz"))
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok"}


def test_healthz_does_not_redirect_household_less_user(client, django_user_model):
    user = django_user_model.objects.create_user("lonely", password="pw-12345-x")
    client.force_login(user)
    resp = client.get(reverse("healthz"))
    assert resp.status_code == 200


@override_settings(SECURE_SSL_REDIRECT=True, SECURE_REDIRECT_EXEMPT=[r"^healthz/$"])
def test_healthz_exempt_from_ssl_redirect(client):
    """The container's own HEALTHCHECK calls plain http://127.0.0.1:8000/healthz/,
    with nothing in front to set X-Forwarded-Proto; it must not be redirected."""
    resp = client.get(reverse("healthz"))
    assert resp.status_code == 200


def test_healthz_503_when_database_is_down(client, monkeypatch):
    def broken_cursor(*args, **kwargs):
        raise OSError("database is down")

    monkeypatch.setattr(connection, "cursor", broken_cursor)
    resp = client.get(reverse("healthz"))
    assert resp.status_code == 503
    assert resp.json() == {"status": "error"}
