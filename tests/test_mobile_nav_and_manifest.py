"""#15 mobile layout: the compact phone nav and the web app manifest.

The 380px layout itself is checked by hand with screenshots on the PR (see
docs/screenshots/*-380.png); what is testable here is the markup the layout needs
and the manifest the browser reads to install the app.
"""

import json

import pytest
from django.conf import settings
from django.contrib.staticfiles import finders
from django.urls import reverse

pytestmark = pytest.mark.django_db

MANIFEST_URL = "/manifest.webmanifest"


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


def manifest_json(client):
    resp = client.get(MANIFEST_URL)
    assert resp.status_code == 200
    return json.loads(resp.content)


# --------------------------------------------------------------------- manifest


def test_manifest_is_served_as_json(client):
    resp = client.get(MANIFEST_URL)
    assert resp.status_code == 200
    assert resp["Content-Type"] == "application/manifest+json"
    assert json.loads(resp.content)  # valid JSON, not empty


def test_manifest_is_reachable_before_login(client):
    """The browser fetches it from the login page, so LoginRequiredMiddleware
    must not redirect it."""
    assert client.get(MANIFEST_URL).status_code == 200


def test_manifest_works_without_a_household(client, django_user_model):
    """A user mid-onboarding still gets the manifest, not the household redirect."""
    django_user_model.objects.create_user("newbie", password="pw")
    client.login(username="newbie", password="pw")
    assert client.get(MANIFEST_URL).status_code == 200


def test_manifest_has_the_required_keys(client):
    data = manifest_json(client)
    assert data["name"]
    assert data["short_name"]
    assert data["start_url"] == reverse("home")
    assert data["display"] == "standalone"
    assert data["theme_color"].startswith("#")
    assert data["background_color"].startswith("#")
    assert data["scope"] == "/"


def test_manifest_icons_exist_and_cover_the_install_sizes(client):
    icons = manifest_json(client)["icons"]
    assert icons
    for icon in icons:
        path = icon["src"].removeprefix(settings.STATIC_URL)
        assert finders.find(path), f"{icon['src']} is not a static file"
    purposes = {p for icon in icons for p in icon.get("purpose", "any").split()}
    assert "maskable" in purposes  # Android masks the icon to the launcher's shape
    # Scalable artwork covers every launcher size.
    assert all(icon["sizes"] == "any" for icon in icons)


def test_base_links_the_manifest_and_the_icons(c):
    body = c.get(reverse("bottle_list")).content.decode()
    assert f'rel="manifest" href="{MANIFEST_URL}"' in body
    assert 'name="theme-color"' in body
    assert 'rel="icon"' in body


def test_login_page_links_the_manifest(client):
    assert 'rel="manifest"' in client.get(reverse("login")).content.decode()


# --------------------------------------------------------------------- compact nav


def test_bottom_bar_holds_the_three_primary_links(c):
    body = c.get(reverse("bottle_list")).content.decode()
    assert 'class="nav-primary"' in body
    bar = body.split('class="nav-primary"', 1)[1].split("</div>", 1)[0]
    for name in ("bottle_list", "pantry_list", "location_list"):
        assert reverse(name) in bar


def test_account_menu_is_a_details_element_with_the_account_links(c):
    body = c.get(reverse("bottle_list")).content.decode()
    assert '<details class="account-menu">' in body
    menu = body.split('<details class="account-menu">', 1)[1].split("</details>", 1)[0]
    assert reverse("password_change") in menu
    assert reverse("logout") in menu
    assert reverse("admin:index") in menu  # the fixture user is staff
    assert "Test House" in menu


def test_account_menu_hides_admin_from_non_staff(client, household):
    from accounts.models import HouseholdMembership, User

    u = User.objects.create_user("member", password="pw")
    HouseholdMembership.objects.create(user=u, household=household, role="member")
    client.force_login(u)
    body = client.get(reverse("bottle_list")).content.decode()
    menu = body.split('<details class="account-menu">', 1)[1].split("</details>", 1)[0]
    assert reverse("admin:index") not in menu
    assert reverse("logout") in menu


def test_review_badge_is_rendered_exactly_once(c):
    """It is swapped out of band after "Mark reviewed", so a second copy would
    make the swap ambiguous: the primary links are repositioned by CSS, not
    rendered twice."""
    body = c.get(reverse("bottle_list")).content.decode()
    assert body.count('id="nav-review"') == 1
