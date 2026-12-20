"""Inventory models.

Product = what a spirit *is* (Booker's). Bottle = the physical one on the shelf,
with its own proof, barrel, fill level and status. Everything a household owns
hangs off Household; records carry `added_by`.
"""

import uuid
from decimal import ROUND_HALF_UP, Decimal

from django.conf import settings
from django.contrib.postgres.fields import ArrayField
from django.core.validators import MaxValueValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q
from django.db.models.functions import Lower
from django.utils import timezone

from core.models import TimeStampedModel
from core.text import normalize_name

from .fill import fill_label
from .storage import HouseholdPhotoStorage

ML_PER_OZ = Decimal("29.5735")
PROOF_FIELD = {"max_digits": 5, "decimal_places": 2, "null": True, "blank": True}


class Category(models.Model):
    """A small global tree: Whiskey > Bourbon, Agave > Tequila, Wine, ..."""

    name = models.CharField(max_length=80)
    slug = models.SlugField(max_length=80, unique=True)
    parent = models.ForeignKey(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="children"
    )

    class Meta:
        ordering = ["name"]
        verbose_name_plural = "categories"

    def __str__(self):
        return f"{self.parent.name} › {self.name}" if self.parent_id else self.name

    def ancestors(self):
        node, chain = self.parent, []
        while node is not None:
            chain.append(node)
            node = node.parent
        return chain


class Location(models.Model):
    HOUSEHOLD_LOOKUP = "household"

    household = models.ForeignKey(
        "accounts.Household", on_delete=models.CASCADE, related_name="locations"
    )
    name = models.CharField(max_length=80)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                "household", Lower("name"), name="unique_location_name_per_household"
            ),
        ]

    def __str__(self):
        return self.name


def bottle_photo_path(instance, filename):
    """bottles/<household>/<random>.jpg: no original file names (they can be personal),
    and unguessable URLs. inventory.photos already gives each upload a random name."""
    ext = filename.rsplit(".", 1)[-1].lower() if "." in filename else "jpg"
    stem = filename.rsplit("/", 1)[-1].rsplit(".", 1)[0]
    if len(stem) < 32:  # not one of ours (e.g. set in a shell): replace it
        stem = uuid.uuid4().hex
    return f"bottles/{instance.household_id}/{stem}.{ext}"


class Product(TimeStampedModel):
    """What a bottle is. Household-scoped for now; household=NULL is reserved for a
    future curated global catalog."""

    HOUSEHOLD_LOOKUP = "household"
    HOUSEHOLD_ALLOWS_GLOBAL = True

    household = models.ForeignKey(
        "accounts.Household",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="products",
    )
    name = models.CharField(max_length=200)
    brand = models.CharField(max_length=120, blank=True)
    category = models.ForeignKey(Category, on_delete=models.PROTECT, related_name="products")
    style = models.CharField(max_length=120, blank=True, help_text='e.g. "Single Barrel", "Añejo"')
    age_years = models.PositiveSmallIntegerField(null=True, blank=True)
    default_proof = models.DecimalField(**PROOF_FIELD)
    mashbill = models.CharField(max_length=200, blank=True)
    distillery = models.CharField(max_length=120, blank=True)
    is_bottled_in_bond = models.BooleanField("bottled in bond", default=False)
    is_barrel_proof = models.BooleanField("barrel proof", default=False)

    class Meta:
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(
                fields=["household", "name", "category"],
                name="unique_product_per_household",
                nulls_distinct=False,
            ),
        ]
        indexes = [models.Index(fields=["household", "category"])]

    def __str__(self):
        return self.name


class BottleDeletionError(Exception):
    """Raised when code tries to delete a Bottle. Bottles are kept forever."""


DELETE_REFUSED = (
    "Bottles are never deleted: set status to finished or gifted. "
    "If you really mean it (e.g. fixing a bad import), call delete(allow_delete=True)."
)


class BottleQuerySet(models.QuerySet):
    def delete(self, *, allow_delete=False):
        if not allow_delete:
            raise BottleDeletionError(DELETE_REFUSED)
        return super().delete()


def new_app_key() -> str:
    """Import key for a row made in the app (not imported): random, so it can't collide
    with another row's key after an export is restored into a different database."""
    return f"app:{uuid.uuid4().hex}"


class Bottle(TimeStampedModel):
    """A physical bottle. Finished and gifted bottles are kept, never deleted."""

    HOUSEHOLD_LOOKUP = "household"
    # Never deleted: views refuse DeleteView, the admin offers no delete, and
    # delete() / queryset .delete() raise unless allow_delete=True. Deleting a Household
    # still cascades (Django's collector uses the plain base manager, not this guard).
    NO_DELETE = True

    class Status(models.TextChoices):
        SEALED = "sealed", "Sealed"
        OPEN = "open", "Open"
        FINISHED = "finished", "Finished"
        GIFTED = "gifted", "Gifted"

    household = models.ForeignKey(
        "accounts.Household", on_delete=models.CASCADE, related_name="bottles"
    )
    # RESTRICT, not PROTECT: a product with bottles can't be deleted on its own, but a
    # household deletion (which cascades to both) can remove them together.
    product = models.ForeignKey(Product, on_delete=models.RESTRICT, related_name="bottles")
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    proof = models.DecimalField(**PROOF_FIELD, help_text="Overrides the product's proof.")
    size_ml = models.PositiveIntegerField(default=750)
    remaining_ml = models.PositiveIntegerField(
        blank=True, help_text="Defaults to the bottle size. Drives the fill label."
    )
    remaining_before_finish = models.PositiveIntegerField(
        null=True,
        blank=True,
        editable=False,
        help_text="remaining_ml when the bottle was marked finished, restored if reopened.",
    )
    location = models.ForeignKey(
        Location, on_delete=models.SET_NULL, null=True, blank=True, related_name="bottles"
    )
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.SEALED)
    opened_on = models.DateField(null=True, blank=True)
    purchase_price = models.DecimalField(max_digits=8, decimal_places=2, null=True, blank=True)
    purchased_on = models.DateField(null=True, blank=True)
    photo = models.ImageField(
        upload_to=bottle_photo_path, storage=HouseholdPhotoStorage(), blank=True
    )
    photo_thumb = models.ImageField(
        upload_to=bottle_photo_path, storage=HouseholdPhotoStorage(), blank=True, editable=False
    )
    sipping_only = models.BooleanField(
        default=False, help_text="Too good to mix. Store picks default to on."
    )
    needs_review = models.BooleanField(default=False)
    review_note = models.CharField(max_length=255, blank=True)
    import_key = models.CharField(
        max_length=64,
        blank=True,
        editable=False,
        help_text="Stable key: from the CSV import, or app:<random> for a bottle made in the "
        "app. The CSV export writes it as the ID, so an export re-imports as a no-op.",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["product__name", "id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(remaining_ml__lte=models.F("size_ml")),
                name="bottle_remaining_lte_size",
            ),
            models.UniqueConstraint(
                fields=["household", "import_key"],
                condition=~Q(import_key=""),
                name="unique_bottle_import_key",
            ),
        ]
        indexes = [
            models.Index(fields=["household", "status"]),
            models.Index(fields=["household", "needs_review"]),
        ]

    def __str__(self):
        bits = [self.product.name]
        if self.size_ml != 750:
            bits.append(f"{self.size_ml} ml")
        if self.is_pick and self.pick_details.pick_name:
            bits.append(self.pick_details.pick_name)
        return " · ".join(bits)

    objects = BottleQuerySet.as_manager()

    def save(self, *args, **kwargs):
        if self.remaining_ml is None:
            self.remaining_ml = self.size_ml
        if not self.import_key:
            self.import_key = new_app_key()
        super().save(*args, **kwargs)

    def delete(self, *args, allow_delete=False, **kwargs):
        if not allow_delete:
            raise BottleDeletionError(DELETE_REFUSED)
        return super().delete(*args, **kwargs)

    @property
    def category(self):
        return self.product.category

    @property
    def effective_proof(self):
        return self.proof if self.proof is not None else self.product.default_proof

    @property
    def fill_label(self) -> str:
        return fill_label(self.status, self.remaining_ml or 0, self.size_ml)

    @property
    def thumb_url(self) -> str:
        """The list thumbnail, or the full photo for one saved before thumbnails existed."""
        if self.photo_thumb:
            return self.photo_thumb.url
        return self.photo.url if self.photo else ""

    @property
    def fill_percent(self) -> int:
        """remaining_ml as a whole percentage of size_ml, for the fill meter."""
        return round(100 * (self.remaining_ml or 0) / self.size_ml) if self.size_ml else 0

    @property
    def is_pick(self) -> bool:
        return hasattr(self, "pick_details")

    def record_pour(self, amount_oz, user=None, poured_at=None) -> "Pour":
        """Log a pour and decrement remaining_ml (never below 0).

        Opens a sealed bottle. Not wired to any UI in Phase 0. Note: saving a Pour
        directly (e.g. in the admin) does NOT decrement; this method does.
        """
        amount = Decimal(str(amount_oz))
        if amount <= 0:
            raise ValueError("amount_oz must be positive")
        ml = int((amount * ML_PER_OZ).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        with transaction.atomic():
            locked = Bottle.objects.select_for_update().get(pk=self.pk)
            locked.remaining_ml = max(0, locked.remaining_ml - ml)
            if locked.status == Bottle.Status.SEALED:
                locked.status = Bottle.Status.OPEN
            if locked.status == Bottle.Status.OPEN and locked.opened_on is None:
                locked.opened_on = timezone.localdate()
            locked.save(update_fields=["remaining_ml", "status", "opened_on", "updated_at"])
            pour = Pour.objects.create(
                bottle=locked,
                user=user,
                amount_oz=amount,
                poured_at=poured_at or timezone.now(),
            )
        self.remaining_ml = locked.remaining_ml
        self.status = locked.status
        self.opened_on = locked.opened_on
        return pour


class PickDetails(models.Model):
    """Store-pick / single-barrel selection details. Absent for standard releases."""

    HOUSEHOLD_LOOKUP = "bottle__household"

    bottle = models.OneToOneField(Bottle, on_delete=models.CASCADE, related_name="pick_details")
    store = models.CharField(max_length=120, blank=True)
    pick_name = models.CharField(max_length=120, blank=True, help_text='e.g. "Southport ABC 2025"')
    barrel_no = models.CharField("barrel no.", max_length=40, blank=True)
    warehouse = models.CharField(max_length=40, blank=True)
    rick = models.CharField(max_length=40, blank=True)
    bottled_on = models.DateField(null=True, blank=True)

    class Meta:
        verbose_name = "pick details"
        verbose_name_plural = "pick details"

    def __str__(self):
        return self.pick_name or self.store or f"Pick for {self.bottle}"

    def save(self, *args, **kwargs):
        creating = self._state.adding
        super().save(*args, **kwargs)
        if creating:
            # Store picks are sipping-only by default (can be switched off later).
            Bottle.objects.filter(pk=self.bottle_id).update(sipping_only=True)
            self.bottle.sipping_only = True


class Tasting(models.Model):
    """Tasting notes. Rating is an integer on a 0–100 scale."""

    HOUSEHOLD_LOOKUP = "bottle__household"

    bottle = models.ForeignKey(Bottle, on_delete=models.CASCADE, related_name="tastings")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    tasted_on = models.DateField(default=timezone.localdate)
    nose = models.TextField(blank=True)
    palate = models.TextField(blank=True)
    finish = models.TextField(blank=True)
    rating = models.PositiveSmallIntegerField(
        null=True,
        blank=True,
        validators=[MinValueValidator(0), MaxValueValidator(100)],
        help_text="0–100",
    )
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["-tasted_on", "-id"]
        constraints = [
            models.CheckConstraint(
                condition=Q(rating__isnull=True) | Q(rating__gte=0, rating__lte=100),
                name="tasting_rating_0_100",
            ),
        ]

    def __str__(self):
        return f"{self.bottle.product.name} on {self.tasted_on}"


class Pour(models.Model):
    """A logged pour. Use Bottle.record_pour() to log one and decrement the bottle."""

    HOUSEHOLD_LOOKUP = "bottle__household"

    bottle = models.ForeignKey(Bottle, on_delete=models.CASCADE, related_name="pours")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    poured_at = models.DateTimeField(default=timezone.now)
    amount_oz = models.DecimalField(
        max_digits=4, decimal_places=2, validators=[MinValueValidator(Decimal("0.01"))]
    )

    class Meta:
        ordering = ["-poured_at"]

    def __str__(self):
        return f"{self.amount_oz} oz of {self.bottle.product.name}"


class PantryItemQuerySet(models.QuerySet):
    def named(self, normalized_names):
        """Items whose name or any alias normalizes to one of `normalized_names`."""
        names = list(normalized_names)
        return self.filter(Q(normalized_name__in=names) | Q(normalized_aliases__overlap=names))


class PantryItem(TimeStampedModel):
    """Mixers, bitters, syrups, botanicals, citrus. Not tracked per unit."""

    HOUSEHOLD_LOOKUP = "household"

    objects = PantryItemQuerySet.as_manager()

    class Kind(models.TextChoices):
        MIXER = "mixer", "Mixer"
        BITTERS = "bitters", "Bitters"
        SYRUP = "syrup", "Syrup"
        BOTANICAL = "botanical", "Botanical"
        CITRUS = "citrus", "Citrus"
        OTHER = "other", "Other"

    household = models.ForeignKey(
        "accounts.Household", on_delete=models.CASCADE, related_name="pantry_items"
    )
    added_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="+",
    )
    name = models.CharField(max_length=200)
    normalized_name = models.CharField(max_length=200, editable=False)
    aliases = ArrayField(
        models.CharField(max_length=200),
        default=list,
        blank=True,
        help_text="Other names it goes by, so recipes and imports find it.",
    )
    normalized_aliases = ArrayField(
        models.CharField(max_length=200), default=list, blank=True, editable=False
    )
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.OTHER)
    in_stock = models.BooleanField(
        default=True, help_text="Untick when it runs out; recipes then treat it as missing."
    )
    quantity = models.CharField(max_length=60, blank=True, help_text='Free text, e.g. "2 × 1.5 oz"')
    location = models.ForeignKey(
        Location, on_delete=models.SET_NULL, null=True, blank=True, related_name="pantry_items"
    )
    house_recipe = models.ForeignKey(
        "recipes.Recipe",
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="pantry_items",
        help_text="For house-made items: the recipe that makes it.",
    )
    needs_review = models.BooleanField(default=False)
    review_note = models.CharField(max_length=255, blank=True)
    import_key = models.CharField(max_length=64, blank=True, editable=False)
    notes = models.TextField(blank=True)

    class Meta:
        ordering = ["kind", "name"]
        constraints = [
            models.UniqueConstraint(
                fields=["household", "normalized_name"], name="unique_pantry_item_name"
            ),
            models.UniqueConstraint(
                fields=["household", "import_key"],
                condition=~Q(import_key=""),
                name="unique_pantry_import_key",
            ),
        ]
        indexes = [models.Index(fields=["household", "kind"])]

    def __str__(self):
        return self.name

    def save(self, *args, **kwargs):
        self.normalized_name = normalize_name(self.name)
        if not self.import_key:
            self.import_key = new_app_key()
        self.aliases, self.normalized_aliases = clean_aliases(self.aliases, self.normalized_name)
        update_fields = kwargs.get("update_fields")
        if update_fields is not None and {"name", "aliases"} & set(update_fields):
            kwargs["update_fields"] = {*update_fields, "normalized_name", "normalized_aliases"}
        super().save(*args, **kwargs)


def clean_aliases(aliases, normalized_name=""):
    """Trim, drop blanks, duplicates and the item's own name. Returns (aliases, normalized)."""
    kept, seen = [], {normalized_name}
    for alias in aliases or []:
        alias = " ".join(str(alias).split())
        norm = normalize_name(alias)
        if norm and norm not in seen:
            seen.add(norm)
            kept.append(alias)
    return kept, [normalize_name(a) for a in kept]
