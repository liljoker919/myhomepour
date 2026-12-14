"""#6 add/edit bottle form: product picker, inline new product, store pick, validation."""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from django.urls import reverse
from django.utils import timezone

from inventory.models import Bottle, Category, Location, PickDetails, Product

pytestmark = pytest.mark.django_db
ADD = reverse("bottle_add")
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def setup(household, other_household, bourbon):
    return {
        "product": Product.objects.create(
            household=household,
            name="Eagle Ten",
            brand="Riverbend",
            category=bourbon,
            default_proof=Decimal("90"),
        ),
        "catalog": Product.objects.create(
            household=None, name="Catalog Rye", category=Category.objects.get(slug="rye")
        ),
        "theirs": Product.objects.create(
            household=other_household, name="Their Eagle", category=bourbon
        ),
        "shelf": Location.objects.create(household=household, name="Bourbon shelf"),
        "their_shelf": Location.objects.create(household=other_household, name="Their shelf"),
    }


def bottle_data(**overrides):
    data = {"product_mode": "existing", "size_ml": "750", "status": "sealed", "pick-is_pick": ""}
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


def html(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- pages


def test_add_page_renders_with_picker(c, setup):
    page = html(c.get(ADD))
    assert "Add a bottle" in page and 'id="product-picker"' in page
    assert 'hx-get="' + reverse("product_search") in page
    assert "Store pick" in page and "<details" in page
    assert 'id="common-sizes"' in page
    assert "needs_review" not in page  # review flags only on edit


def test_list_has_add_button(c, setup):
    assert ADD in html(c.get(reverse("bottle_list")))


def test_add_requires_login(client):
    assert "/accounts/login/" in client.get(ADD).url


# --------------------------------------------------------------------- picker partials


def test_product_search_scoped_and_includes_catalog(c, setup):
    page = html(c.get(reverse("product_search"), {"product_q": "eagle"}, **HTMX))
    assert "Eagle Ten" in page and "Their Eagle" not in page
    assert "Create new product “eagle”" in page
    assert "Catalog Rye" in html(c.get(reverse("product_search"), {"product_q": "rye"}))


def test_product_search_by_brand(c, setup):
    assert "Eagle Ten" in html(c.get(reverse("product_search"), {"product_q": "riverbend"}))


def test_product_search_empty_query_returns_nothing(c, setup):
    assert "<li" not in html(c.get(reverse("product_search"), {"product_q": "  "}))


def test_choose_product_returns_chip_with_hidden_id(c, setup):
    page = html(c.get(reverse("product_choose", args=[setup["product"].pk])))
    assert f'name="product" value="{setup["product"].pk}"' in page and "Change" in page


def test_choose_other_households_product_404(c, setup):
    assert c.get(reverse("product_choose", args=[setup["theirs"].pk])).status_code == 404


def test_new_product_fields_prefilled(c, setup):
    page = html(c.get(reverse("product_new_fields"), {"name": "Old Lantern"}))
    assert 'name="product_mode" value="new"' in page
    assert 'value="Old Lantern"' in page and "Choose a category" in page


# --------------------------------------------------------------------- create


def test_create_with_existing_product(c, setup, user, household):
    resp = c.post(
        ADD, bottle_data(product=setup["product"].pk, proof="91.5", location=setup["shelf"].pk)
    )
    bottle = Bottle.objects.get()
    assert resp.url == reverse("bottle_detail", args=[bottle.pk])
    assert bottle.household == household and bottle.added_by == user
    assert bottle.product == setup["product"] and bottle.proof == Decimal("91.5")
    assert bottle.remaining_ml == 750 and bottle.status == "sealed"
    assert not bottle.is_pick


def test_create_with_catalog_product(c, setup):
    c.post(ADD, bottle_data(product=setup["catalog"].pk))
    assert Bottle.objects.get().product == setup["catalog"]


def test_create_with_new_product_inline(c, setup, household):
    rye = Category.objects.get(slug="rye")
    resp = c.post(
        ADD,
        bottle_data(
            **{
                "product_mode": "new",
                "new_product-name": "Harbor Light Rye",
                "new_product-category": rye.pk,
                "new_product-style": "6 yr",
                "new_product-default_proof": "104",
                "new_product-age_years": "6",
                "new_product-is_bottled_in_bond": "on",
            }
        ),
    )
    assert resp.status_code == 302
    product = Product.objects.get(name="Harbor Light Rye")
    assert product.household == household and product.category == rye
    assert product.default_proof == Decimal("104") and product.age_years == 6
    assert product.is_bottled_in_bond
    assert Bottle.objects.get().product == product


def test_new_product_duplicate_rejected(c, setup, bourbon):
    resp = c.post(
        ADD,
        bottle_data(
            **{
                "product_mode": "new",
                "new_product-name": "eagle ten",
                "new_product-category": bourbon.pk,
            }
        ),
    )
    assert resp.status_code == 200 and "already have" in html(resp)
    assert (
        not Bottle.objects.exists() and Product.objects.filter(household__isnull=False).count() == 2
    )


def test_new_product_errors_keep_new_mode(c, setup):
    resp = c.post(ADD, bottle_data(**{"product_mode": "new", "new_product-name": "Nameless"}))
    page = html(resp)
    assert 'name="product_mode" value="new"' in page and 'value="Nameless"' in page
    assert not Product.objects.filter(name="Nameless").exists()


def test_new_product_proof_validated(c, setup, bourbon):
    resp = c.post(
        ADD,
        bottle_data(
            **{
                "product_mode": "new",
                "new_product-name": "Hot One",
                "new_product-category": bourbon.pk,
                "new_product-default_proof": "250",
            }
        ),
    )
    assert "Proof must be between 1 and 200" in html(resp)
    assert not Product.objects.filter(name="Hot One").exists()


def test_product_required(c, setup):
    resp = c.post(ADD, bottle_data())
    assert "Choose a product or create one." in html(resp)
    assert not Bottle.objects.exists()


def test_other_households_product_rejected(c, setup):
    resp = c.post(ADD, bottle_data(product=setup["theirs"].pk))
    assert resp.status_code == 200 and not Bottle.objects.exists()


def test_other_households_location_rejected(c, setup):
    resp = c.post(ADD, bottle_data(product=setup["product"].pk, location=setup["their_shelf"].pk))
    assert resp.status_code == 200 and not Bottle.objects.exists()


def test_create_store_pick(c, setup):
    c.post(
        ADD,
        bottle_data(
            **{
                "product": setup["product"].pk,
                "proof": "118.4",
                "pick-is_pick": "on",
                "pick-pick_name": "Lakeside ABC 2025",
                "pick-store": "Lakeside ABC",
                "pick-barrel_no": "1142",
                "pick-warehouse": "K",
                "pick-rick": "7",
                "pick-bottled_on": "2025-03-14",
            }
        ),
    )
    bottle = Bottle.objects.get()
    pick = bottle.pick_details
    assert (pick.pick_name, pick.store, pick.barrel_no, pick.warehouse, pick.rick) == (
        "Lakeside ABC 2025",
        "Lakeside ABC",
        "1142",
        "K",
        "7",
    )
    assert pick.bottled_on == date(2025, 3, 14)
    assert bottle.sipping_only is True  # store-pick default


def test_pick_fields_ignored_without_checkbox(c, setup):
    c.post(ADD, bottle_data(product=setup["product"].pk, **{"pick-store": "Somewhere"}))
    assert not PickDetails.objects.exists()


def test_create_open_bottle_gets_opened_today(c, setup):
    c.post(ADD, bottle_data(product=setup["product"].pk, status="open"))
    bottle = Bottle.objects.get()
    assert bottle.opened_on == timezone.localdate() and bottle.remaining_ml == 750


# --------------------------------------------------------------------- validation


@pytest.mark.parametrize("proof", ["0", "0.5", "200.5", "-5"])
def test_proof_out_of_range(c, setup, proof):
    resp = c.post(ADD, bottle_data(product=setup["product"].pk, proof=proof))
    assert "Proof must be between 1 and 200" in html(resp) and not Bottle.objects.exists()


@pytest.mark.parametrize("proof", ["1", "80", "200", "96.48"])
def test_proof_in_range(c, setup, proof):
    assert c.post(ADD, bottle_data(product=setup["product"].pk, proof=proof)).status_code == 302


@pytest.mark.parametrize("size", ["10", "49", "4501", "99999"])
def test_size_out_of_range(c, setup, size):
    resp = c.post(ADD, bottle_data(product=setup["product"].pk, size_ml=size))
    assert "Size must be between 50 and 4,500 ml" in html(resp)


@pytest.mark.parametrize("size", ["50", "375", "1750", "4500"])
def test_size_in_range(c, setup, size):
    c.post(ADD, bottle_data(product=setup["product"].pk, size_ml=size))
    assert Bottle.objects.get().remaining_ml == int(size)


def test_future_dates_rejected(c, setup):
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    resp = c.post(
        ADD,
        bottle_data(
            product=setup["product"].pk, status="open", opened_on=tomorrow, purchased_on=tomorrow
        ),
    )
    assert html(resp).count("That date is in the future.") == 2


def test_sealed_with_opened_date_rejected(c, setup):
    resp = c.post(ADD, bottle_data(product=setup["product"].pk, opened_on="2025-01-01"))
    assert "A sealed bottle can&#x27;t have an opened date." in html(resp)


# --------------------------------------------------------------------- edit


@pytest.fixture
def existing(make_bottle, setup):
    return make_bottle(
        "Eagle Ten",
        proof=Decimal("90"),
        status="open",
        remaining_ml=500,
        opened_on=date(2026, 1, 1),
        location=setup["shelf"],
    )


def edit_url(b):
    return reverse("bottle_edit", args=[b.pk])


def test_edit_page_prefilled(c, existing):
    page = html(c.get(edit_url(existing)))
    assert "Edit bottle" in page and "Eagle Ten" in page and "Change" in page
    assert 'name="proof"' in page and 'value="90.00"' in page
    assert "needs_review" in page


def test_edit_saves_changes(c, existing, setup):
    resp = c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id,
            proof="92",
            status="open",
            opened_on="2026-01-01",
            notes="Better with air",
            size_ml="750",
        ),
    )
    assert resp.url == reverse("bottle_detail", args=[existing.pk])
    existing.refresh_from_db()
    assert existing.proof == Decimal("92") and existing.notes == "Better with air"
    assert existing.remaining_ml == 500  # fill untouched by the form
    assert existing.location is None  # location cleared (not submitted)


def test_edit_shrinking_size_clamps_remaining(c, existing):
    c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id, size_ml="375", status="open", opened_on="2026-01-01"
        ),
    )
    existing.refresh_from_db()
    assert existing.size_ml == 375 and existing.remaining_ml == 375


def test_edit_status_finished_empties(c, existing):
    c.post(
        edit_url(existing),
        bottle_data(product=existing.product_id, status="finished", opened_on="2026-01-01"),
    )
    existing.refresh_from_db()
    assert existing.status == "finished" and existing.remaining_ml == 0


def test_edit_add_and_remove_pick(c, existing):
    c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id,
            status="open",
            opened_on="2026-01-01",
            **{"pick-is_pick": "on", "pick-barrel_no": "0303"},
        ),
    )
    existing.refresh_from_db()
    assert existing.pick_details.barrel_no == "0303" and existing.sipping_only

    page = html(c.get(edit_url(existing)))
    assert '<details class="card pick-section" open>' in page and 'value="0303"' in page

    c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id, status="open", opened_on="2026-01-01", sipping_only="on"
        ),
    )
    existing.refresh_from_db()
    assert not existing.is_pick and Bottle.objects.filter(pk=existing.pk).exists()


def test_edit_clears_needs_review(c, existing):
    Bottle.objects.filter(pk=existing.pk).update(needs_review=True, review_note="Identify")
    c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id, status="open", opened_on="2026-01-01", review_note=""
        ),
    )
    existing.refresh_from_db()
    assert not existing.needs_review


def test_edit_new_product_goes_to_bottles_household(c, existing, household):
    rye = Category.objects.get(slug="rye")
    c.post(
        edit_url(existing),
        bottle_data(
            **{
                "product_mode": "new",
                "new_product-name": "Relabelled Rye",
                "new_product-category": rye.pk,
                "status": "open",
                "opened_on": "2026-01-01",
            }
        ),
    )
    existing.refresh_from_db()
    assert existing.product.name == "Relabelled Rye" and existing.product.household == household


def test_edit_other_households_bottle_404(c, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    assert c.get(edit_url(theirs)).status_code == 404
    assert c.post(edit_url(theirs), bottle_data(product=theirs.product_id)).status_code == 404


def test_edit_cannot_use_other_households_location(c, existing, setup):
    resp = c.post(
        edit_url(existing),
        bottle_data(
            product=existing.product_id,
            status="open",
            opened_on="2026-01-01",
            location=setup["their_shelf"].pk,
        ),
    )
    assert resp.status_code == 200
    existing.refresh_from_db()
    assert existing.location == setup["shelf"]


def test_detail_edit_button_opens_form(c, existing):
    page = html(c.get(reverse("bottle_detail", args=[existing.pk])))
    assert edit_url(existing) in page
    assert c.get(edit_url(existing)).status_code == 200


# ---------------------------------------------------- status transitions (#36 review)


def test_open_bottle_cannot_be_resealed(c, existing):
    resp = c.post(edit_url(existing), bottle_data(product=existing.product_id, status="sealed"))
    assert "An opened bottle can&#x27;t be resealed." in html(resp)
    existing.refresh_from_db()
    assert existing.status == "open" and existing.remaining_ml == 500  # not refilled


def test_finished_bottle_cannot_be_resealed(c, make_bottle):
    b = make_bottle("Done", status="finished", remaining_ml=0, opened_on=date(2026, 1, 1))
    resp = c.post(edit_url(b), bottle_data(product=b.product_id, status="sealed"))
    assert "can&#x27;t be resealed" in html(resp)


def test_unopened_gift_can_be_marked_sealed(c, make_bottle):
    b = make_bottle("Gift", status="gifted")
    resp = c.post(edit_url(b), bottle_data(product=b.product_id, status="sealed"))
    assert resp.status_code == 302
    b.refresh_from_db()
    assert b.status == "sealed" and b.remaining_ml == b.size_ml


def test_finish_then_reopen_restores_previous_fill(c, existing):
    common = {"product": existing.product_id, "opened_on": "2026-01-01"}
    c.post(edit_url(existing), bottle_data(status="finished", **common))
    existing.refresh_from_db()
    assert existing.remaining_ml == 0 and existing.remaining_before_finish == 500

    resp = c.post(edit_url(existing), bottle_data(status="open", **common), follow=True)
    existing.refresh_from_db()
    assert existing.status == "open" and existing.remaining_ml == 500
    assert existing.remaining_before_finish is None
    assert "fill controls" not in html(resp)


def test_reopen_with_unknown_fill_stays_empty_with_note(c, make_bottle):
    b = make_bottle("Imported empty", status="finished", remaining_ml=0, opened_on=date(2026, 1, 1))
    resp = c.post(
        edit_url(b),
        bottle_data(product=b.product_id, status="open", opened_on="2026-01-01"),
        follow=True,
    )
    b.refresh_from_db()
    assert b.status == "open" and b.remaining_ml == 0
    page = html(resp)
    assert "Reopened with no fill level on record" in page and "fill controls" in page


def test_reopen_restore_respects_smaller_size(c, existing):
    common = {"product": existing.product_id, "opened_on": "2026-01-01"}
    c.post(edit_url(existing), bottle_data(status="finished", **common))
    c.post(edit_url(existing), bottle_data(status="open", size_ml="375", **common))
    existing.refresh_from_db()
    assert existing.remaining_ml == 375  # 500 restored, clamped to the new size
