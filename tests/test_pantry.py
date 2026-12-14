"""#9 pantry items: in_stock, editable aliases, list/add/edit, and seed/import matching."""

import importlib

import pytest
from django.apps import apps as global_apps
from django.core.management import call_command
from django.test import Client
from django.urls import reverse

from accounts.models import HouseholdMembership, User
from inventory.importers.csv_inventory import InventoryImporter
from inventory.models import Location, PantryItem, clean_aliases
from recipes.models import RecipeIngredient
from recipes.seed import seed_recipes

pytestmark = pytest.mark.django_db
HTMX = {"HTTP_HX_REQUEST": "true"}
LIST = reverse("pantry_list")
ADD = reverse("pantry_add")


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


@pytest.fixture
def pantry(household):
    kitchen = Location.objects.create(household=household, name="Kitchen")
    return {
        "tonic": PantryItem.objects.create(
            household=household,
            name="Sparkle Light Tonic Water",
            kind="mixer",
            aliases=["tonic water"],
            location=kitchen,
        ),
        "lime": PantryItem.objects.create(
            household=household, name="Lime", kind="citrus", in_stock=False
        ),
        "bitters": PantryItem.objects.create(
            household=household, name="Orchard Aromatic Bitters", kind="bitters", quantity="1"
        ),
        "kitchen": kitchen,
    }


def edit_url(item):
    return reverse("pantry_edit", args=[item.pk])


def stock_url(item):
    return reverse("pantry_set_stock", args=[item.pk])


def html(resp):
    return resp.content.decode()


def item_data(**overrides):
    data = {"name": "Demerara syrup", "kind": "syrup", "in_stock": "on", "aliases": ""}
    data.update(overrides)
    return {k: v for k, v in data.items() if v is not None}


# --------------------------------------------------------------------- model


def test_clean_aliases_trims_dedupes_and_drops_own_name():
    aliases, norm = clean_aliases(
        ["  Club  Soda ", "club soda", "", "Soda Water", "Seltzer"], "soda water"
    )
    assert aliases == ["Club Soda", "Seltzer"] and norm == ["club soda", "seltzer"]


def test_save_normalizes_aliases(household):
    item = PantryItem.objects.create(household=household, name="Soda water", aliases=["Club-Soda"])
    assert item.normalized_aliases == ["club soda"]
    item.aliases = ["Seltzer"]
    item.save(update_fields=["aliases"])
    item.refresh_from_db()
    assert item.normalized_aliases == ["seltzer"]


def test_named_matches_name_or_alias(pantry):
    qs = PantryItem.objects.all()
    assert set(qs.named(["tonic water"])) == {pantry["tonic"]}
    assert set(qs.named(["lime", "tonic water"])) == {pantry["tonic"], pantry["lime"]}
    assert not qs.named(["tonic"]).exists()


def test_in_stock_defaults_true(household):
    assert PantryItem.objects.create(household=household, name="Salt").in_stock is True


# --------------------------------------------------------------------- seed + import


def test_seeded_staples_start_out_of_stock_except_water_and_sugar(household):
    report = seed_recipes(household)
    stock = dict(PantryItem.objects.values_list("name", "in_stock"))
    assert stock["Water"] is True and stock["Sugar"] is True
    assert stock["Lime"] is False and stock["Lemon"] is False and stock["Egg white"] is False
    assert "Lime" in report.staples_out_of_stock and "Water" not in report.staples_out_of_stock


def test_seeded_staple_spellings_become_editable_aliases(household):
    seed_recipes(household)
    lime = PantryItem.objects.get(name="Lime")
    assert lime.aliases == ["limes", "lime juice"]


def test_seed_reuses_item_by_alias(household, pantry):
    pantry["tonic"].aliases = ["light tonic water"]
    pantry["tonic"].save()
    report = seed_recipes(household)
    assert not PantryItem.objects.filter(normalized_name="light tonic water").exists()
    assert "Sparkle Light Tonic Water" in report.staples_matched
    assert RecipeIngredient.objects.filter(pantry_item=pantry["tonic"]).exists()


def test_seed_reuses_item_by_name_and_keeps_its_stock(household, pantry):
    seed_recipes(household)
    assert PantryItem.objects.filter(normalized_name="lime").count() == 1
    pantry["lime"].refresh_from_db()
    assert pantry["lime"].in_stock is False  # matched, not changed


def test_seed_prefers_name_match_over_alias_match(household):
    PantryItem.objects.create(household=household, name="Soda water")
    PantryItem.objects.create(household=household, name="Fizz", aliases=["club soda"])
    seed_recipes(household)
    assert RecipeIngredient.objects.filter(pantry_item__name="Soda water").exists()
    assert not RecipeIngredient.objects.filter(pantry_item__name="Fizz").exists()


def test_seed_command_lists_out_of_stock(household, capsys):
    call_command("seed_recipes")
    assert "Created out of stock (mark what you have on the Pantry page)" in capsys.readouterr().out


def test_import_matches_seeded_staple_by_alias_and_marks_in_stock(household, tmp_path):
    seed_recipes(household)
    csv = tmp_path / "inv.csv"
    csv.write_text(
        "Bottle,Category,Style,Proof,Qty,Location,Notes\nLimes,Pantry,Citrus,,1,Kitchen,\n"
    )
    InventoryImporter(household_name=household.name).run(str(csv))
    assert PantryItem.objects.filter(normalized_name__in=["lime", "limes"]).count() == 1
    lime = PantryItem.objects.get(name="Lime")
    assert lime.in_stock is True and lime.location.name == "Kitchen"


def test_seed_still_reuses_imported_items(household, sample_csv):
    InventoryImporter(household_name=household.name).run(sample_csv)
    report = seed_recipes(household)
    assert "Dried hibiscus" in report.staples_matched
    assert PantryItem.objects.get(name="Dried hibiscus").in_stock is True


# --------------------------------------------------------------------- data migration


def _forwards():
    return importlib.import_module("inventory.migrations.0006_pantry_stock_and_aliases").forwards


def test_migration_moves_spellings_into_aliases_and_unstocks_seeded(household, user):
    seeded_lime = PantryItem.objects.create(household=household, name="Lime")
    seeded_water = PantryItem.objects.create(household=household, name="Water")
    imported_ale = PantryItem.objects.create(
        household=household, name="Fever-Tree Ginger Ale", import_key="abc", added_by=user
    )
    mine = PantryItem.objects.create(household=household, name="Lemon", added_by=user)
    other = PantryItem.objects.create(household=household, name="Grenadine")
    PantryItem.objects.update(aliases=[], normalized_aliases=[])
    # Before 0008, rows made outside the importer had no import key.
    PantryItem.objects.exclude(pk=imported_ale.pk).update(import_key="")

    _forwards()(global_apps, None)

    for i in (seeded_lime, seeded_water, imported_ale, mine, other):
        i.refresh_from_db()
    assert seeded_lime.in_stock is False and seeded_lime.aliases == ["limes", "lime juice"]
    assert seeded_water.in_stock is True
    assert imported_ale.in_stock is True and imported_ale.aliases == ["Ginger ale"]
    assert imported_ale.normalized_aliases == ["ginger ale"]
    assert mine.in_stock is True  # added by a person, not the seed
    assert mine.aliases == ["lemons", "lemon juice"]
    assert other.aliases == [] and other.in_stock is True


def test_migration_skips_alias_when_canonical_item_exists(household):
    PantryItem.objects.create(household=household, name="Lime", import_key="k1")
    limes = PantryItem.objects.create(household=household, name="Limes", import_key="k2")
    PantryItem.objects.update(aliases=[], normalized_aliases=[])
    _forwards()(global_apps, None)
    limes.refresh_from_db()
    assert limes.aliases == []  # "Lime" would point at two items


# --------------------------------------------------------------------- list


def test_nav_links_to_pantry(c):
    assert f'href="{LIST}"' in html(c.get(reverse("bottle_list")))


def test_list_grouped_by_kind_with_out_badge(c, pantry):
    page = html(c.get(LIST))
    for name in ("Sparkle Light Tonic Water", "Lime", "Orchard Aromatic Bitters"):
        assert name in page
    assert '<h2 class="group-head">Citrus</h2>' in page
    assert 'class="badge badge-out">Out<' in page
    assert "aka tonic water" in page
    assert "3 items" in page


@pytest.mark.parametrize(
    ("params", "shown", "hidden"),
    [
        ({"kind": "citrus"}, ["Lime"], ["Sparkle", "Orchard"]),
        ({"stock": "out"}, ["Lime"], ["Sparkle", "Orchard"]),
        ({"stock": "in"}, ["Sparkle", "Orchard"], [">Lime<"]),
        ({"q": "tonic"}, ["Sparkle"], ["Orchard", "Lime"]),
        ({"q": "tonic-water"}, ["Sparkle"], ["Orchard"]),  # alias, normalized
        ({"q": "orchard bitters"}, ["Orchard"], ["Sparkle"]),
        ({"kind": "bogus"}, ["Sparkle", "Orchard", "Lime"], []),  # invalid is ignored
    ],
)
def test_filters(c, pantry, params, shown, hidden):
    page = html(c.get(LIST, params, **HTMX))
    for s in shown:
        assert s in page
    for h in hidden:
        assert h not in page


def test_htmx_returns_partial_and_varies(c, pantry):
    resp = c.get(LIST, {"kind": "mixer"}, **HTMX)
    assert "<html" not in html(resp) and "pantry-filters" not in html(resp)
    assert "HX-Request" in resp["Vary"]
    full = c.get(LIST, {"kind": "mixer"})
    assert "<html" in html(full) and 'value="mixer" selected' in html(full)


def test_list_hides_other_households(c, pantry, other_household):
    PantryItem.objects.create(household=other_household, name="Their Orgeat")
    assert "Their Orgeat" not in html(c.get(LIST))


def test_empty_state(c):
    assert "No pantry items match." in html(c.get(LIST))


# --------------------------------------------------------------------- add / edit


def test_add_stamps_household_and_user(c, household, user, pantry):
    resp = c.post(
        ADD,
        item_data(
            quantity="8 oz",
            location=pantry["kitchen"].pk,
            aliases="Demerara simple, rich demerara",
        ),
    )
    assert resp.status_code == 302 and resp.url == LIST
    item = PantryItem.objects.get(name="Demerara syrup")
    assert (item.household, item.added_by, item.in_stock) == (household, user, True)
    assert item.aliases == ["Demerara simple", "rich demerara"]


def test_add_page_has_no_review_fields(c):
    page = html(c.get(ADD))
    assert 'name="aliases"' in page and "needs_review" not in page


def test_add_duplicate_name_rejected(c, pantry):
    resp = c.post(ADD, item_data(name="LIME"))
    assert "&quot;LIME&quot; is already the name or an alias of Lime." in html(resp)


def test_add_name_that_is_another_items_alias_rejected(c, pantry):
    resp = c.post(ADD, item_data(name="Tonic Water"))
    assert "already the name or an alias of Sparkle Light Tonic Water" in html(resp)


def test_alias_clash_rejected(c, pantry):
    resp = c.post(ADD, item_data(aliases="simple, limes, lime"))
    assert "&quot;lime&quot; is already the name or an alias of Lime." in html(resp)
    assert not PantryItem.objects.filter(name="Demerara syrup").exists()


def test_same_name_allowed_in_another_household(c, pantry, other_household):
    PantryItem.objects.create(household=other_household, name="Demerara syrup")
    assert c.post(ADD, item_data()).status_code == 302


def test_edit_prefills_aliases_and_saves(c, pantry):
    tonic = pantry["tonic"]
    page = html(c.get(edit_url(tonic)))
    assert 'value="tonic water"' in page and "needs_review" in page
    resp = c.post(
        edit_url(tonic),
        item_data(name=tonic.name, kind="mixer", aliases="tonic water, light tonic water"),
    )
    assert resp.status_code == 302
    tonic.refresh_from_db()
    assert tonic.normalized_aliases == ["tonic water", "light tonic water"]
    assert tonic.in_stock is True


def test_edit_marks_out_of_stock(c, pantry):
    bitters = pantry["bitters"]
    c.post(edit_url(bitters), item_data(name=bitters.name, kind="bitters", in_stock=None))
    bitters.refresh_from_db()
    assert bitters.in_stock is False


def test_edit_keeps_own_aliases_without_clash(c, pantry):
    tonic = pantry["tonic"]
    resp = c.post(edit_url(tonic), item_data(name=tonic.name, kind="mixer", aliases="tonic water"))
    assert resp.status_code == 302


def test_edit_other_households_item_404(c, other_household):
    theirs = PantryItem.objects.create(household=other_household, name="Their Orgeat")
    assert c.get(edit_url(theirs)).status_code == 404
    assert c.post(edit_url(theirs), item_data(name="Mine now")).status_code == 404


def test_location_choices_scoped_to_items_household(c, user, pantry, other_household):
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    their_shelf = Location.objects.create(household=other_household, name="Their shelf")
    bitters = pantry["bitters"]
    assert "Their shelf" not in html(c.get(edit_url(bitters)))
    resp = c.post(
        edit_url(bitters), item_data(name=bitters.name, kind="bitters", location=their_shelf.pk)
    )
    assert resp.status_code == 200 and "Select a valid choice" in html(resp)


# --------------------------------------------------------------------- stock toggle


def test_htmx_stock_toggle_returns_row(c, pantry):
    lime = pantry["lime"]
    resp = c.post(stock_url(lime), {"in_stock": "on", "next": "/pantry/?kind=citrus"}, **HTMX)
    lime.refresh_from_db()
    assert lime.in_stock is True
    page = html(resp)
    assert page.lstrip().startswith("<li") and f'id="pantry-{lime.pk}"' in page
    assert 'aria-checked="true"' in page and "badge-out" not in page
    assert 'name="next" value="/pantry/?kind=citrus"' in page


def test_stock_toggle_sets_not_flips(c, pantry):
    lime = pantry["lime"]
    c.post(stock_url(lime), {}, **HTMX)
    c.post(stock_url(lime), {}, **HTMX)
    lime.refresh_from_db()
    assert lime.in_stock is False


def test_stock_toggle_without_js_redirects_to_next(c, pantry):
    resp = c.post(stock_url(pantry["lime"]), {"in_stock": "on", "next": "/pantry/?stock=out"})
    assert resp.status_code == 302 and resp.url == "/pantry/?stock=out"


@pytest.mark.parametrize("nxt", ["https://evil.example/", "//evil.example/", ""])
def test_stock_toggle_unsafe_next(c, pantry, nxt):
    assert c.post(stock_url(pantry["lime"]), {"next": nxt}).url == LIST


def test_stock_toggle_other_household_404(c, other_household):
    theirs = PantryItem.objects.create(household=other_household, name="Theirs")
    assert c.post(stock_url(theirs), {}).status_code == 404
    theirs.refresh_from_db()
    assert theirs.in_stock is True


def test_stock_toggle_post_only_and_csrf(user, c, pantry):
    assert c.get(stock_url(pantry["lime"])).status_code == 405
    strict = Client(enforce_csrf_checks=True)
    strict.force_login(user)
    assert strict.post(stock_url(pantry["lime"]), {"in_stock": "on"}).status_code == 403


def test_pantry_requires_login(client, pantry):
    assert "/accounts/login/" in client.get(LIST).url
    assert "/accounts/login/" in client.post(stock_url(pantry["lime"]), {"in_stock": "on"}).url


def test_housemate_can_edit_household_items(client, household, pantry):
    mate = User.objects.create_user("mate", password="pw")
    HouseholdMembership.objects.create(user=mate, household=household, role="member")
    client.force_login(mate)
    assert client.post(stock_url(pantry["lime"]), {"in_stock": "on"}).status_code == 302


def test_alias_matching_another_items_alias_rejected(c, pantry):
    resp = c.post(ADD, item_data(name="Bubbly", kind="mixer", aliases="Tonic-Water"))
    assert "&quot;Tonic-Water&quot; is already the name or an alias of Sparkle Light" in html(resp)
