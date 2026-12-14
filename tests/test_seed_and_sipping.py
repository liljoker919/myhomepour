import pytest
from django.core.management import call_command

from inventory.importers.csv_inventory import InventoryImporter
from inventory.models import Bottle, PantryItem, PickDetails
from inventory.sipping import apply_sipping_defaults
from recipes.models import Recipe, RecipeIngredient
from recipes.seed import seed_recipes

pytestmark = pytest.mark.django_db


def test_seed_recipes_idempotent(household):
    first = seed_recipes(household)
    assert len(first.recipes_created) == 8
    second = seed_recipes(household)
    assert second.recipes_created == [] and len(second.recipes_skipped) == 8
    assert Recipe.objects.filter(household=household, is_house_recipe=True).count() == 8


def test_seed_links_syrup_and_respects_requirements(household):
    seed_recipes(household)
    syrup = PantryItem.objects.get(normalized_name="hibiscus cinnamon syrup")
    assert syrup.kind == "syrup" and syrup.house_recipe.name == "Hibiscus–cinnamon syrup"
    sour = Recipe.objects.get(name="Hibiscus Whiskey Sour")
    spirit = sour.ingredients.get(category__isnull=False)
    assert spirit.category.slug == "bourbon" and spirit.requires_bottled_in_bond
    assert sour.ingredients.get(optional_flag=True).pantry_item.name == "Egg white"
    marg = Recipe.objects.get(name="Jamaica Margarita").ingredients.get(category__isnull=False)
    assert marg.required_style == "Añejo"


def test_seed_reuses_imported_pantry_items(household, sample_csv):
    InventoryImporter(household_name=household.name).run(sample_csv)
    report = seed_recipes(household)
    assert "Dried hibiscus" in report.staples_matched
    assert PantryItem.objects.filter(normalized_name="dried hibiscus").count() == 1
    assert RecipeIngredient.objects.filter(pantry_item__name="Dried hibiscus").exists()


def test_seed_command(household, capsys):
    call_command("seed_recipes")
    assert "Recipes created (8)" in capsys.readouterr().out


def test_sipping_defaults(household, make_bottle):
    willett = make_bottle("Willett Family Estate Small Batch Rye")
    ec18 = make_bottle("Elijah Craig 18 Single Barrel")
    mac15 = make_bottle("Macallan 15 Double Cask")
    mac12 = make_bottle("Macallan 12 Double Cask")
    pick = make_bottle("Some Store Pick")
    PickDetails.objects.create(bottle=pick)
    Bottle.objects.filter(pk=pick.pk).update(sipping_only=False)

    dry = apply_sipping_defaults(household, dry_run=True)
    assert dry.changed == 4
    assert not Bottle.objects.filter(sipping_only=True).exists()

    report = apply_sipping_defaults(household)
    assert {b.pk for _, b, _ in report.matched} == {willett.pk, ec18.pk, mac15.pk, pick.pk}
    assert report.unmatched_rules == ["Macallan 18"]
    mac12.refresh_from_db()
    assert not mac12.sipping_only
    assert Bottle.objects.filter(sipping_only=True).count() == 4
