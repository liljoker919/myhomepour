"""#5 bottle detail page and the sipping-only toggle."""

import io
from datetime import date
from decimal import Decimal

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client
from django.urls import reverse
from PIL import Image

from inventory.models import Bottle, Location, PickDetails, Tasting

pytestmark = pytest.mark.django_db
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def bottle(make_bottle, household):
    b = make_bottle(
        "Lakeside Single Barrel",
        proof=Decimal("118.40"),
        status="open",
        size_ml=750,
        remaining_ml=375,
        opened_on=date(2026, 11, 1),
        location=Location.objects.create(household=household, name="Bourbon shelf"),
        notes="Southport ABC, barrel 0303",
    )
    b.product.style = "Barrel proof store pick"
    b.product.is_barrel_proof = True
    b.product.save()
    return b


def url(b):
    return reverse("bottle_detail", args=[b.pk])


def html(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- page contents


def test_shows_product_and_shelf_facts(c, bottle):
    page = html(c.get(url(bottle)))
    for text in [
        "Lakeside Single Barrel",
        "Whiskey › Bourbon",
        "Barrel proof store pick",
        "118.4",
        "½",
        "375 / 750 ml",
        "Open",
        "opened Nov 1, 2026",
        "Bourbon shelf",
        "Barrel proof",
        "Southport ABC, barrel 0303",
    ]:
        assert text in page, text
    assert 'style="width: 50%"' in page  # fill meter


def test_product_default_proof_is_labelled(c, make_bottle):
    b = make_bottle("Default Proof Bourbon")
    b.product.default_proof = Decimal("90")
    b.product.save()
    assert "(product default)" in html(c.get(url(b)))


def test_pick_details_shown_when_present(c, bottle):
    assert "Store pick" not in html(c.get(url(bottle)))
    PickDetails.objects.create(
        bottle=bottle,
        pick_name="Southport ABC 2025",
        store="Southport ABC",
        barrel_no="0303",
        warehouse="K",
        rick="12",
        bottled_on=date(2025, 3, 14),
    )
    page = html(c.get(url(bottle)))
    for text in ["Store pick", "Southport ABC 2025", "0303", "Warehouse", "Rick", "Mar 14, 2025"]:
        assert text in page, text


def test_pick_without_details_says_so(c, bottle):
    PickDetails.objects.create(bottle=bottle)
    assert "No pick details recorded yet." in html(c.get(url(bottle)))


def test_tastings_newest_first_and_only_this_bottle(c, bottle, make_bottle, user):
    Tasting.objects.create(
        bottle=bottle, user=user, tasted_on=date(2026, 1, 5), rating=88, nose="caramel"
    )
    Tasting.objects.create(bottle=bottle, tasted_on=date(2026, 6, 1), rating=91, palate="cherry")
    Tasting.objects.create(
        bottle=make_bottle("Other"), tasted_on=date(2026, 7, 1), notes="not this one"
    )
    page = html(c.get(url(bottle)))
    assert page.index("Jun 1, 2026") < page.index("Jan 5, 2026")
    assert "91" in page and "caramel" in page and "cherry" in page and "owner" in page
    assert "not this one" not in page


def test_no_tastings_state(c, bottle):
    assert "No tastings yet." in html(c.get(url(bottle)))


def test_review_note_shown(c, bottle):
    Bottle.objects.filter(pk=bottle.pk).update(needs_review=True, review_note='notes: "Identify"')
    page = html(c.get(url(bottle)))
    assert "Needs review" in page and "Identify" in page


def test_photo_shown_when_present(c, bottle):
    buf = io.BytesIO()
    Image.new("RGB", (4, 4), "brown").save(buf, "JPEG")
    bottle.photo = SimpleUploadedFile("bottle.jpg", buf.getvalue(), content_type="image/jpeg")
    bottle.save()
    page = html(c.get(url(bottle)))
    assert bottle.photo.url in page and 'alt="Photo of Lakeside Single Barrel"' in page


def test_links_to_edit(c, bottle):
    page = html(c.get(url(bottle)))
    assert reverse("bottle_edit", args=[bottle.pk]) in page


def test_edit_placeholder_scoped_and_links_admin_for_staff(c, bottle, make_bottle, other_household):
    page = html(c.get(reverse("bottle_edit", args=[bottle.pk])))
    assert "coming in #6" in page
    assert reverse("admin:inventory_bottle_change", args=[bottle.pk]) in page  # owner is staff
    theirs = make_bottle("Theirs", hh=other_household)
    assert c.get(reverse("bottle_edit", args=[theirs.pk])).status_code == 404


def test_other_households_bottle_404(c, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    assert c.get(url(theirs)).status_code == 404


def test_list_rows_link_here(c, bottle):
    assert url(bottle) in html(c.get(reverse("bottle_list")))


# --------------------------------------------------------------------- sipping-only toggle


def sipping_url(b):
    return reverse("bottle_set_sipping", args=[b.pk])


def test_toggle_on_and_off_with_htmx(c, bottle):
    resp = c.post(sipping_url(bottle), {"sipping_only": "on"}, **HTMX)
    bottle.refresh_from_db()
    assert bottle.sipping_only is True
    fragment = html(resp)
    assert "<html" not in fragment and 'aria-checked="true"' in fragment
    assert 'name="sipping_only"' not in fragment  # next press turns it off

    resp = c.post(sipping_url(bottle), {}, **HTMX)
    bottle.refresh_from_db()
    assert bottle.sipping_only is False
    assert 'aria-checked="false"' in html(resp) and 'value="on"' in html(resp)


def test_toggle_sets_rather_than_flips(c, bottle):
    """A double submit of 'turn on' leaves it on."""
    c.post(sipping_url(bottle), {"sipping_only": "on"}, **HTMX)
    c.post(sipping_url(bottle), {"sipping_only": "on"}, **HTMX)
    bottle.refresh_from_db()
    assert bottle.sipping_only is True


def test_toggle_without_js_redirects_back(c, bottle):
    resp = c.post(sipping_url(bottle), {"sipping_only": "on"})
    assert resp.status_code == 302 and resp.url == url(bottle)


def test_toggle_on_detail_page_reflects_state(c, bottle):
    page = html(c.get(url(bottle)))
    assert sipping_url(bottle) in page and 'hx-post="' + sipping_url(bottle) in page
    assert 'aria-checked="false"' in page


def test_toggle_requires_post(c, bottle):
    assert c.get(sipping_url(bottle)).status_code == 405


def test_toggle_requires_csrf(user, bottle):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(sipping_url(bottle), {"sipping_only": "on"}).status_code == 403
    bottle.refresh_from_db()
    assert bottle.sipping_only is False


def test_toggle_other_households_bottle_404(c, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    assert c.post(sipping_url(theirs), {"sipping_only": "on"}).status_code == 404
    theirs.refresh_from_db()
    assert theirs.sipping_only is False


def test_toggle_requires_login(client, bottle):
    resp = client.post(sipping_url(bottle), {"sipping_only": "on"})
    assert "/accounts/login/" in resp.url
    bottle.refresh_from_db()
    assert bottle.sipping_only is False


def test_toggle_can_turn_off_a_store_pick(c, bottle):
    PickDetails.objects.create(bottle=bottle)  # sets sipping_only on
    c.post(sipping_url(bottle), {}, **HTMX)
    bottle.refresh_from_db()
    assert bottle.sipping_only is False
