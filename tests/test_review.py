"""#12 review queue: flagged bottles and pantry items, mark reviewed, nav count badge."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import HouseholdMembership
from inventory.models import PantryItem

pytestmark = pytest.mark.django_db
QUEUE = reverse("review_queue")
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def flagged(make_bottle, household):
    return {
        "mystery": make_bottle(
            "Mystery decanter", needs_review=True, review_note="No proof in the sheet"
        ),
        "gifted": make_bottle("Gave Away", status="gifted", needs_review=True),
        "fine": make_bottle("All Good"),
        "hibiscus": PantryItem.objects.create(
            household=household, name="Dried hibiscus", needs_review=True, review_note="Qty unclear"
        ),
        "tonic": PantryItem.objects.create(household=household, name="Tonic"),
    }


def bottle_done(b):
    return reverse("review_bottle_done", args=[b.pk])


def pantry_done(i):
    return reverse("review_pantry_done", args=[i.pk])


def html(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- queue


def test_queue_lists_flagged_bottles_and_pantry_items(c, flagged):
    page = html(c.get(QUEUE))
    assert "Mystery decanter" in page and "No proof in the sheet" in page
    assert "Gave Away" in page and "Flagged for review (no note)." in page  # any status
    assert "Dried hibiscus" in page and "Qty unclear" in page
    assert "All Good" not in page and ">Tonic<" not in page
    assert "3 to review." in page
    assert reverse("bottle_edit", args=[flagged["mystery"].pk]) in page
    assert reverse("pantry_edit", args=[flagged["hibiscus"].pk]) in page


def test_queue_hides_other_households(c, flagged, make_bottle, other_household):
    make_bottle("Their Flagged", hh=other_household, needs_review=True)
    PantryItem.objects.create(household=other_household, name="Their Item", needs_review=True)
    page = html(c.get(QUEUE))
    assert "Their Flagged" not in page and "Their Item" not in page and "3 to review." in page


def test_queue_includes_second_household_for_members(
    c, user, flagged, make_bottle, other_household
):
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    make_bottle("Cabin Flagged", hh=other_household, needs_review=True)
    page = html(c.get(QUEUE))
    assert "Cabin Flagged" in page and "Other House" in page and "4 to review." in page


def test_empty_queue(c):
    assert "All caught up: nothing is flagged for review." in html(c.get(QUEUE))


# --------------------------------------------------------------------- nav badge


def test_nav_badge_counts_flagged(c, flagged):
    page = html(c.get(reverse("bottle_list")))
    assert (
        f'href="{QUEUE}">Review <span class="count-badge" aria-label="3 to review">3</span>' in page
    )


def test_nav_badge_hidden_when_nothing_flagged(c, make_bottle):
    make_bottle("All Good")
    page = html(c.get(reverse("bottle_list")))
    assert '<span id="nav-review"></span>' in page and "count-badge" not in page


def test_nav_badge_not_computed_for_htmx_partials(c, flagged, monkeypatch):
    # The partial has no nav, so the COUNT queries must not run at all.
    def boom(user):
        raise AssertionError("review_count computed for a partial")

    monkeypatch.setattr("inventory.context_processors.review_count", boom)
    resp = c.get(reverse("bottle_list"), **HTMX)
    assert resp.status_code == 200 and "count-badge" not in html(resp)


# --------------------------------------------------------------------- mark reviewed


def test_mark_bottle_reviewed_htmx(c, flagged):
    b = flagged["mystery"]
    resp = c.post(bottle_done(b), **HTMX)
    b.refresh_from_db()
    assert (b.needs_review, b.review_note) == (False, "")
    page = html(resp)
    assert "<li" not in page  # the row is replaced by nothing
    assert '<span id="nav-review" hx-swap-oob="true">' in page and ">2<" in page
    assert '<p id="review-summary" class="muted" hx-swap-oob="true">2 to review.' in page


def test_mark_last_item_reviewed_clears_badge(c, flagged):
    for key in ("mystery", "gifted"):
        c.post(bottle_done(flagged[key]), **HTMX)
    page = html(c.post(pantry_done(flagged["hibiscus"]), **HTMX))
    assert "count-badge" not in page and "All caught up" in page
    flagged["hibiscus"].refresh_from_db()
    assert not flagged["hibiscus"].needs_review and flagged["hibiscus"].review_note == ""


def test_mark_reviewed_without_js(c, flagged):
    resp = c.post(bottle_done(flagged["mystery"]), follow=True)
    assert resp.redirect_chain[-1][0] == QUEUE
    page = html(resp)
    assert "Marked Mystery decanter reviewed." in page and "2 to review." in page


def test_mark_reviewed_is_idempotent(c, flagged):
    c.post(bottle_done(flagged["mystery"]))
    assert c.post(bottle_done(flagged["mystery"])).status_code == 302


def test_cannot_mark_other_households(c, make_bottle, other_household):
    theirs = make_bottle("Their Flagged", hh=other_household, needs_review=True)
    item = PantryItem.objects.create(household=other_household, name="X", needs_review=True)
    assert c.post(bottle_done(theirs)).status_code == 404
    assert c.post(pantry_done(item)).status_code == 404
    theirs.refresh_from_db()
    item.refresh_from_db()
    assert theirs.needs_review and item.needs_review


def test_mark_reviewed_post_only_csrf_login(client, user, flagged):
    assert "/accounts/login/" in client.post(bottle_done(flagged["mystery"])).url
    client.force_login(user)
    assert client.get(bottle_done(flagged["mystery"])).status_code == 405
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(bottle_done(flagged["mystery"])).status_code == 403
    flagged["mystery"].refresh_from_db()
    assert flagged["mystery"].needs_review


def test_unticking_needs_review_in_bottle_form_also_clears_queue(c, flagged):
    b = flagged["mystery"]
    c.post(
        reverse("bottle_edit", args=[b.pk]),
        {
            "product_mode": "existing",
            "product": b.product_id,
            "size_ml": "750",
            "status": "sealed",
            "pick-is_pick": "",
            "review_note": "",
        },
    )
    page = html(c.get(QUEUE))
    assert f'id="review-bottle-{b.pk}"' not in page and "2 to review." in page
