"""#10 locations: list with counts, add/rename/delete, and bulk-moving bottles."""

import pytest
from django.test import Client
from django.urls import reverse

from accounts.models import HouseholdMembership
from inventory.models import Bottle, Location, PantryItem

pytestmark = pytest.mark.django_db
LIST = reverse("location_list")
ADD = reverse("location_add")
MOVE = reverse("bottle_move")


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def bar(household, make_bottle):
    cart = Location.objects.create(household=household, name="Bar cart")
    shelf = Location.objects.create(household=household, name="Bourbon shelf")
    bottles = {
        "eagle": make_bottle("Eagle Ten", location=cart, status="open", remaining_ml=500),
        "cedar": make_bottle("Cedar Ridge", location=cart),
        "old": make_bottle("Old Finished", location=cart, status="finished", remaining_ml=0),
        "mill": make_bottle("Millpond", location=shelf),
        "loose": make_bottle("Loose Bottle"),
    }
    PantryItem.objects.create(household=household, name="Bitters", location=cart)
    return {"cart": cart, "shelf": shelf, **bottles}


@pytest.fixture
def two_households(user, other_household, make_bottle):
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    their_shelf = Location.objects.create(household=other_household, name="Cabin shelf")
    theirs = make_bottle("Cabin Rye", hh=other_household, location=their_shelf)
    return {"their_shelf": their_shelf, "theirs": theirs}


def edit_url(loc):
    return reverse("location_edit", args=[loc.pk])


def delete_url(loc):
    return reverse("location_delete", args=[loc.pk])


def html(resp):
    return resp.content.decode()


def locations_of(*bottles):
    out = []
    for b in bottles:
        b.refresh_from_db()
        out.append(b.location.name if b.location else None)
    return out


# --------------------------------------------------------------------- list


def test_nav_links_to_locations(c):
    assert f'href="{LIST}"' in html(c.get(reverse("bottle_list")))


def test_list_counts_on_shelf_bottles_and_pantry(c, bar):
    page = html(c.get(LIST))
    cart = page[page.index(">Bar cart<") : page.index(">Bourbon shelf<")]
    assert "2 bottles" in cart  # finished one not counted
    assert "1 pantry item" in cart
    assert f'href="{reverse("bottle_list")}?location={bar["cart"].pk}"' in page
    assert f'href="{MOVE}?to={bar["cart"].pk}"' in page


def test_list_shows_unplaced_bottles(c, bar):
    page = html(c.get(LIST))
    assert ">No location<" in page and f'href="{MOVE}?location=none"' in page
    unplaced = page[page.index(">No location<") :]
    assert "1 bottle<" in unplaced


def test_list_hides_other_households(c, bar, other_household):
    Location.objects.create(household=other_household, name="Their cellar")
    assert "Their cellar" not in html(c.get(LIST))


def test_list_groups_by_household_for_members_of_several(c, bar, two_households):
    page = html(c.get(LIST))
    assert '<li class="group-head">Test House</li>' in page
    assert '<li class="group-head">Other House</li>' in page and "Cabin shelf" in page


def test_empty_state(c):
    assert "No locations yet." in html(c.get(LIST))


# --------------------------------------------------------------------- add / rename


def test_add_location(c, household):
    resp = c.post(ADD, {"name": "  Top   shelf "})
    assert resp.url == LIST
    assert Location.objects.get(household=household).name == "Top shelf"


def test_add_duplicate_name_any_case(c, bar):
    resp = c.post(ADD, {"name": "BAR CART"})
    assert "There&#x27;s already a location called &quot;BAR CART&quot;." in html(resp)
    assert Location.objects.count() == 2


def test_same_name_allowed_in_other_household(c, bar, other_household):
    Location.objects.create(household=other_household, name="Kitchen")
    assert c.post(ADD, {"name": "Kitchen"}).status_code == 302


def test_add_requires_name(c):
    assert "This field is required." in html(c.post(ADD, {"name": ""}))


def test_rename(c, bar):
    c.post(edit_url(bar["cart"]), {"name": "Rolling cart"})
    bar["cart"].refresh_from_db()
    assert bar["cart"].name == "Rolling cart"
    assert locations_of(bar["eagle"]) == ["Rolling cart"]


def test_rename_keeps_own_name_with_new_case(c, bar):
    assert c.post(edit_url(bar["cart"]), {"name": "bar cart"}).status_code == 302


def test_rename_clash(c, bar):
    assert "already a location" in html(c.post(edit_url(bar["cart"]), {"name": "bourbon shelf"}))


def test_rename_other_households_location_404(c, other_household):
    theirs = Location.objects.create(household=other_household, name="Theirs")
    assert c.get(edit_url(theirs)).status_code == 404
    assert c.post(edit_url(theirs), {"name": "Mine"}).status_code == 404


def test_rename_unique_within_the_locations_own_household(c, bar, two_households):
    # "Bar cart" exists in Test House, not in Other House: renaming theirs to it is fine.
    their = two_households["their_shelf"]
    assert c.post(edit_url(their), {"name": "Bar cart"}).status_code == 302


# --------------------------------------------------------------------- delete


def test_delete_confirm_shows_what_moves(c, bar):
    page = html(c.get(delete_url(bar["cart"])))
    assert "Delete Bar cart?" in page
    assert "3 bottles and 1 pantry item" in page
    assert "including 1 finished or gifted bottle." in page
    assert "Bourbon shelf" in page and "Bar cart</option>" not in page


def test_delete_moves_everything_then_deletes(c, bar):
    resp = c.post(delete_url(bar["cart"]), {"move_to": bar["shelf"].pk}, follow=True)
    assert "Deleted Bar cart. Moved 3 bottles and 1 pantry item to Bourbon shelf." in html(resp)
    assert not Location.objects.filter(name="Bar cart").exists()
    assert locations_of(bar["eagle"], bar["cedar"], bar["old"]) == ["Bourbon shelf"] * 3
    assert PantryItem.objects.get(name="Bitters").location == bar["shelf"]
    assert Bottle.objects.count() == 5  # never deletes bottles


def test_delete_to_no_location(c, bar):
    c.post(delete_url(bar["cart"]), {"move_to": ""})
    assert locations_of(bar["eagle"], bar["old"]) == [None, None]
    assert Bottle.objects.count() == 5


def test_delete_cannot_move_into_another_household(c, bar, two_households):
    resp = c.post(delete_url(bar["cart"]), {"move_to": two_households["their_shelf"].pk})
    assert resp.status_code == 200 and "Select a valid choice" in html(resp)
    assert Location.objects.filter(pk=bar["cart"].pk).exists()
    assert locations_of(bar["eagle"]) == ["Bar cart"]


def test_delete_empty_location(c, household):
    empty = Location.objects.create(household=household, name="Empty")
    assert "Nothing is stored here." in html(c.get(delete_url(empty)))
    resp = c.post(delete_url(empty), {}, follow=True)
    assert "Deleted Empty." in html(resp)


def test_delete_other_households_location_404(c, other_household):
    theirs = Location.objects.create(household=other_household, name="Theirs")
    assert c.post(delete_url(theirs), {}).status_code == 404
    assert Location.objects.filter(pk=theirs.pk).exists()


def test_delete_requires_csrf(user, bar):
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(delete_url(bar["cart"]), {}).status_code == 403


# --------------------------------------------------------------------- bulk move


def test_move_page_lists_on_shelf_bottles(c, bar):
    page = html(c.get(MOVE))
    for name in ("Eagle Ten", "Cedar Ridge", "Millpond", "Loose Bottle"):
        assert name in page
    assert "Old Finished" not in page  # same default as the bottle list


def test_move_page_takes_list_filters(c, bar):
    page = html(c.get(MOVE, {"location": bar["cart"].pk}))
    assert "Eagle Ten" in page and "Millpond" not in page
    page = html(c.get(MOVE, {"location": "none"}))
    assert "Loose Bottle" in page and "Eagle Ten" not in page
    page = html(c.get(MOVE, {"status": "all", "q": "old"}))
    assert "Old Finished" in page


def test_move_page_preselects_destination(c, bar):
    page = html(c.get(MOVE, {"to": bar["shelf"].pk}))
    assert f'<option value="{bar["shelf"].pk}" selected>Bourbon shelf</option>' in page


def test_move_selected_bottles(c, bar):
    url = f"{MOVE}?location={bar['cart'].pk}"
    resp = c.post(
        url, {"bottles": [bar["eagle"].pk, bar["cedar"].pk], "to_location": bar["shelf"].pk}
    )
    assert resp.status_code == 302
    assert resp.url == f"{reverse('bottle_list')}?location={bar['cart'].pk}"
    assert locations_of(bar["eagle"], bar["cedar"], bar["mill"]) == ["Bourbon shelf"] * 3
    assert locations_of(bar["loose"]) == [None]


def test_move_message_and_to_no_location(c, bar):
    resp = c.post(MOVE, {"bottles": [bar["mill"].pk], "to_location": ""}, follow=True)
    assert "Moved 1 bottle to no location." in html(resp)
    assert locations_of(bar["mill"]) == [None]


def test_move_drops_the_to_param_from_the_way_back(c, bar):
    resp = c.post(
        f"{MOVE}?to={bar['shelf'].pk}",
        {"bottles": [bar["loose"].pk], "to_location": bar["shelf"].pk},
    )
    assert resp.url == reverse("bottle_list")


def test_move_requires_a_bottle(c, bar):
    resp = c.post(MOVE, {"to_location": bar["shelf"].pk})
    assert "Tick at least one bottle to move." in html(resp)


def test_move_error_keeps_ticks(c, bar):
    resp = c.post(MOVE, {"bottles": [bar["eagle"].pk], "to_location": "999999"})
    page = html(resp)
    assert "Select a valid choice" in page
    assert f'value="{bar["eagle"].pk}" checked' in page
    assert locations_of(bar["eagle"]) == ["Bar cart"]


def test_cannot_move_into_another_households_location(c, bar, two_households):
    resp = c.post(
        MOVE, {"bottles": [bar["eagle"].pk], "to_location": two_households["their_shelf"].pk}
    )
    assert "a bottle can only move to a location in its own household" in html(resp)
    assert locations_of(bar["eagle"]) == ["Bar cart"]


def test_member_of_two_moves_within_each(c, bar, two_households):
    resp = c.post(MOVE, {"bottles": [two_households["theirs"].pk], "to_location": ""})
    assert resp.status_code == 302
    assert locations_of(two_households["theirs"]) == [None]


def test_cannot_move_non_members_bottle(c, bar, make_bottle, other_household):
    theirs = make_bottle("Stranger", hh=other_household)
    resp = c.post(MOVE, {"bottles": [theirs.pk, bar["eagle"].pk], "to_location": bar["shelf"].pk})
    assert "Select a valid choice" in html(resp)
    assert locations_of(theirs, bar["eagle"]) == [None, "Bar cart"]


def test_cannot_use_non_members_location(c, bar, other_household):
    stranger = Location.objects.create(household=other_household, name="Stranger shelf")
    resp = c.post(MOVE, {"bottles": [bar["eagle"].pk], "to_location": stranger.pk})
    assert "Select a valid choice" in html(resp)


def test_move_unsafe_next_ignored(c, bar):
    resp = c.post(
        MOVE, {"bottles": [bar["eagle"].pk], "to_location": "", "next": "https://evil.example/"}
    )
    assert resp.url == reverse("bottle_list")


def test_move_requires_login_and_csrf(client, user, bar):
    assert "/accounts/login/" in client.post(MOVE, {"bottles": [bar["eagle"].pk]}).url
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(MOVE, {"bottles": [bar["eagle"].pk], "to_location": ""}).status_code == 403
    assert locations_of(bar["eagle"]) == ["Bar cart"]


# --------------------------------------------------------------------- bottle list hooks


def test_bottle_list_move_link_keeps_filters(c, bar):
    page = html(c.get(reverse("bottle_list"), {"location": bar["cart"].pk}, HTTP_HX_REQUEST="true"))
    assert f'href="{MOVE}?location={bar["cart"].pk}">Move these</a>' in page


def test_bottle_list_no_location_filter(c, bar):
    page = html(c.get(reverse("bottle_list"), {"location": "none"}))
    assert "Loose Bottle" in page and "Eagle Ten" not in page
    assert '<option value="none" selected>No location</option>' in page


def test_delete_confirm_omits_retired_note_when_none(c, bar):
    page = html(c.get(delete_url(bar["shelf"])))
    assert "1 bottle. They're kept and moved." in page and "finished or gifted" not in page
