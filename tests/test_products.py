"""#30 product page: every bottle of a product, and editing product-level facts."""

from decimal import Decimal

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import HouseholdMembership
from inventory.models import Category, PickDetails, Product

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def product(household, bourbon):
    return Product.objects.create(
        household=household, name="Eagle Ten", category=bourbon, default_proof=Decimal("90")
    )


@pytest.fixture
def bottles(product, make_bottle, household):
    from inventory.models import Bottle

    open_ = Bottle.objects.create(
        household=household, product=product, status="open", remaining_ml=400
    )
    pick = Bottle.objects.create(
        household=household, product=product, proof=Decimal("118.2"), status="sealed"
    )
    PickDetails.objects.create(bottle=pick, pick_name="Fake Store Pick", barrel_no="77")
    done = Bottle.objects.create(
        household=household, product=product, status="finished", remaining_ml=0
    )
    return {"open": open_, "pick": pick, "done": done}


def detail_url(p):
    return reverse("product_detail", args=[p.pk])


def edit_url(p):
    return reverse("product_edit", args=[p.pk])


def html(resp):
    return resp.content.decode()


def form_data(product, **overrides):
    data = {
        "name": product.name,
        "category": product.category_id,
        "style": product.style,
        "brand": product.brand,
        "distillery": product.distillery,
        "age_years": product.age_years or "",
        "default_proof": product.default_proof or "",
        "mashbill": product.mashbill,
    }
    data.update(overrides)
    return data


# --------------------------------------------------------------------- detail


def test_detail_lists_every_bottle_on_shelf_first(c, product, bottles):
    page = html(c.get(detail_url(product)))
    assert "<h1>Eagle Ten</h1>" in page and 'Your bottles <span class="muted">(3)</span>' in page
    for b in bottles.values():
        assert reverse("bottle_detail", args=[b.pk]) in page
    assert page.index(reverse("bottle_detail", args=[bottles["done"].pk])) > page.index(
        reverse("bottle_detail", args=[bottles["pick"].pk])
    )
    assert "Fake Store Pick" in page and "118.2 proof" in page and ">Finished<" in page
    assert "2 on the shelf, 3 in all." in page
    assert f'href="{edit_url(product)}"' in page


def test_detail_shows_usual_proof(c, product):
    assert "<dt>Usual proof</dt><dd>90</dd>" in html(c.get(detail_url(product)))


def test_bottle_page_links_to_product(c, bottles, product):
    page = html(c.get(reverse("bottle_detail", args=[bottles["open"].pk])))
    assert f'href="{detail_url(product)}"' in page
    assert '<dt>Proof</dt><dd>90 <span class="muted">(product default)</span>' in page


def test_other_households_product_404(c, other_household, bourbon):
    theirs = Product.objects.create(household=other_household, name="Theirs", category=bourbon)
    assert c.get(detail_url(theirs)).status_code == 404
    assert c.get(edit_url(theirs)).status_code == 404
    assert c.post(edit_url(theirs), form_data(theirs, name="Mine")).status_code == 404


def test_global_product_readable_not_editable(c, bourbon, household, other_household):
    from inventory.models import Bottle

    shared = Product.objects.create(household=None, name="Catalog Bourbon", category=bourbon)
    mine = Bottle.objects.create(household=household, product=shared)
    theirs = Bottle.objects.create(household=other_household, product=shared)
    page = html(c.get(detail_url(shared)))
    assert "Shared catalog" in page and "read-only" in page
    assert edit_url(shared) not in page
    assert reverse("bottle_detail", args=[mine.pk]) in page
    assert reverse("bottle_detail", args=[theirs.pk]) not in page  # only your households
    assert c.get(edit_url(shared)).status_code == 404
    resp = c.post(edit_url(shared), form_data(shared, brand="Hijacked"))
    assert resp.status_code == 404
    shared.refresh_from_db()
    assert shared.brand == ""


def test_requires_login(client, product):
    assert "/accounts/login/" in client.get(detail_url(product)).url
    assert "/accounts/login/" in client.post(edit_url(product), form_data(product)).url


# --------------------------------------------------------------------- edit


def test_edit_page_says_what_it_affects(c, product, bottles):
    page = html(c.get(edit_url(product)))
    assert "Changes apply to all 3 bottles of Eagle Ten." in page
    assert "2 of them have no proof of their own and show the usual proof." in page


def test_edit_form_has_no_barrel_specific_fields(c, product):
    page = html(c.get(edit_url(product)))
    for field in (
        "name",
        "category",
        "style",
        "brand",
        "distillery",
        "age_years",
        "default_proof",
        "mashbill",
        "is_bottled_in_bond",
        "is_barrel_proof",
    ):
        assert f'name="{field}"' in page
    for barrel_specific in ('name="proof"', "barrel_no", "pick_name", "warehouse", "rick"):
        assert barrel_specific not in page


def test_edit_saves_product_facts(c, product, bottles):
    rye = Category.objects.get(slug="rye")
    resp = c.post(
        edit_url(product),
        form_data(
            product,
            name="Eagle  Ten Rye",
            category=rye.pk,
            style="Small batch",
            brand="Fake Eagle Co",
            distillery="Fake Distilling",
            age_years="10",
            default_proof="101.5",
            mashbill="95% rye, 5% malted barley",
            is_bottled_in_bond="on",
        ),
    )
    assert resp.status_code == 302 and resp.url == detail_url(product)
    product.refresh_from_db()
    assert (product.name, product.category, product.brand, product.distillery) == (
        "Eagle Ten Rye",
        rye,
        "Fake Eagle Co",
        "Fake Distilling",
    )
    assert (product.age_years, product.default_proof, product.is_bottled_in_bond) == (
        10,
        Decimal("101.5"),
        True,
    )
    assert product.mashbill == "95% rye, 5% malted barley"
    # Shared by its bottles: the open one (no own proof) now shows 101.5, the pick keeps 118.2.
    bottles["open"].refresh_from_db()
    bottles["pick"].refresh_from_db()
    assert bottles["open"].effective_proof == Decimal("101.5")
    assert bottles["pick"].effective_proof == Decimal("118.2")
    assert bottles["pick"].pick_details.barrel_no == "77"


def test_clearing_optional_facts(c, product):
    product.brand, product.age_years = "Old brand", 8
    product.save()
    c.post(edit_url(product), form_data(product, brand="", age_years="", default_proof=""))
    product.refresh_from_db()
    assert (product.brand, product.age_years, product.default_proof) == ("", None, None)


def test_duplicate_name_in_category_rejected(c, product, household, bourbon):
    Product.objects.create(household=household, name="Cedar Ridge", category=bourbon)
    resp = c.post(edit_url(product), form_data(product, name="cedar ridge"))
    assert "You already have &quot;cedar ridge&quot; in Bourbon." in html(resp)
    product.refresh_from_db()
    assert product.name == "Eagle Ten"


def test_same_name_in_other_category_or_household_ok(c, product, household, other_household):
    rye = Category.objects.get(slug="rye")
    Product.objects.create(household=household, name="Cedar Ridge", category=rye)
    Product.objects.create(household=other_household, name="Cedar Ridge", category=product.category)
    assert c.post(edit_url(product), form_data(product, name="Cedar Ridge")).status_code == 302


def test_keeping_own_name_is_not_a_duplicate(c, product):
    assert c.post(edit_url(product), form_data(product, name="EAGLE TEN")).status_code == 302


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("default_proof", "250", "Proof must be between 1 and 200"),
        ("default_proof", "0", "Proof must be between 1 and 200"),
        ("age_years", "0", "Age must be between 1 and 100 years."),
        ("age_years", "150", "Age must be between 1 and 100 years."),
        ("name", "", "This field is required."),
        ("category", "", "This field is required."),
    ],
)
def test_validation_messages(c, product, field, value, message):
    resp = c.post(edit_url(product), form_data(product, **{field: value}))
    assert resp.status_code == 200 and message in html(resp)


def test_member_of_two_households_checks_duplicates_in_products_own(
    c, user, product, other_household
):
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    Product.objects.create(household=other_household, name="Cedar Ridge", category=product.category)
    assert c.post(edit_url(product), form_data(product, name="Cedar Ridge")).status_code == 302
    product.refresh_from_db()
    assert product.household_id != other_household.pk


def test_edit_requires_csrf(user, product):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(edit_url(product), form_data(product, brand="x")).status_code == 403
