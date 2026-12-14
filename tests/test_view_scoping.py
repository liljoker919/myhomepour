"""View-level household scoping (#3), via the test-only views in tests/scoping_urls.py."""

import pytest

from accounts.models import HouseholdMembership, User
from core.scoping import scope_queryset
from inventory.models import Bottle, Location, PantryItem, Tasting
from recipes.models import Recipe

pytestmark = [pytest.mark.django_db, pytest.mark.urls("tests.scoping_urls")]


@pytest.fixture
def world(household, other_household, make_bottle):
    mine = make_bottle("Mine", hh=household)
    theirs = make_bottle("Theirs", hh=other_household)
    return {
        "bottle": (mine, theirs),
        "tasting": (
            Tasting.objects.create(bottle=mine, rating=90, notes="mine"),
            Tasting.objects.create(bottle=theirs, rating=80, notes="theirs"),
        ),
        "pantry": (
            PantryItem.objects.create(household=household, name="My Lime"),
            PantryItem.objects.create(household=other_household, name="Their Lime"),
        ),
        "recipe": (
            Recipe.objects.create(household=household, name="My Sour"),
            Recipe.objects.create(household=other_household, name="Their Sour"),
        ),
        "classic": Recipe.objects.create(household=None, name="Classic Daiquiri"),
        "their_location": Location.objects.create(household=other_household, name="Their Shelf"),
    }


@pytest.fixture
def logged_in(client, user):
    client.force_login(user)
    return client


def body(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- list


def test_lists_only_show_own_household(logged_in, world):
    assert body(logged_in.get("/bottles/")) == "Mine"
    assert body(logged_in.get("/pantry/")) == "My Lime"
    assert set(body(logged_in.get("/recipes/")).split("\n")) == {"My Sour", "Classic Daiquiri"}
    tastings = body(logged_in.get("/tastings/"))
    assert tastings.startswith("Mine on") and "Theirs" not in tastings


# --------------------------------------------------------------------- read / edit / delete


KINDS = [
    ("bottles", "bottle"),
    ("pantry", "pantry"),
    ("tastings", "tasting"),
    ("recipes", "recipe"),
]


@pytest.mark.parametrize(("prefix", "key"), KINDS)
def test_own_records_readable_and_editable(logged_in, world, prefix, key):
    mine, _ = world[key]
    assert logged_in.get(f"/{prefix}/{mine.pk}/").status_code == 200
    assert logged_in.get(f"/{prefix}/{mine.pk}/edit/").status_code == 200


DELETABLE = [k for k in KINDS if k[0] != "bottles"]  # bottles are never deleted


@pytest.mark.parametrize(("prefix", "key"), KINDS)
@pytest.mark.parametrize("action", ["", "edit/"])
def test_other_households_records_404_on_get(logged_in, world, prefix, key, action):
    _, theirs = world[key]
    assert logged_in.get(f"/{prefix}/{theirs.pk}/{action}").status_code == 404


@pytest.mark.parametrize(("prefix", "key"), DELETABLE)
def test_other_households_delete_page_404(logged_in, world, prefix, key):
    _, theirs = world[key]
    assert logged_in.get(f"/{prefix}/{theirs.pk}/delete/").status_code == 404


@pytest.mark.parametrize(("prefix", "key"), KINDS)
def test_cannot_edit_other_households_records(logged_in, world, prefix, key):
    _, theirs = world[key]
    payload = {
        "name": "hacked",
        "notes": "hacked",
        "rating": 1,
        "kind": "other",
        "status": "open",
        "product": theirs.pk,
    }
    assert logged_in.post(f"/{prefix}/{theirs.pk}/edit/", payload).status_code == 404
    theirs.refresh_from_db()
    assert "hacked" not in [getattr(theirs, f, None) for f in ("name", "notes")]


@pytest.mark.parametrize(("prefix", "key"), DELETABLE)
def test_cannot_delete_other_households_records(logged_in, world, prefix, key):
    _, theirs = world[key]
    assert logged_in.post(f"/{prefix}/{theirs.pk}/delete/").status_code == 404
    assert type(theirs).objects.filter(pk=theirs.pk).exists()


def test_shared_rows_are_readable_but_not_writable(logged_in, world):
    classic = world["classic"]
    assert logged_in.get(f"/recipes/{classic.pk}/").status_code == 200
    assert logged_in.get(f"/recipes/{classic.pk}/edit/").status_code == 404
    assert logged_in.post(f"/recipes/{classic.pk}/delete/").status_code == 404


# --------------------------------------------------------------------- forms can't reach across


def test_form_rejects_other_households_location(logged_in, world):
    mine, _ = world["bottle"]
    resp = logged_in.post(
        f"/bottles/{mine.pk}/edit/",
        {"product": mine.product_id, "location": world["their_location"].pk, "status": "open"},
    )
    assert resp.status_code == 400 and "location" in body(resp)
    mine.refresh_from_db()
    assert mine.location is None


def test_form_rejects_other_households_product(logged_in, world):
    mine, theirs = world["bottle"]
    resp = logged_in.post(
        f"/bottles/{mine.pk}/edit/", {"product": theirs.product_id, "status": "open"}
    )
    assert resp.status_code == 400 and "product" in body(resp)


def test_cannot_attach_tasting_to_other_households_bottle(logged_in, world):
    _, theirs = world["bottle"]
    assert logged_in.post(f"/bottles/{theirs.pk}/taste/", {"rating": 50}).status_code == 404
    assert not Tasting.objects.filter(bottle=theirs, rating=50).exists()


# --------------------------------------------------------------------- creates


def test_create_goes_to_request_household(logged_in, world, user, household):
    mine, _ = world["bottle"]
    resp = logged_in.post("/bottles/add/", {"product": mine.product_id, "status": "sealed"})
    assert resp.status_code == 302
    new = Bottle.objects.latest("id")
    assert new.household == household and new.added_by == user


def test_create_child_row_records_user(logged_in, world, user):
    mine, _ = world["bottle"]
    assert logged_in.post(f"/bottles/{mine.pk}/taste/", {"rating": 77}).status_code == 302
    tasting = Tasting.objects.get(rating=77)
    assert tasting.bottle == mine and tasting.user == user


def test_reads_span_all_households_but_creates_use_current(client, user, world, other_household):
    """Rule: reads scope to all of the user's households; creates use request.household."""
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    client.force_login(user)
    assert set(body(client.get("/bottles/")).split("\n")) == {"Mine", "Theirs"}
    client.post("/pantry/add/", {"name": "New Bitters", "kind": "bitters"})
    assert PantryItem.objects.get(name="New Bitters").household.name == "Test House"  # owned


# --------------------------------------------------------------------- superusers


@pytest.fixture
def superuser_in_household(household):
    root = User.objects.create_superuser("root", password="pw")
    HouseholdMembership.objects.create(user=root, household=household, role="owner")
    return root


def test_superuser_sees_only_own_household_in_views(client, superuser_in_household, world):
    client.force_login(superuser_in_household)
    assert body(client.get("/bottles/")) == "Mine"
    _, theirs = world["bottle"]
    assert client.get(f"/bottles/{theirs.pk}/").status_code == 404


def test_superuser_still_sees_everything_in_admin(client, superuser_in_household, world):
    client.force_login(superuser_in_household)
    page = body(client.get("/admin/inventory/bottle/"))
    assert "Mine" in page and "Theirs" in page


def test_scope_queryset_superuser_flag(superuser_in_household, world):
    qs = Bottle.objects.all()
    assert scope_queryset(qs, superuser_in_household).count() == 1
    assert scope_queryset(qs, superuser_in_household, superuser_sees_all=True).count() == 2


# --------------------------------------------------------------------- login / onboarding


def test_views_require_login(client, world):
    mine, _ = world["bottle"]
    for url in ("/bottles/", f"/bottles/{mine.pk}/", "/bottles/add/"):
        assert "/accounts/login/" in client.get(url).url


def test_household_less_user_is_sent_to_onboarding(client, world):
    loner = User.objects.create_user("loner", password="pw")
    client.force_login(loner)
    assert client.get("/bottles/").url == "/accounts/household/new/"


# --------------------------------------------------------------------- review fixes


def test_own_deletable_record_can_be_deleted(logged_in, world):
    mine, _ = world["pantry"]
    assert logged_in.post(f"/pantry/{mine.pk}/delete/").status_code == 302
    assert not PantryItem.objects.filter(pk=mine.pk).exists()


def test_delete_view_refused_for_bottles():
    from django.core.exceptions import ImproperlyConfigured
    from django.views.generic import DeleteView

    from core.mixins import HouseholdWriteMixin

    class BottleDelete(HouseholdWriteMixin, DeleteView):
        model = Bottle

    with pytest.raises(ImproperlyConfigured, match="never deleted"):
        BottleDelete.as_view()
    with pytest.raises(ImproperlyConfigured):  # model passed to as_view() is caught too
        type("D", (HouseholdWriteMixin, DeleteView), {}).as_view(model=Bottle)


def test_cannot_add_ingredient_to_shared_recipe(logged_in, world):
    classic = world["classic"]
    url = f"/recipes/{classic.pk}/ingredients/add/"
    assert logged_in.get(url).status_code == 404
    mine_lime, _ = world["pantry"]
    assert logged_in.post(url, {"pantry_item": mine_lime.pk, "unit": "oz"}).status_code == 404
    assert not classic.ingredients.exists()


def test_ingredient_add_scoped_to_parent(logged_in, world):
    my_recipe, their_recipe = world["recipe"]
    my_lime, their_lime = world["pantry"]
    url = f"/recipes/{my_recipe.pk}/ingredients/add/"
    assert logged_in.post(url, {"pantry_item": my_lime.pk, "unit": "oz"}).status_code == 302
    assert my_recipe.ingredients.get().pantry_item == my_lime
    resp = logged_in.post(url, {"pantry_item": their_lime.pk, "unit": "oz"})
    assert resp.status_code == 400 and "pantry_item" in body(resp)
    other = f"/recipes/{their_recipe.pk}/ingredients/add/"
    assert logged_in.post(other, {"pantry_item": my_lime.pk}).status_code == 404


def test_parent_views_redirect_anonymous_to_login(client, world):
    mine, _ = world["bottle"]
    assert "/accounts/login/" in client.get(f"/bottles/{mine.pk}/taste/").url


@pytest.fixture
def two_household_user(client, user, other_household, world):
    """`user` owns Test House (A, request.household) and is a member of Other House (B)."""
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    client.force_login(user)
    return client


def test_form_choices_limited_to_the_objects_household(two_household_user, world):
    client = two_household_user
    mine, theirs = world["bottle"]  # A's bottle, B's bottle
    b_location = world["their_location"]

    # A's bottle cannot point at B's location, even though the user belongs to B.
    resp = client.post(
        f"/bottles/{mine.pk}/edit/",
        {"product": mine.product_id, "location": b_location.pk, "status": "open"},
    )
    assert resp.status_code == 400 and "location" in body(resp)
    mine.refresh_from_db()
    assert mine.location is None

    # B's bottle may use B's location: edits follow the object's own household.
    resp = client.post(
        f"/bottles/{theirs.pk}/edit/",
        {"product": theirs.product_id, "location": b_location.pk, "status": "open"},
    )
    assert resp.status_code == 302
    theirs.refresh_from_db()
    assert theirs.location == b_location


def test_create_choices_limited_to_request_household(two_household_user, world):
    mine, theirs = world["bottle"]
    resp = two_household_user.post(
        "/bottles/add/", {"product": theirs.product_id, "status": "sealed"}
    )
    assert resp.status_code == 400 and "product" in body(resp)  # B's product, A is current
    resp = two_household_user.post(
        "/bottles/add/",
        {"product": mine.product_id, "location": world["their_location"].pk, "status": "sealed"},
    )
    assert resp.status_code == 400 and "location" in body(resp)


def test_household_id_of_follows_lookup(world, household):
    from core.scoping import household_id_of

    mine, _ = world["bottle"]
    tasting, _ = world["tasting"]
    assert household_id_of(mine) == household.pk  # "household"
    assert household_id_of(tasting) == household.pk  # "bottle__household"
    assert household_id_of(household) == household.pk  # "id"
    assert household_id_of(world["classic"]) is None  # shared row
    assert household_id_of(Tasting()) is None  # unsaved child without a parent
