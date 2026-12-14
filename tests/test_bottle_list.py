"""#4 bottle list: search, filters, sort, htmx partials, scoping."""

from decimal import Decimal

import pytest
from django.urls import reverse

from inventory.models import Bottle, Category, Location, PickDetails, Product

pytestmark = pytest.mark.django_db
URL = "/bottles/"
HTMX = {"HTTP_HX_REQUEST": "true"}


@pytest.fixture
def bar(household, other_household):
    cat = {c.slug: c for c in Category.objects.all()}
    shelf = Location.objects.create(household=household, name="Bourbon shelf")
    cart = Location.objects.create(household=household, name="Bar cart")

    def bottle(name, slug, *, brand="", proof=None, default_proof=None, hh=household, **kw):
        product, _ = Product.objects.get_or_create(
            household=hh,
            name=name,
            category=cat[slug],
            defaults={"brand": brand, "default_proof": default_proof},
        )
        return Bottle.objects.create(household=hh, product=product, proof=proof, **kw)

    b = {
        "eagle": bottle(
            "Eagle Ten", "bourbon", brand="Riverbend", proof=Decimal("90"), location=shelf
        ),
        "pick": bottle("Lakeside Pick", "bourbon", proof=Decimal("118.4"), location=shelf),
        "rye": bottle(
            "Harbor Rye",
            "rye",
            default_proof=Decimal("104"),
            location=cart,
            status="open",
            remaining_ml=375,
        ),
        "scotch": bottle(
            "Thistle 12", "scotch", proof=Decimal("86"), location=cart, sipping_only=True
        ),
        "mystery": bottle(
            "Mystery decanter", "whiskey", location=cart, needs_review=True, review_note="Identify"
        ),
        "vodka": bottle("Plain Vodka", "vodka", proof=Decimal("80"), location=shelf),
        "gone": bottle(
            "Finished Bourbon", "bourbon", proof=Decimal("100"), status="finished", remaining_ml=0
        ),
        "gift": bottle("Gifted Rye", "rye", proof=Decimal("95"), status="gifted"),
        "theirs": bottle(
            "Other House Bourbon", "bourbon", proof=Decimal("101"), hh=other_household
        ),
    }
    PickDetails.objects.create(bottle=b["pick"], pick_name="Lakeside ABC 2025")
    b["shelf"], b["cart"] = shelf, cart
    b["their_location"] = Location.objects.create(household=other_household, name="Theirs")
    return b


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


def names(resp):
    return [b.product.name for b in resp.context["bottles"]]


# --------------------------------------------------------------------- defaults & scoping


def test_requires_login(client):
    assert "/accounts/login/" in client.get(URL).url


def test_default_hides_finished_and_gifted_and_other_households(c, bar):
    shown = names(c.get(URL))
    assert "Finished Bourbon" not in shown and "Gifted Rye" not in shown
    assert "Other House Bourbon" not in shown
    assert len(shown) == 6


@pytest.mark.parametrize(
    ("status", "expected"),
    [
        ("finished", ["Finished Bourbon"]),
        ("gifted", ["Gifted Rye"]),
        ("open", ["Harbor Rye"]),
        ("all", None),
    ],
)
def test_status_filter(c, bar, status, expected):
    shown = names(c.get(URL, {"status": status}))
    if expected is None:
        assert len(shown) == 8 and "Finished Bourbon" in shown
    else:
        assert shown == expected


# --------------------------------------------------------------------- search


def test_search_by_name_case_insensitive(c, bar):
    assert names(c.get(URL, {"q": "eagle"})) == ["Eagle Ten"]


def test_search_by_brand(c, bar):
    assert names(c.get(URL, {"q": "riverBEND"})) == ["Eagle Ten"]


def test_search_all_terms_must_match(c, bar):
    assert names(c.get(URL, {"q": "harbor rye"})) == ["Harbor Rye"]
    assert names(c.get(URL, {"q": "harbor vodka"})) == []


def test_search_respects_status_default(c, bar):
    assert names(c.get(URL, {"q": "finished"})) == []
    assert names(c.get(URL, {"q": "finished", "status": "all"})) == ["Finished Bourbon"]


# --------------------------------------------------------------------- filters


def test_category_filter_includes_children(c, bar):
    whiskey = Category.objects.get(slug="whiskey")
    shown = set(names(c.get(URL, {"category": whiskey.pk})))
    assert shown == {"Eagle Ten", "Lakeside Pick", "Harbor Rye", "Thistle 12", "Mystery decanter"}
    bourbon = Category.objects.get(slug="bourbon")
    assert set(names(c.get(URL, {"category": bourbon.pk}))) == {"Eagle Ten", "Lakeside Pick"}


def test_category_choices_only_used_categories_in_tree_order(c, bar):
    choices = [label for _, label in c.get(URL).context["filter_form"].fields["category"].choices]
    assert choices[0] == "All categories"
    assert "Whiskey" in choices and " Bourbon" in choices
    assert choices.index("Whiskey") < choices.index(" Bourbon")
    assert "Wine" not in choices and "Gin" not in choices


def test_location_filter(c, bar):
    shown = set(names(c.get(URL, {"location": bar["cart"].pk})))
    assert shown == {"Harbor Rye", "Thistle 12", "Mystery decanter"}


def test_other_households_location_is_ignored_not_leaked(c, bar):
    resp = c.get(URL, {"location": bar["their_location"].pk})
    assert resp.status_code == 200
    assert "Other House Bourbon" not in names(resp)
    choices = dict(resp.context["filter_form"].fields["location"].choices)
    assert "Theirs" not in choices.values()


def test_sipping_and_review_filters(c, bar):
    # The store pick is sipping-only by default (PickDetails sets it).
    assert names(c.get(URL, {"sipping": "on"})) == ["Lakeside Pick", "Thistle 12"]
    assert names(c.get(URL, {"review": "on"})) == ["Mystery decanter"]


def test_filters_combine(c, bar):
    assert names(c.get(URL, {"location": bar["shelf"].pk, "q": "plain"})) == ["Plain Vodka"]


# --------------------------------------------------------------------- sort


def test_sort_by_name_default(c, bar):
    shown = names(c.get(URL))
    assert shown == sorted(shown, key=str.lower)


def test_sort_by_proof_uses_effective_proof_nulls_last(c, bar):
    shown = names(c.get(URL, {"sort": "proof_desc"}))
    # Harbor Rye has no bottle proof but its product says 104.
    assert shown == [
        "Lakeside Pick",
        "Harbor Rye",
        "Eagle Ten",
        "Thistle 12",
        "Plain Vodka",
        "Mystery decanter",
    ]
    assert names(c.get(URL, {"sort": "proof"}))[:2] == ["Plain Vodka", "Thistle 12"]
    assert names(c.get(URL, {"sort": "proof"}))[-1] == "Mystery decanter"


def test_sort_by_category(c, bar):
    shown = names(c.get(URL, {"sort": "category"}))
    assert shown[:2] == ["Eagle Ten", "Lakeside Pick"]  # Bourbon first
    assert shown[-1] == "Mystery decanter"  # Whiskey last


def test_bad_sort_value_falls_back(c, bar):
    resp = c.get(URL, {"sort": "drop table"})
    assert resp.status_code == 200 and len(names(resp)) == 6


# --------------------------------------------------------------------- rows


def test_row_contents(c, bar):
    html = c.get(URL).content.decode()
    assert "Lakeside Pick" in html and "badge-pick" in html
    assert "badge-review" in html
    assert "118.4 proof" in html and "104 proof" in html  # bottle proof, product fallback
    assert ">½<" in html  # fill label from fill.py
    assert ">sealed<" in html
    assert "Bourbon shelf" in html
    assert reverse("bottle_detail", args=[bar["eagle"].pk]) in html


def test_row_badge_for_finished_when_shown(c, bar):
    html = c.get(URL, {"status": "finished"}).content.decode()
    assert "Finished" in html and ">empty<" in html


def test_empty_state(c, bar):
    html = c.get(URL, {"q": "nothing matches this"}).content.decode()
    assert "No bottles match." in html


# --------------------------------------------------------------------- htmx & URL state


def test_full_page_has_form_wired_for_htmx(c, bar):
    html = c.get(URL).content.decode()
    assert "<html" in html
    assert 'hx-push-url="true"' in html
    assert 'hx-target="#results"' in html
    assert "delay:300ms" in html
    assert 'id="results"' in html


def test_htmx_request_returns_only_the_partial(c, bar):
    html = c.get(URL, {"q": "eagle"}, **HTMX).content.decode()
    assert "<html" not in html and 'class="filters"' not in html
    assert "Eagle Ten" in html and "1 bottle" in html


@pytest.mark.parametrize("headers", [{}, HTMX], ids=["full", "partial"])
def test_vary_on_hx_request(c, bar, headers):
    """Full page and partial share a URL, so caches must key on HX-Request."""
    vary = c.get(URL, **headers)["Vary"]
    assert "HX-Request" in [v.strip() for v in vary.split(",")]


def test_history_restore_returns_full_page(c, bar):
    resp = c.get(URL, {"q": "eagle"}, HTTP_HX_HISTORY_RESTORE_REQUEST="true", **HTMX)
    assert "<html" in resp.content.decode()


def test_form_reflects_query_string(c, bar):
    html = c.get(
        URL,
        {"q": "rye", "location": bar["cart"].pk, "status": "all", "sort": "proof", "sipping": "on"},
    ).content.decode()
    assert 'value="rye"' in html
    assert f'<option value="{bar["cart"].pk}" selected>' in html
    assert '<option value="all" selected>' in html
    assert '<option value="proof" selected>' in html
    assert 'name="sipping" id="id_sipping" checked' in html
    assert '<details class="filter-panel" open>' in html  # filters open when active


# --------------------------------------------------------------------- detail placeholder


def test_detail_placeholder_and_scoping(c, bar):
    assert c.get(reverse("bottle_detail", args=[bar["eagle"].pk])).status_code == 200
    assert c.get(reverse("bottle_detail", args=[bar["theirs"].pk])).status_code == 404


def test_home_redirects_to_bottles(c, bar):
    assert c.get("/").url == URL


def test_proof_filter():
    from inventory.templatetags.inventory_tags import proof

    assert proof(Decimal("118.40")) == "118.4"
    assert proof(Decimal("90.00")) == "90"
    assert proof(Decimal("96.48")) == "96.48"
    assert proof(None) == ""
