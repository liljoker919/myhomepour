import re

import pytest
from django.core import mail
from django.urls import reverse

from accounts.models import Household, HouseholdMembership, User

pytestmark = pytest.mark.django_db


@pytest.fixture
def no_household_user(db):
    return User.objects.create_user("newbie", email="newbie@example.com", password="pw-12345-x")


# --------------------------------------------------------------------- login required


@pytest.mark.parametrize("url", ["/", "/accounts/household/new/", "/accounts/password_change/"])
def test_views_require_login(client, url):
    resp = client.get(url)
    assert resp.status_code == 302
    assert resp.url.startswith(reverse("login"))


@pytest.mark.parametrize(
    "name", ["login", "password_reset", "password_reset_done", "password_reset_complete"]
)
def test_auth_pages_are_public(client, name):
    assert client.get(reverse(name)).status_code == 200


def test_admin_still_uses_admin_login(client):
    resp = client.get("/admin/")
    assert resp.status_code == 302
    assert "/admin/login/" in resp.url


def test_static_files_do_not_require_login(client):
    resp = client.get("/static/vendor/htmx.min.js")
    assert resp.status_code == 200


# --------------------------------------------------------------------- base layout


def test_base_layout(client, user):
    client.force_login(user)
    body = client.get("/", follow=True).content.decode()  # "/" redirects to the bottle list
    assert "vendor/htmx.min.js" in body
    assert 'hx-headers=\'{"X-CSRFToken": "' in body
    assert "css/app.css" in body
    assert "Test House" in body  # household name in the nav
    assert reverse("logout") in body


# --------------------------------------------------------------------- login / logout


def test_login_and_redirect_home(client, user):
    resp = client.post(reverse("login"), {"username": "owner", "password": "pw"})
    assert resp.status_code == 302 and resp.url == reverse("home")
    assert client.get("/").url == reverse("bottle_list")
    assert client.get(reverse("bottle_list")).status_code == 200


def test_login_respects_next(client, user):
    resp = client.post(
        reverse("login") + "?next=/accounts/password_change/",
        {"username": "owner", "password": "pw", "next": "/accounts/password_change/"},
    )
    assert resp.url == "/accounts/password_change/"


def test_bad_login_shows_error(client, user):
    resp = client.post(reverse("login"), {"username": "owner", "password": "wrong"})
    assert resp.status_code == 200
    assert "errorlist" in resp.content.decode()


def test_logout_is_post_and_redirects_to_login(client, user):
    client.force_login(user)
    resp = client.post(reverse("logout"))
    assert resp.status_code == 302 and resp.url == reverse("login")
    assert client.get("/").status_code == 302


# --------------------------------------------------------------------- password reset


def test_password_reset_flow(client, no_household_user):
    resp = client.post(reverse("password_reset"), {"email": "newbie@example.com"})
    assert resp.url == reverse("password_reset_done")
    assert len(mail.outbox) == 1
    assert mail.outbox[0].subject == "Reset your myhomepour password"
    link = re.search(r"https?://[^/]+(/accounts/reset/\S+/)", mail.outbox[0].body).group(1)

    resp = client.get(link, follow=True)  # redirects to the set-password URL
    assert resp.context["validlink"]
    set_url = resp.redirect_chain[-1][0]
    resp = client.post(
        set_url, {"new_password1": "a-new-Passw0rd!", "new_password2": "a-new-Passw0rd!"}
    )
    assert resp.url == reverse("password_reset_complete")
    no_household_user.refresh_from_db()
    assert no_household_user.check_password("a-new-Passw0rd!")


def test_password_reset_unknown_email_sends_nothing(client):
    resp = client.post(reverse("password_reset"), {"email": "nobody@example.com"})
    assert resp.url == reverse("password_reset_done")  # no account enumeration
    assert mail.outbox == []


def test_password_change(client, user):
    client.force_login(user)
    resp = client.post(
        reverse("password_change"),
        {
            "old_password": "pw",
            "new_password1": "a-new-Passw0rd!",
            "new_password2": "a-new-Passw0rd!",
        },
    )
    assert resp.url == reverse("password_change_done")


# --------------------------------------------------------------------- onboarding


def test_first_login_without_household_goes_to_create_step(client, no_household_user):
    resp = client.post(
        reverse("login"), {"username": "newbie", "password": "pw-12345-x"}, follow=True
    )
    assert resp.redirect_chain[-1][0] == reverse("household_create")
    assert "Create your household" in resp.content.decode()


def test_create_household_makes_user_owner(client, no_household_user):
    client.force_login(no_household_user)
    resp = client.post(reverse("household_create"), {"name": "Newbie Bar"})
    assert resp.url == reverse("home")
    household = Household.objects.get(name="Newbie Bar")
    membership = HouseholdMembership.objects.get(user=no_household_user)
    assert membership.household == household and membership.role == "owner"
    assert "Newbie Bar" in client.get("/", follow=True).content.decode()


def test_create_household_requires_name(client, no_household_user):
    client.force_login(no_household_user)
    resp = client.post(reverse("household_create"), {"name": ""})
    assert resp.status_code == 200
    assert not Household.objects.exists()


def test_user_with_household_skips_create_step(client, user):
    client.force_login(user)
    assert client.get(reverse("household_create")).url == reverse("home")
    client.post(reverse("household_create"), {"name": "Second"})
    assert not Household.objects.filter(name="Second").exists()


def test_household_less_user_can_still_change_password_and_log_out(client, no_household_user):
    client.force_login(no_household_user)
    assert client.get(reverse("password_change")).status_code == 200
    assert client.post(reverse("logout")).url == reverse("login")


def test_household_less_superuser_can_use_admin(client):
    root = User.objects.create_superuser("root", password="pw")
    client.force_login(root)
    assert client.get("/admin/").status_code == 200
    assert client.get("/").url == reverse("household_create")


def test_request_household_prefers_owned(client, user, other_household):
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    client.force_login(user)
    resp = client.get("/")
    assert resp.wsgi_request.household.name == "Test House"
