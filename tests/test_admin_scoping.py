import pytest
from django.contrib.admin.sites import site
from django.contrib.auth.models import Permission
from django.test import RequestFactory

from accounts.models import HouseholdMembership, User
from inventory.models import Bottle, PantryItem, Product, Tasting
from recipes.models import Recipe

pytestmark = pytest.mark.django_db


@pytest.fixture
def staff(household):
    u = User.objects.create_user("member", password="pw", is_staff=True)
    HouseholdMembership.objects.create(user=u, household=household)
    u.user_permissions.set(
        Permission.objects.filter(content_type__app_label__in=["inventory", "recipes", "accounts"])
    )
    return User.objects.get(pk=u.pk)  # drop the permission cache


@pytest.fixture
def superuser(db):
    return User.objects.create_superuser("root", password="pw")


@pytest.fixture
def data(household, other_household, make_bottle):
    mine = make_bottle("Mine", hh=household)
    theirs = make_bottle("Theirs", hh=other_household)
    Tasting.objects.create(bottle=mine, rating=90)
    Tasting.objects.create(bottle=theirs, rating=80)
    PantryItem.objects.create(household=household, name="My Lime")
    PantryItem.objects.create(household=other_household, name="Their Lime")
    Recipe.objects.create(household=household, name="Mine")
    Recipe.objects.create(household=other_household, name="Theirs")
    Recipe.objects.create(household=None, name="Classic")
    return mine, theirs


def request_for(user):
    req = RequestFactory().get("/admin/")
    req.user = user
    return req


def admin_qs(model, user):
    return site._registry[model].get_queryset(request_for(user))


def test_non_superuser_sees_only_own_household(staff, data):
    mine, _theirs = data
    assert list(admin_qs(Bottle, staff)) == [mine]
    assert [t.bottle for t in admin_qs(Tasting, staff)] == [mine]
    assert [i.name for i in admin_qs(PantryItem, staff)] == ["My Lime"]
    assert set(admin_qs(Product, staff).values_list("name", flat=True)) == {"Mine"}


def test_global_rows_visible_but_read_only(staff, data):
    names = set(admin_qs(Recipe, staff).values_list("name", flat=True))
    assert names == {"Mine", "Classic"}
    recipe_admin = site._registry[Recipe]
    classic = Recipe.objects.get(name="Classic")
    own = Recipe.objects.get(name="Mine", household__isnull=False)
    req = request_for(staff)
    assert not recipe_admin.has_change_permission(req, classic)
    assert recipe_admin.has_change_permission(req, own)


def test_superuser_sees_everything(superuser, data):
    assert admin_qs(Bottle, superuser).count() == 2
    assert admin_qs(Recipe, superuser).count() == 3


def test_fk_choices_are_scoped(staff, data, household):
    bottle_admin = site._registry[Bottle]
    field = Bottle._meta.get_field("product")
    formfield = bottle_admin.formfield_for_foreignkey(field, request_for(staff))
    assert list(formfield.queryset.values_list("name", flat=True)) == ["Mine"]
    hh_field = bottle_admin.formfield_for_foreignkey(
        Bottle._meta.get_field("household"), request_for(staff)
    )
    assert list(hh_field.queryset) == [household]


def test_admin_changelist_renders(client, staff, data):
    client.force_login(staff)
    resp = client.get("/admin/inventory/bottle/")
    assert resp.status_code == 200
    body = resp.content.decode()
    assert "Mine" in body and "Theirs" not in body


def test_admin_cannot_open_other_households_bottle(client, staff, data):
    _mine, theirs = data
    client.force_login(staff)
    resp = client.get(f"/admin/inventory/bottle/{theirs.pk}/change/")
    assert resp.status_code == 302  # redirected: object not found in scoped queryset


def test_admin_add_bottle_fills_household_and_added_by(client, staff, data, household):
    client.force_login(staff)
    product = Product.objects.get(name="Mine")
    resp = client.post(
        "/admin/inventory/bottle/add/",
        {
            "household": household.pk,
            "product": product.pk,
            "size_ml": 750,
            "status": "sealed",
            "pick_details-TOTAL_FORMS": 0,
            "pick_details-INITIAL_FORMS": 0,
            "tastings-TOTAL_FORMS": 0,
            "tastings-INITIAL_FORMS": 0,
        },
    )
    assert resp.status_code == 302, resp.content.decode()[:2000]
    new = Bottle.objects.latest("id")
    assert new.added_by == staff and new.remaining_ml == 750


def test_every_admin_page_renders(client, superuser, data, household):
    """Smoke test: every changelist, add page and one change page loads."""
    client.force_login(superuser)
    mine, _ = data
    for model, model_admin in site._registry.items():
        opts = model._meta
        base = f"/admin/{opts.app_label}/{opts.model_name}/"
        assert client.get(base).status_code == 200, base
        if model_admin.has_add_permission(request_for(superuser)):
            assert client.get(base + "add/").status_code == 200, base + "add/"
    for url in (
        f"/admin/inventory/bottle/{mine.pk}/change/",
        f"/admin/inventory/product/{mine.product.pk}/change/",
        f"/admin/accounts/household/{household.pk}/change/",
        "/admin/inventory/bottle/?is_pick=yes",
        "/admin/inventory/bottle/?q=Mine",
    ):
        assert client.get(url).status_code == 200, url


# --------------------------------------------------------------------- bottles are never deleted


def test_superuser_cannot_delete_bottles_in_admin(client, superuser, data):
    mine, _ = data
    client.force_login(superuser)

    changelist = client.get("/admin/inventory/bottle/").content.decode()
    assert "delete_selected" not in changelist  # no bulk delete action
    assert "mark_reviewed" in changelist  # other actions still there

    change = client.get(f"/admin/inventory/bottle/{mine.pk}/change/").content.decode()
    assert 'class="deletelink"' not in change  # the Delete button on the change form
    assert f"/admin/inventory/bottle/{mine.pk}/delete/" not in change

    assert client.get(f"/admin/inventory/bottle/{mine.pk}/delete/").status_code == 403
    assert (
        client.post(f"/admin/inventory/bottle/{mine.pk}/delete/", {"post": "yes"}).status_code
        == 403
    )
    assert Bottle.objects.filter(pk=mine.pk).exists()


def test_bulk_delete_action_refused(client, superuser, data):
    client.force_login(superuser)
    resp = client.post(
        "/admin/inventory/bottle/",
        {"action": "delete_selected", "_selected_action": [b.pk for b in data], "post": "yes"},
    )
    assert resp.status_code in (200, 302)
    assert Bottle.objects.count() == 2


def test_product_admin_bottle_inline_has_no_delete(client, superuser, data):
    mine, _ = data
    client.force_login(superuser)
    page = client.get(f"/admin/inventory/product/{mine.product_id}/change/").content.decode()
    assert "bottles-0-DELETE" not in page
