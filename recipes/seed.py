"""House recipes seeded by `manage.py seed_recipes`.

Ingredients point at a Category (with optional requirements), or at a pantry
staple. A staple reuses the household's existing PantryItem whose name or alias
(PantryItem.aliases, editable on the pantry page) matches the staple's name or
one of its usual spellings below. A missing staple is created with those
spellings as its aliases, and out of stock (except water and sugar): seeding
doesn't mean you have limes.
"""

from dataclasses import dataclass, field
from decimal import Decimal

from django.db import transaction

from core.text import normalize_name
from inventory.models import Category, PantryItem
from recipes.models import Recipe, RecipeIngredient

U = RecipeIngredient.Unit

# key: (canonical name, kind, usual spellings). The spellings are only a starting point:
# they're stored as the created item's aliases, which are then edited as data.
STAPLES = {
    "water": ("Water", "other", []),
    "sugar": ("Sugar", "other", ["cane sugar", "white sugar", "granulated sugar"]),
    "hibiscus": ("Dried hibiscus", "botanical", ["hibiscus", "dried hibiscus flowers"]),
    "cinnamon": ("Cinnamon sticks", "botanical", ["cinnamon stick", "cinnamon"]),
    "hibiscus_syrup": (
        "Hibiscus–cinnamon syrup",
        "syrup",
        ["hibiscus cinnamon syrup", "hibiscus syrup"],
    ),
    "angostura": ("Angostura bitters", "bitters", ["angostura"]),
    "orange": ("Orange", "citrus", ["oranges"]),
    "lime": ("Lime", "citrus", ["limes", "lime juice"]),
    "lemon": ("Lemon", "citrus", ["lemons", "lemon juice"]),
    "egg_white": ("Egg white", "other", ["egg whites", "eggs", "egg"]),
    "tonic": (
        "Light tonic water",
        "mixer",
        ["q light tonic water", "light tonic", "tonic water", "tonic"],
    ),
    "ginger_honey": (
        "Ginger-honey syrup",
        "syrup",
        ["tipplemans ginger honey syrup", "ginger honey syrup"],
    ),
    "soda": ("Soda water", "mixer", ["club soda", "sparkling water", "seltzer"]),
    "ginger_ale": ("Ginger ale", "mixer", ["fever tree ginger ale"]),
}

ASSUMED_ON_HAND = {"water", "sugar"}  # created in stock; every other staple starts out

SYRUP_RECIPE = "Hibiscus–cinnamon syrup"


def cat(slug, *, style="", bib=False, barrel_proof=False):
    return {
        "category": slug,
        "required_style": style,
        "requires_bottled_in_bond": bib,
        "requires_barrel_proof": barrel_proof,
    }


def pantry(key):
    return {"pantry": key}


def line(amount, unit, target, *, optional=False, note=""):
    return {
        "amount": None if amount is None else Decimal(amount),
        "unit": unit,
        "optional": optional,
        "note": note,
        **target,
    }


HOUSE_RECIPES = [
    {
        "name": SYRUP_RECIPE,
        "glass": "",
        "garnish": "",
        "method": "Bring water and sugar to a simmer until the sugar dissolves. Off the heat, "
        "add the hibiscus and cinnamon sticks and steep 20 minutes. Strain and "
        "refrigerate; keeps up to 2 weeks.",
        "ingredients": [
            line("1", U.CUP, pantry("water")),
            line("1", U.CUP, pantry("sugar")),
            line("0.25", U.CUP, pantry("hibiscus")),
            line("2", U.STICK, pantry("cinnamon")),
        ],
    },
    {
        "name": "Hibiscus Old Fashioned",
        "glass": "Rocks",
        "garnish": "Orange peel",
        "method": "Stir bourbon, syrup and bitters with ice. Strain over a large cube. "
        "Express the orange peel over the top.",
        "ingredients": [
            line("2", U.OZ, cat("bourbon")),
            line("0.25", U.OZ, pantry("hibiscus_syrup")),
            line("2", U.DASH, pantry("angostura")),
            line(None, U.PIECE, pantry("orange"), note="peel, for garnish"),
        ],
    },
    {
        "name": "Jamaica Margarita",
        "glass": "Rocks",
        "garnish": "Cinnamon-sugar rim",
        "method": "Rim the glass with cinnamon sugar. Shake tequila, lime and syrup hard "
        "with ice; strain over fresh ice.",
        "ingredients": [
            line("2", U.OZ, cat("tequila", style="Añejo")),
            line("1", U.OZ, pantry("lime"), note="fresh juice"),
            line("0.75", U.OZ, pantry("hibiscus_syrup")),
            line(None, U.TO_TASTE, pantry("sugar"), note="with ground cinnamon, for the rim"),
        ],
    },
    {
        "name": "Hibiscus Whiskey Sour",
        "glass": "Coupe or rocks",
        "garnish": "",
        "method": "Dry shake (if using egg white), then shake with ice and strain.",
        "ingredients": [
            line("2", U.OZ, cat("bourbon", bib=True)),
            line("0.75", U.OZ, pantry("lemon"), note="fresh juice"),
            line("0.75", U.OZ, pantry("hibiscus_syrup")),
            line("1", U.PIECE, pantry("egg_white"), optional=True),
        ],
    },
    {
        "name": "Hibiscus Tonic",
        "glass": "Highball",
        "garnish": "Lime wheel",
        "method": "Build vodka and syrup over ice, squeeze in lime, top with light tonic.",
        "ingredients": [
            line("1.5", U.OZ, cat("vodka")),
            line("0.5", U.OZ, pantry("hibiscus_syrup")),
            line(None, U.PIECE, pantry("lime"), note="wedge, squeezed"),
            line(None, U.TOP, pantry("tonic")),
        ],
    },
    {
        "name": "Spiced Hibiscus Toddy",
        "glass": "Mug",
        "garnish": "Lemon wheel",
        "method": "Steep hibiscus and a cinnamon stick in hot water to make tea. Add bourbon, "
        "ginger-honey syrup and lemon to a warmed mug; top with the hot tea.",
        "ingredients": [
            line(None, U.TOP, pantry("hibiscus"), note="brewed hot with cinnamon as tea"),
            line("1", U.STICK, pantry("cinnamon")),
            line("1.5", U.OZ, cat("bourbon", bib=True)),
            line(None, U.TO_TASTE, pantry("ginger_honey")),
            line(None, U.PIECE, pantry("lemon"), note="squeeze"),
        ],
    },
    {
        "name": "Limoncello Spritz",
        "glass": "Wine glass",
        "garnish": "Lemon twist",
        "method": "Build over ice and top with soda (or ginger ale).",
        "ingredients": [
            line("1.5", U.OZ, cat("liqueur", style="Lemon"), note="limoncello"),
            line("0.5", U.OZ, pantry("hibiscus_syrup")),
            line(None, U.TOP, pantry("soda"), note="or ginger ale"),
        ],
    },
    {
        "name": "Agua de jamaica",
        "glass": "Highball",
        "garnish": "Lime wheel",
        "method": "Brew hibiscus tea, sweeten lightly, chill. Serve cold over ice with lime. "
        "No alcohol.",
        "ingredients": [
            line(None, U.TOP, pantry("hibiscus"), note="brewed as tea and chilled"),
            line(None, U.PIECE, pantry("lime"), note="squeeze"),
            line(None, U.TO_TASTE, pantry("sugar"), note="a little"),
        ],
    },
]


@dataclass
class SeedReport:
    recipes_created: list[str] = field(default_factory=list)
    recipes_skipped: list[str] = field(default_factory=list)
    staples_created: list[str] = field(default_factory=list)
    staples_matched: list[str] = field(default_factory=list)
    staples_out_of_stock: list[str] = field(default_factory=list)


def _staple(household, key, report, cache) -> PantryItem:
    if key in cache:
        return cache[key]
    name, kind, aliases = STAPLES[key]
    candidates = [normalize_name(name), *(normalize_name(a) for a in aliases)]
    items = list(PantryItem.objects.filter(household=household).named(candidates).order_by("pk"))
    # Prefer a name match over an alias match, and earlier candidates over later ones.
    item = next(
        (i for c in candidates for i in items if i.normalized_name == c),
        next((i for c in candidates for i in items if c in i.normalized_aliases), None),
    )
    if item is None:
        item = PantryItem.objects.create(
            household=household,
            name=name,
            kind=kind,
            aliases=list(aliases),
            in_stock=key in ASSUMED_ON_HAND,
        )
        report.staples_created.append(name)
        if not item.in_stock:
            report.staples_out_of_stock.append(name)
    elif item.name not in report.staples_matched:
        report.staples_matched.append(item.name)
    cache[key] = item
    return item


@transaction.atomic
def seed_recipes(household) -> SeedReport:
    report = SeedReport()
    cache: dict[str, PantryItem] = {}
    categories = {c.slug: c for c in Category.objects.all()}
    for spec in HOUSE_RECIPES:
        recipe, created = Recipe.objects.get_or_create(
            household=household,
            name=spec["name"],
            defaults={
                "method": spec["method"],
                "glass": spec["glass"],
                "garnish": spec["garnish"],
                "is_house_recipe": True,
                "source": "House recipe",
            },
        )
        if not created:
            report.recipes_skipped.append(recipe.name)
            continue
        report.recipes_created.append(recipe.name)
        for order, ing in enumerate(spec["ingredients"], start=1):
            target = {}
            if "category" in ing:
                target = {
                    "category": categories[ing["category"]],
                    "required_style": ing["required_style"],
                    "requires_bottled_in_bond": ing["requires_bottled_in_bond"],
                    "requires_barrel_proof": ing["requires_barrel_proof"],
                }
            else:
                target = {"pantry_item": _staple(household, ing["pantry"], report, cache)}
            RecipeIngredient.objects.create(
                recipe=recipe,
                order=order,
                amount=ing["amount"],
                unit=ing["unit"],
                optional_flag=ing["optional"],
                note=ing["note"],
                **target,
            )

    # The house syrup is both a recipe and something on the shelf.
    syrup_item = _staple(household, "hibiscus_syrup", report, cache)
    if syrup_item.house_recipe_id is None:
        syrup_item.house_recipe = Recipe.objects.get(household=household, name=SYRUP_RECIPE)
        syrup_item.save(update_fields=["house_recipe", "updated_at"])
    return report
