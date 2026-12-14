from django.db import migrations

# (slug, name, parent_slug)
CATEGORIES = [
    ("whiskey", "Whiskey", None),
    ("bourbon", "Bourbon", "whiskey"),
    ("rye", "Rye", "whiskey"),
    ("scotch", "Scotch", "whiskey"),
    ("irish-whiskey", "Irish Whiskey", "whiskey"),
    ("japanese-whisky", "Japanese Whisky", "whiskey"),
    ("american-single-malt", "American Single Malt", "whiskey"),
    ("agave", "Agave", None),
    ("tequila", "Tequila", "agave"),
    ("mezcal", "Mezcal", "agave"),
    ("vodka", "Vodka", None),
    ("gin", "Gin", None),
    ("rum", "Rum", None),
    ("brandy", "Brandy", None),
    ("cognac", "Cognac", "brandy"),
    ("liqueur", "Liqueur", None),
    ("amaro", "Amaro", "liqueur"),
    ("vermouth", "Vermouth", None),
    ("wine", "Wine", None),
    ("sparkling-wine", "Sparkling Wine", "wine"),
    ("beer", "Beer", None),
]


def seed(apps, schema_editor):
    Category = apps.get_model("inventory", "Category")
    by_slug = {}
    for slug, name, parent_slug in CATEGORIES:
        obj, _ = Category.objects.get_or_create(
            slug=slug, defaults={"name": name, "parent": by_slug.get(parent_slug)}
        )
        by_slug[slug] = obj


def unseed(apps, schema_editor):
    Category = apps.get_model("inventory", "Category")
    slugs = [slug for slug, _, _ in CATEGORIES]
    # Children first, and only categories nothing references.
    for slug in reversed(slugs):
        Category.objects.filter(slug=slug, products__isnull=True, children__isnull=True).delete()


class Migration(migrations.Migration):
    dependencies = [("inventory", "0002_initial")]

    operations = [migrations.RunPython(seed, unseed)]
