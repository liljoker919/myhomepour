"""#8 tasting notes: add from the bottle page, edit/delete your own, average rating."""

from datetime import date, timedelta

import pytest
from django.urls import reverse
from django.utils import timezone

from accounts.models import HouseholdMembership, User
from inventory.models import Bottle, Tasting

pytestmark = pytest.mark.django_db


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def bottle(make_bottle):
    return make_bottle("Lakeside", status="open", remaining_ml=500, opened_on=date(2026, 11, 1))


@pytest.fixture
def housemate(household):
    u = User.objects.create_user("housemate", password="pw")
    HouseholdMembership.objects.create(user=u, household=household, role="member")
    return u


def add_url(b):
    return reverse("tasting_add", args=[b.pk])


def edit_url(t):
    return reverse("tasting_edit", args=[t.pk])


def delete_url(t):
    return reverse("tasting_delete", args=[t.pk])


def detail_url(b):
    return reverse("bottle_detail", args=[b.pk])


def html(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- add


def test_detail_links_to_add_tasting(c, bottle):
    assert f'href="{add_url(bottle)}"' in html(c.get(detail_url(bottle)))


def test_add_form_defaults_to_today(c, bottle):
    page = html(c.get(add_url(bottle)))
    assert "Add tasting" in page and "Lakeside" in page
    assert f'value="{timezone.localdate().isoformat()}"' in page


def test_add_tasting_stamps_bottle_and_user(c, bottle, user):
    resp = c.post(
        add_url(bottle),
        {"tasted_on": "2026-12-01", "rating": "88", "nose": "caramel", "palate": "", "finish": ""},
    )
    assert resp.status_code == 302 and resp.url == detail_url(bottle) + "#tastings"
    t = Tasting.objects.get()
    assert (t.bottle, t.user, t.rating, t.nose, t.tasted_on) == (
        bottle,
        user,
        88,
        "caramel",
        date(2026, 12, 1),
    )


def test_several_tastings_per_bottle_newest_first(c, bottle):
    for day, rating in (("2026-11-02", 80), ("2026-12-01", 90), ("2026-11-15", 85)):
        c.post(add_url(bottle), {"tasted_on": day, "rating": rating})
    page = html(c.get(detail_url(bottle)))
    assert page.index("Dec 1, 2026") < page.index("Nov 15, 2026") < page.index("Nov 2, 2026")


@pytest.mark.parametrize("rating", ["101", "-1", "8.5", "abc"])
def test_rating_out_of_range_rejected(c, bottle, rating):
    resp = c.post(add_url(bottle), {"tasted_on": "2026-12-01", "rating": rating, "nose": "x"})
    assert "Rating must be a whole number from 0 to 100." in html(resp)
    assert not Tasting.objects.exists()


@pytest.mark.parametrize("rating", ["0", "100"])
def test_rating_bounds_accepted(c, bottle, rating):
    assert c.post(add_url(bottle), {"tasted_on": "2026-12-01", "rating": rating}).status_code == 302


def test_future_date_rejected(c, bottle):
    tomorrow = (timezone.localdate() + timedelta(days=1)).isoformat()
    resp = c.post(add_url(bottle), {"tasted_on": tomorrow, "rating": "80"})
    assert "That date is in the future." in html(resp)


def test_empty_tasting_rejected(c, bottle):
    resp = c.post(add_url(bottle), {"tasted_on": "2026-12-01", "nose": "  ", "rating": ""})
    assert "Add a rating or at least one note." in html(resp)
    assert not Tasting.objects.exists()


def test_notes_only_tasting_allowed(c, bottle):
    assert c.post(add_url(bottle), {"tasted_on": "2026-12-01", "finish": "long"}).status_code == 302


def test_can_add_to_finished_bottle(c, make_bottle):
    b = make_bottle("Done", status="finished", remaining_ml=0)
    assert c.post(add_url(b), {"tasted_on": "2026-12-01", "rating": "70"}).status_code == 302


def test_cannot_add_to_other_households_bottle(c, make_bottle, other_household):
    theirs = make_bottle("Theirs", hh=other_household)
    assert c.get(add_url(theirs)).status_code == 404
    assert c.post(add_url(theirs), {"tasted_on": "2026-12-01", "rating": "80"}).status_code == 404
    assert not Tasting.objects.exists()


def test_add_requires_login(client, bottle):
    resp = client.post(add_url(bottle), {"tasted_on": "2026-12-01", "rating": "80"})
    assert "/accounts/login/" in resp.url
    assert not Tasting.objects.exists()


# --------------------------------------------------------------------- edit / delete own


@pytest.fixture
def mine(bottle, user):
    return Tasting.objects.create(bottle=bottle, user=user, tasted_on=date(2026, 12, 1), rating=80)


@pytest.fixture
def theirs(bottle, housemate):
    return Tasting.objects.create(
        bottle=bottle, user=housemate, tasted_on=date(2026, 12, 2), rating=60, nose="smoke"
    )


def test_edit_own_tasting(c, mine, bottle):
    resp = c.post(edit_url(mine), {"tasted_on": "2026-12-01", "rating": "84", "palate": "rye"})
    assert resp.url == detail_url(bottle) + "#tastings"
    mine.refresh_from_db()
    assert (mine.rating, mine.palate) == (84, "rye")


def test_edit_page_prefilled_with_delete_link(c, mine):
    page = html(c.get(edit_url(mine)))
    assert "Edit tasting" in page and 'value="80"' in page and delete_url(mine) in page


def test_only_own_tastings_show_edit_links(c, bottle, mine, theirs):
    page = html(c.get(detail_url(bottle)))
    assert edit_url(mine) in page and delete_url(mine) in page
    assert edit_url(theirs) not in page and delete_url(theirs) not in page
    assert "smoke" in page  # still visible, just not editable


def test_cannot_edit_or_delete_housemates_tasting(c, theirs):
    assert c.get(edit_url(theirs)).status_code == 404
    assert c.post(edit_url(theirs), {"tasted_on": "2026-12-02", "rating": "1"}).status_code == 404
    assert c.get(delete_url(theirs)).status_code == 404
    assert c.post(delete_url(theirs)).status_code == 404
    theirs.refresh_from_db()
    assert theirs.rating == 60


def test_cannot_edit_tasting_without_author(c, bottle):
    orphan = Tasting.objects.create(bottle=bottle, user=None, rating=50)
    assert c.get(edit_url(orphan)).status_code == 404


def test_cannot_touch_other_households_tasting(c, make_bottle, other_household, user):
    # Even one the user wrote, if they've since left that household.
    b = make_bottle("Theirs", hh=other_household)
    t = Tasting.objects.create(bottle=b, user=user, rating=50)
    assert c.post(delete_url(t)).status_code == 404
    assert Tasting.objects.filter(pk=t.pk).exists()


def test_delete_confirm_then_delete_keeps_bottle(c, mine, bottle):
    page = html(c.get(delete_url(mine)))
    assert "Delete this tasting?" in page and "The bottle stays" in page
    resp = c.post(delete_url(mine))
    assert resp.url == detail_url(bottle) + "#tastings"
    assert not Tasting.objects.exists()
    assert Bottle.objects.filter(pk=bottle.pk).exists()


def test_delete_requires_post_csrf(user, mine):
    from django.test import Client

    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(delete_url(mine)).status_code == 403
    assert Tasting.objects.filter(pk=mine.pk).exists()


# --------------------------------------------------------------------- average rating


def test_average_rating_ignores_unrated(c, bottle, user):
    for rating in (80, 91, None):
        Tasting.objects.create(bottle=bottle, user=user, rating=rating, nose="x")
    page = html(c.get(detail_url(bottle)))
    assert "Average rating <strong>86</strong>" in page  # (80 + 91) / 2 = 85.5, rounds to 86
    assert "from 2 ratings" in page


@pytest.mark.parametrize(
    ("ratings", "shown"), [((84, 89), 87), ((84, 88), 86), ((90, 90, 91), 90), ((0, 1), 1)]
)
def test_average_rounds_half_up(c, bottle, user, ratings, shown):
    for r in ratings:
        Tasting.objects.create(bottle=bottle, user=user, rating=r)
    assert f"Average rating <strong>{shown}</strong>" in html(c.get(detail_url(bottle)))


def test_average_single_rating(c, bottle, user):
    Tasting.objects.create(bottle=bottle, user=user, rating=73)
    page = html(c.get(detail_url(bottle)))
    assert "Average rating <strong>73</strong>" in page and "from 1 rating<" in page


def test_no_average_without_ratings(c, bottle, user):
    Tasting.objects.create(bottle=bottle, user=user, nose="only notes")
    assert "Average rating" not in html(c.get(detail_url(bottle)))


def test_average_counts_all_household_members(c, bottle, mine, theirs):
    assert "Average rating <strong>70</strong>" in html(c.get(detail_url(bottle)))
