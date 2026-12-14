from decimal import Decimal

import pytest
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction

from inventory.models import Bottle, Category, PantryItem, PickDetails, Pour, Product
from recipes.models import Recipe, RecipeIngredient

pytestmark = pytest.mark.django_db


# --------------------------------------------------------------------- categories


def test_category_tree_seeded():
    bourbon = Category.objects.get(slug="bourbon")
    assert bourbon.parent.slug == "whiskey"
    assert Category.objects.get(slug="tequila").parent.slug == "agave"
    assert str(bourbon) == "Whiskey › Bourbon"


# --------------------------------------------------------------------- bottle basics


def test_remaining_defaults_to_size(make_bottle):
    assert make_bottle(size_ml=375).remaining_ml == 375


def test_remaining_cannot_exceed_size(make_bottle):
    with pytest.raises(IntegrityError), transaction.atomic():
        make_bottle(size_ml=375, remaining_ml=750)


def test_effective_proof_falls_back_to_product(make_bottle):
    bottle = make_bottle()
    bottle.product.default_proof = Decimal("90")
    assert bottle.effective_proof == Decimal("90")
    bottle.proof = Decimal("121.2")
    assert bottle.effective_proof == Decimal("121.2")


def test_product_unique_per_household_and_category(household, bourbon):
    Product.objects.create(household=household, name="Dupe", category=bourbon)
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.create(household=household, name="Dupe", category=bourbon)


def test_global_products_also_unique(bourbon):
    Product.objects.create(household=None, name="Catalog", category=bourbon)
    with pytest.raises(IntegrityError), transaction.atomic():
        Product.objects.create(household=None, name="Catalog", category=bourbon)


# --------------------------------------------------------------------- picks


def test_pick_details_sets_sipping_only(make_bottle):
    bottle = make_bottle()
    assert bottle.sipping_only is False
    PickDetails.objects.create(bottle=bottle, pick_name="Lakeside ABC 2025")
    bottle.refresh_from_db()
    assert bottle.sipping_only is True
    assert bottle.is_pick


def test_sipping_only_can_be_switched_off_after_pick(make_bottle):
    bottle = make_bottle()
    pick = PickDetails.objects.create(bottle=bottle)
    Bottle.objects.filter(pk=bottle.pk).update(sipping_only=False)
    pick.barrel_no = "42"
    pick.save()  # editing the pick must not force it back on
    bottle.refresh_from_db()
    assert bottle.sipping_only is False


# --------------------------------------------------------------------- pours


def test_pour_decrements_and_opens(make_bottle, user):
    bottle = make_bottle(size_ml=750)
    pour = bottle.record_pour(Decimal("2"), user=user)
    bottle.refresh_from_db()
    assert bottle.remaining_ml == 750 - 59  # 2 oz = 59.147 ml
    assert bottle.status == Bottle.Status.OPEN
    assert bottle.opened_on is not None
    assert pour.user == user and Pour.objects.count() == 1


def test_pour_never_goes_below_zero(make_bottle):
    bottle = make_bottle(size_ml=750, remaining_ml=30, status="open")
    bottle.record_pour(5)
    bottle.refresh_from_db()
    assert bottle.remaining_ml == 0
    assert bottle.fill_label == "empty"


def test_pour_rejects_non_positive(make_bottle):
    with pytest.raises(ValueError):
        make_bottle().record_pour(0)


def test_saving_pour_directly_does_not_decrement(make_bottle):
    bottle = make_bottle()
    Pour.objects.create(bottle=bottle, amount_oz=Decimal("2"))
    bottle.refresh_from_db()
    assert bottle.remaining_ml == 750


# --------------------------------------------------------------------- tastings


def test_tasting_rating_range_enforced(make_bottle):
    from inventory.models import Tasting

    bottle = make_bottle()
    with pytest.raises(IntegrityError), transaction.atomic():
        Tasting.objects.create(bottle=bottle, rating=101)
    Tasting.objects.create(bottle=bottle, rating=100)


# --------------------------------------------------------------------- recipe ingredients


@pytest.fixture
def recipe(household):
    return Recipe.objects.create(household=household, name="Test Drink")


@pytest.fixture
def pantry_item(household):
    return PantryItem.objects.create(household=household, name="Lime", kind="citrus")


def test_ingredient_with_exactly_one_target_ok(recipe, bourbon, pantry_item, household):
    product = Product.objects.create(household=household, name="X", category=bourbon)
    RecipeIngredient.objects.create(recipe=recipe, category=bourbon, requires_bottled_in_bond=True)
    RecipeIngredient.objects.create(recipe=recipe, product=product)
    RecipeIngredient.objects.create(recipe=recipe, pantry_item=pantry_item)
    assert recipe.ingredients.count() == 3


def test_ingredient_with_no_target_rejected(recipe):
    with pytest.raises(IntegrityError), transaction.atomic():
        RecipeIngredient.objects.create(recipe=recipe)


@pytest.mark.parametrize("combo", ["category+product", "category+pantry", "product+pantry", "all"])
def test_ingredient_with_two_targets_rejected(combo, recipe, bourbon, pantry_item, household):
    product = Product.objects.create(household=household, name="X", category=bourbon)
    targets = {
        "category+product": {"category": bourbon, "product": product},
        "category+pantry": {"category": bourbon, "pantry_item": pantry_item},
        "product+pantry": {"product": product, "pantry_item": pantry_item},
        "all": {"category": bourbon, "product": product, "pantry_item": pantry_item},
    }[combo]
    with pytest.raises(IntegrityError), transaction.atomic():
        RecipeIngredient.objects.create(recipe=recipe, **targets)


def test_requirements_need_category(recipe, pantry_item):
    with pytest.raises(IntegrityError), transaction.atomic():
        RecipeIngredient.objects.create(
            recipe=recipe, pantry_item=pantry_item, requires_bottled_in_bond=True
        )


def test_exactly_one_rule_surfaces_in_validation(recipe):
    with pytest.raises(ValidationError, match="exactly one"):
        RecipeIngredient(recipe=recipe).full_clean()


def test_ingredient_str(recipe, bourbon):
    ing = RecipeIngredient.objects.create(
        recipe=recipe,
        category=bourbon,
        amount=Decimal("2.00"),
        unit="oz",
        requires_bottled_in_bond=True,
    )
    assert str(ing) == "2 oz Bourbon (BiB)"


# --------------------------------------------------------------------- bottles are never deleted


def test_bottle_delete_raises(make_bottle):
    from inventory.models import BottleDeletionError

    bottle = make_bottle()
    with pytest.raises(BottleDeletionError, match="never deleted"):
        bottle.delete()
    assert Bottle.objects.filter(pk=bottle.pk).exists()


def test_bottle_queryset_delete_raises(make_bottle):
    from inventory.models import BottleDeletionError

    make_bottle()
    with pytest.raises(BottleDeletionError):
        Bottle.objects.all().delete()
    with pytest.raises(BottleDeletionError):
        Bottle.objects.filter(status="sealed").delete()
    assert Bottle.objects.count() == 1


def test_bottle_delete_explicit_override(make_bottle):
    one, two = make_bottle(), make_bottle()
    one.delete(allow_delete=True)
    Bottle.objects.filter(pk=two.pk).delete(allow_delete=True)
    assert not Bottle.objects.exists()


def test_household_delete_still_cascades_to_bottles(household, make_bottle):
    bottle = make_bottle()
    PickDetails.objects.create(bottle=bottle)
    household.delete()
    assert not Bottle.objects.exists()
    assert not PickDetails.objects.exists()


def test_household_delete_cascades_through_recipes_and_pantry(household, make_bottle, bourbon):
    from recipes.seed import seed_recipes

    make_bottle()
    seed_recipes(household)  # recipes whose ingredients point at pantry items
    product = Product.objects.create(household=household, name="Used", category=bourbon)
    recipe = Recipe.objects.get(household=household, name="Hibiscus Old Fashioned")
    RecipeIngredient.objects.create(recipe=recipe, product=product)
    household.delete()
    assert not Bottle.objects.exists()
    assert not PantryItem.objects.exists()
    assert not Recipe.objects.exists()
    assert not Product.objects.exists()


def test_product_with_bottles_cannot_be_deleted_alone(make_bottle):
    from django.db.models import RestrictedError

    bottle = make_bottle()
    with pytest.raises(RestrictedError), transaction.atomic():
        bottle.product.delete()


def test_pantry_item_used_in_recipe_cannot_be_deleted_alone(recipe, pantry_item):
    from django.db.models import RestrictedError

    RecipeIngredient.objects.create(recipe=recipe, pantry_item=pantry_item)
    with pytest.raises(RestrictedError), transaction.atomic():
        pantry_item.delete()
