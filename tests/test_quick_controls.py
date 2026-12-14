"""#7 quick fill-level and status controls on the detail page and list rows."""

from datetime import date

import pytest
from django.test import Client
from django.urls import reverse
from django.utils import timezone

from inventory import rules
from inventory.models import Bottle

pytestmark = pytest.mark.django_db
HTMX = {"HTTP_HX_REQUEST": "true"}
LIST = reverse("bottle_list")


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def open_bottle(make_bottle):
    return make_bottle(
        "Lakeside", status="open", size_ml=750, remaining_ml=600, opened_on=date(2026, 11, 1)
    )


def fill_url(b):
    return reverse("bottle_set_fill", args=[b.pk])


def status_url(b):
    return reverse("bottle_set_status", args=[b.pk])


def detail_url(b):
    return reverse("bottle_detail", args=[b.pk])


def html(resp):
    return resp.content.decode()


# --------------------------------------------------------------------- fill


@pytest.mark.parametrize("size", [50, 200, 375, 700, 750, 1000, 1750, 4500])
@pytest.mark.parametrize("level", list(rules.FILL_LEVELS))
def test_each_fill_button_lands_on_its_own_label(make_bottle, size, level):
    b = make_bottle(status="open", size_ml=size, remaining_ml=size, opened_on=date(2026, 1, 1))
    assert rules.set_fill(b, level) is None
    quarters, label = rules.FILL_LEVELS[level]
    assert b.remaining_ml == size * quarters // 4
    assert b.fill_label == label


def test_htmx_fill_sets_fraction_and_returns_the_card(c, open_bottle):
    resp = c.post(fill_url(open_bottle), {"level": "half", "view": "shelf"}, **HTMX)
    open_bottle.refresh_from_db()
    assert open_bottle.remaining_ml == 375 and open_bottle.status == "open"
    page = html(resp)
    assert "<html" not in page and 'id="shelf"' in page
    assert 'value="half" aria-pressed="true"' in page
    assert "375 / 750 ml" in page
    assert 'id="status-badge" hx-swap-oob="true"' in page


def test_fill_empty_keeps_bottle_open(c, open_bottle):
    c.post(fill_url(open_bottle), {"level": "empty"}, **HTMX)
    open_bottle.refresh_from_db()
    assert open_bottle.remaining_ml == 0 and open_bottle.status == "open"  # status is separate


@pytest.mark.parametrize("status", ["sealed", "finished", "gifted"])
def test_fill_refused_unless_open(c, make_bottle, status):
    b = make_bottle(status=status, size_ml=750, remaining_ml=750 if status == "sealed" else 0)
    resp = c.post(fill_url(b), {"level": "half"}, **HTMX)
    assert rules.FILL_NOT_OPEN_ERROR in html(resp)
    b.refresh_from_db()
    assert b.status == status and b.remaining_ml in (750, 0) and b.opened_on is None


def test_sealed_bottle_page_disables_fill_buttons(c, make_bottle):
    b = make_bottle(status="sealed", remaining_ml=750)
    page = html(c.get(detail_url(b)))
    assert '<fieldset class="segmented" disabled>' in page
    assert "open the bottle first" in page


def test_unknown_level_is_400(c, open_bottle):
    assert c.post(fill_url(open_bottle), {"level": "two_thirds"}).status_code == 400


# --------------------------------------------------------------------- status


def test_opening_sealed_sets_opened_on_and_stays_full(c, make_bottle):
    b = make_bottle(status="sealed", size_ml=750, remaining_ml=750)
    c.post(status_url(b), {"status": "open"}, **HTMX)
    b.refresh_from_db()
    assert b.status == "open" and b.opened_on == timezone.localdate()
    assert b.remaining_ml == 750 and b.fill_label == "full"


def test_open_cannot_be_resealed(c, open_bottle):
    resp = c.post(status_url(open_bottle), {"status": "sealed"}, **HTMX)
    assert "An opened bottle can&#x27;t be resealed." in html(resp)
    open_bottle.refresh_from_db()
    assert open_bottle.status == "open" and open_bottle.remaining_ml == 600


def test_sealed_button_disabled_once_opened(c, open_bottle):
    page = html(c.get(detail_url(open_bottle)))
    assert 'value="sealed" aria-pressed="false"\n                disabled' in page


def test_finish_then_reopen_restores_fill(c, open_bottle):
    c.post(status_url(open_bottle), {"status": "finished"}, **HTMX)
    open_bottle.refresh_from_db()
    assert open_bottle.remaining_ml == 0 and open_bottle.remaining_before_finish == 600
    resp = c.post(status_url(open_bottle), {"status": "open"}, **HTMX)
    open_bottle.refresh_from_db()
    assert open_bottle.status == "open" and open_bottle.remaining_ml == 600
    assert rules.REOPENED_EMPTY_NOTE not in html(resp)


def test_reopen_without_memory_shows_note_inline(c, make_bottle):
    b = make_bottle(status="finished", remaining_ml=0, opened_on=date(2026, 1, 1))
    resp = c.post(status_url(b), {"status": "open"}, **HTMX)
    assert "Reopened with no fill level on record" in html(resp)
    b.refresh_from_db()
    assert b.status == "open" and b.remaining_ml == 0


def test_gift_hides_from_default_list_but_keeps_bottle(c, open_bottle):
    c.post(status_url(open_bottle), {"status": "gifted"}, **HTMX)
    assert "Lakeside" not in html(c.get(LIST))
    assert "Lakeside" in html(c.get(LIST, {"status": "gifted"}))
    assert Bottle.objects.filter(pk=open_bottle.pk, status="gifted").exists()


def test_unknown_status_is_400(c, open_bottle):
    assert c.post(status_url(open_bottle), {"status": "drunk"}).status_code == 400


# ------------------------------------------------- form and quick controls agree


START_STATES = {
    "sealed": {"status": "sealed", "remaining_ml": 750},
    "open": {"status": "open", "remaining_ml": 300, "opened_on": date(2026, 1, 1)},
    "finished_known": {
        "status": "finished",
        "remaining_ml": 0,
        "remaining_before_finish": 300,
        "opened_on": date(2026, 1, 1),
    },
    "finished_unknown": {"status": "finished", "remaining_ml": 0, "opened_on": date(2026, 1, 1)},
    "gifted_unopened": {"status": "gifted", "remaining_ml": 750},
    "gifted_opened": {"status": "gifted", "remaining_ml": 200, "opened_on": date(2026, 1, 1)},
}


@pytest.mark.parametrize("target", Bottle.Status.values)
@pytest.mark.parametrize("start", list(START_STATES))
def test_form_and_quick_controls_agree(c, make_bottle, start, target):
    via_form = make_bottle("Via form", size_ml=750, **START_STATES[start])
    via_quick = make_bottle("Via quick", size_ml=750, **START_STATES[start])
    opened = via_form.opened_on.isoformat() if via_form.opened_on else ""
    form_resp = c.post(
        reverse("bottle_edit", args=[via_form.pk]),
        {
            "product_mode": "existing",
            "product": via_form.product_id,
            "size_ml": "750",
            "status": target,
            "opened_on": opened,
            "pick-is_pick": "",
        },
    )
    c.post(status_url(via_quick), {"status": target}, **HTMX)
    via_form.refresh_from_db()
    via_quick.refresh_from_db()

    def state(b):
        return (b.status, b.remaining_ml, b.remaining_before_finish, b.opened_on)

    assert state(via_form) == state(via_quick)
    assert (form_resp.status_code == 302) == (via_quick.status == target)


# --------------------------------------------------------------------- list rows


def test_list_rows_have_controls_with_next_kept(c, open_bottle):
    page = html(c.get(LIST, {"q": "lake"}))
    assert f'id="bottle-{open_bottle.pk}"' in page and "Update fill or status" in page
    assert 'name="next" value="/bottles/?q=lake"' in page
    assert f'hx-target="#bottle-{open_bottle.pk}"' in page


def test_row_view_returns_the_updated_row_expanded(c, open_bottle):
    resp = c.post(
        fill_url(open_bottle), {"level": "quarter", "view": "row", "next": "/bottles/"}, **HTMX
    )
    page = html(resp)
    assert page.lstrip().startswith(f'<li id="bottle-{open_bottle.pk}">')
    assert 'class="fill fill-' in page and "¼</span>" in page
    assert '<details class="quick" open>' in page
    assert 'name="next" value="/bottles/"' in page  # not the POST URL
    assert "hx-swap-oob" not in page


# --------------------------------------------------------------------- no-JS


def test_plain_post_redirects_to_next(c, open_bottle):
    resp = c.post(fill_url(open_bottle), {"level": "half", "next": "/bottles/?q=lake"})
    assert resp.status_code == 302 and resp.url == "/bottles/?q=lake"
    open_bottle.refresh_from_db()
    assert open_bottle.remaining_ml == 375


def test_plain_post_error_becomes_a_message(c, open_bottle):
    resp = c.post(status_url(open_bottle), {"status": "sealed"}, follow=True)
    assert "An opened bottle can&#x27;t be resealed." in html(resp)


@pytest.mark.parametrize("nxt", ["https://evil.example/", "//evil.example/", ""])
def test_unsafe_next_falls_back_to_detail(c, open_bottle, nxt):
    resp = c.post(fill_url(open_bottle), {"level": "half", "next": nxt})
    assert resp.url == detail_url(open_bottle)


# --------------------------------------------------------------------- access


@pytest.mark.parametrize("url_for", [fill_url, status_url])
def test_other_households_bottle_404(c, make_bottle, other_household, url_for):
    theirs = make_bottle("Theirs", hh=other_household, status="open", remaining_ml=700)
    resp = c.post(url_for(theirs), {"level": "empty", "status": "finished"})
    assert resp.status_code == 404
    theirs.refresh_from_db()
    assert theirs.status == "open" and theirs.remaining_ml == 700


@pytest.mark.parametrize("url_for", [fill_url, status_url])
def test_get_not_allowed(c, open_bottle, url_for):
    assert c.get(url_for(open_bottle)).status_code == 405


def test_requires_login(client, open_bottle):
    resp = client.post(fill_url(open_bottle), {"level": "empty"})
    assert "/accounts/login/" in resp.url
    open_bottle.refresh_from_db()
    assert open_bottle.remaining_ml == 600


def test_requires_csrf(user, open_bottle):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(status_url(open_bottle), {"status": "finished"}).status_code == 403


def test_list_title_has_no_script(c, open_bottle):
    page = html(c.get(LIST))
    title = page[page.index("<title>") : page.index("</title>")]
    assert title == "<title>Bottles · myhomepour"


def test_no_template_comment_leaks(c, open_bottle):
    # Django's {# #} is single-line only; a multi-line one renders as text.
    for resp in (
        c.get(LIST),
        c.get(detail_url(open_bottle)),
        c.post(fill_url(open_bottle), {"level": "half", "view": "row"}, **HTMX),
        c.post(fill_url(open_bottle), {"level": "half", "view": "shelf"}, **HTMX),
    ):
        page = html(resp)
        assert "{#" not in page and "#}" not in page and "{% comment" not in page
