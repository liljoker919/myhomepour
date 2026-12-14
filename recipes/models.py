from django.db import models
from django.db.models import Q

from core.models import TimeStampedModel


class Recipe(TimeStampedModel):
    """A drink or house-made component. household=NULL is reserved for shared classics."""

    HOUSEHOLD_LOOKUP = "household"
    HOUSEHOLD_ALLOWS_GLOBAL = True

    household = models.ForeignKey(
        "accounts.Household",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="recipes",
    )
    name = models.CharField(max_length=160)
    method = models.TextField(blank=True)
    glass = models.CharField(max_length=60, blank=True)
    garnish = models.CharField(max_length=160, blank=True)
    source = models.CharField(max_length=200, blank=True)
    is_house_recipe = models.BooleanField(default=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["household", "name"],
                name="unique_recipe_name_per_household",
                nulls_distinct=False,
            ),
        ]

    def __str__(self):
        return self.name


class RecipeIngredient(models.Model):
    """One line of a recipe. Points at exactly one of: a Category (optionally with
    style / attribute requirements, e.g. bottled-in-bond bourbon), a specific
    Product, or a PantryItem."""

    HOUSEHOLD_LOOKUP = "recipe__household"
    HOUSEHOLD_ALLOWS_GLOBAL = True

    class Unit(models.TextChoices):
        OZ = "oz", "oz"
        ML = "ml", "ml"
        DASH = "dash", "dash"
        BARSPOON = "barspoon", "barspoon"
        TSP = "tsp", "tsp"
        TBSP = "tbsp", "tbsp"
        CUP = "cup", "cup"
        STICK = "stick", "stick"
        PIECE = "piece", "piece"
        TOP = "top", "to top"
        TO_TASTE = "to_taste", "to taste"
        NONE = "", "—"

    recipe = models.ForeignKey(Recipe, on_delete=models.CASCADE, related_name="ingredients")
    order = models.PositiveSmallIntegerField(default=0)
    amount = models.DecimalField(max_digits=6, decimal_places=2, null=True, blank=True)
    unit = models.CharField(max_length=10, choices=Unit.choices, blank=True)
    optional_flag = models.BooleanField("optional", default=False)
    note = models.CharField(max_length=160, blank=True, help_text='e.g. "or ginger ale"')

    category = models.ForeignKey(
        "inventory.Category", on_delete=models.PROTECT, null=True, blank=True, related_name="+"
    )
    required_style = models.CharField(
        max_length=80, blank=True, help_text='Only with a category, e.g. "Añejo".'
    )
    requires_bottled_in_bond = models.BooleanField(default=False)
    requires_barrel_proof = models.BooleanField(default=False)

    # RESTRICT (not PROTECT) so deleting a household removes its recipes, products and
    # pantry items together, while a used product/pantry item can't be deleted alone.
    product = models.ForeignKey(
        "inventory.Product", on_delete=models.RESTRICT, null=True, blank=True, related_name="+"
    )
    pantry_item = models.ForeignKey(
        "inventory.PantryItem",
        on_delete=models.RESTRICT,
        null=True,
        blank=True,
        related_name="recipe_uses",
    )

    class Meta:
        ordering = ["recipe", "order", "id"]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(category__isnull=False, product__isnull=True, pantry_item__isnull=True)
                    | Q(category__isnull=True, product__isnull=False, pantry_item__isnull=True)
                    | Q(category__isnull=True, product__isnull=True, pantry_item__isnull=False)
                ),
                name="ingredient_exactly_one_target",
                violation_error_message=(
                    "Choose exactly one of: category, product or pantry item."
                ),
            ),
            models.CheckConstraint(
                condition=(
                    Q(category__isnull=False)
                    | Q(
                        required_style="",
                        requires_bottled_in_bond=False,
                        requires_barrel_proof=False,
                    )
                ),
                name="ingredient_requirements_need_category",
                violation_error_message=(
                    "Style / bottled-in-bond / barrel-proof requirements only apply to a category."
                ),
            ),
        ]

    def __str__(self):
        parts = []
        if self.amount is not None:
            parts.append(f"{self.amount.normalize():f}")
        if self.unit and self.unit not in (self.Unit.TOP, self.Unit.TO_TASTE):
            parts.append(self.get_unit_display())
        parts.append(self.target_label)
        if self.unit in (self.Unit.TOP, self.Unit.TO_TASTE):
            parts.append(f"({self.get_unit_display()})")
        if self.optional_flag:
            parts.append("(optional)")
        return " ".join(parts)

    @property
    def target_label(self) -> str:
        if self.category_id:
            reqs = []
            if self.requires_bottled_in_bond:
                reqs.append("BiB")
            if self.requires_barrel_proof:
                reqs.append("barrel proof")
            if self.required_style:
                reqs.append(self.required_style)
            name = self.category.name
            return f"{name} ({', '.join(reqs)})" if reqs else name
        if self.product_id:
            return self.product.name
        if self.pantry_item_id:
            return self.pantry_item.name
        return "?"
