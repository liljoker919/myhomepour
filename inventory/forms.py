"""Bottle add/edit forms (#6): the bottle itself, an optional inline new Product, and
optional store-pick details."""

from decimal import Decimal

from django import forms
from django.core.files.storage import default_storage
from django.core.files.uploadedfile import UploadedFile
from django.db import transaction
from django.forms.models import construct_instance
from django.utils import timezone

from core.forms import HouseholdScopedFormMixin
from core.text import normalize_name

from . import photos, rules
from .filters import category_options
from .models import (
    Bottle,
    Category,
    Location,
    PantryItem,
    PickDetails,
    Product,
    Tasting,
    clean_aliases,
)

MIN_PROOF, MAX_PROOF = Decimal("1"), Decimal("200")
MIN_SIZE_ML, MAX_SIZE_ML = 50, 4500
COMMON_SIZES_ML = [50, 200, 375, 700, 750, 1000, 1750]


def validate_proof(value):
    if value is not None and not (MIN_PROOF <= value <= MAX_PROOF):
        raise forms.ValidationError(
            "Proof must be between 1 and 200 (proof is twice the ABV: 45% ABV = 90 proof)."
        )


def validate_not_future(value):
    if value and value > timezone.localdate():
        raise forms.ValidationError("That date is in the future.")


DATE_WIDGET = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")


class PhotoInput(forms.ClearableFileInput):
    """File input that offers the camera or photo library on phones, and shows the
    current thumbnail with a "Remove photo" box."""

    template_name = "inventory/widgets/photo_input.html"
    clear_checkbox_label = "Remove photo"

    def __init__(self, attrs=None):
        super().__init__({"accept": "image/*", **(attrs or {})})


def _delete_files(names):
    for name in names:
        default_storage.delete(name)


class BottlePhotoMixin:
    """Photo upload for a Bottle ModelForm (#11), shared by the app form and the admin.

    clean_photo() re-encodes the upload with inventory.photos (rotation, no metadata,
    size cap, thumbnail). Call apply_photo(bottle) before saving; replaced or removed
    files are deleted from storage once the transaction commits.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._processed = None
        self._clear = False
        self._old_files = [f.name for f in (self.instance.photo, self.instance.photo_thumb) if f]
        if "photo" not in self.fields:
            return
        field = self.fields["photo"]
        field.widget = PhotoInput()
        field.help_text = (
            f"Take one or pick from your library. JPEG, PNG or WebP, up to "
            f"{photos.MAX_UPLOAD_MB} MB. Location data is removed."
        )
        field.error_messages["invalid_image"] = photos.UNREADABLE

    def clean_photo(self):
        value = self.cleaned_data.get("photo")
        if value is False:  # "Remove photo" ticked
            self._clear = True
        elif isinstance(value, UploadedFile):
            try:
                self._processed = photos.process_photo(value)
            except photos.PhotoError as exc:
                raise forms.ValidationError(str(exc)) from exc
        return value

    def apply_photo(self, bottle):
        if self._processed:
            bottle.photo.save(self._processed.full.name, self._processed.full, save=False)
            bottle.photo_thumb.save(self._processed.thumb.name, self._processed.thumb, save=False)
        elif self._clear:
            bottle.photo = ""
            bottle.photo_thumb = ""
        else:
            return
        old = list(self._old_files)
        if old:
            transaction.on_commit(lambda: _delete_files(old))


class BottleForm(BottlePhotoMixin, HouseholdScopedFormMixin, forms.ModelForm):
    """The physical bottle. Product comes from the picker (a hidden id), or is created
    inline from NewProductForm. remaining_ml is not edited here (that's #7); it is kept
    consistent with size and status instead."""

    class Meta:
        model = Bottle
        fields = [
            "product",
            "proof",
            "size_ml",
            "location",
            "status",
            "opened_on",
            "purchase_price",
            "purchased_on",
            "sipping_only",
            "notes",
            "photo",
            "needs_review",
            "review_note",
        ]
        widgets = {
            "product": forms.HiddenInput,
            "opened_on": DATE_WIDGET,
            "purchased_on": DATE_WIDGET,
            "notes": forms.Textarea(attrs={"rows": 3}),
            "proof": forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}),
            "size_ml": forms.NumberInput(attrs={"list": "common-sizes", "inputmode": "numeric"}),
            "purchase_price": forms.NumberInput(attrs={"step": "0.01", "inputmode": "decimal"}),
        }
        labels = {"size_ml": "Size (ml)", "proof": "Proof (this bottle)"}
        help_texts = {
            "proof": "Leave blank to use the product's proof. Store picks: the barrel's proof.",
            "sipping_only": "Too good to mix.",
        }

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["product"].error_messages["required"] = "Choose a product or create one."
        self.fields["location"].empty_label = "No location"
        self.fields["proof"].validators.append(validate_proof)
        self.fields["opened_on"].validators.append(validate_not_future)
        self.fields["purchased_on"].validators.append(validate_not_future)
        if not self.instance.pk:  # review flags are for fixing existing (imported) bottles
            del self.fields["needs_review"]
            del self.fields["review_note"]
        self._original = rules.snapshot(self.instance)

    def clean_size_ml(self):
        size = self.cleaned_data["size_ml"]
        if not (MIN_SIZE_ML <= size <= MAX_SIZE_ML):
            raise forms.ValidationError(
                f"Size must be between {MIN_SIZE_ML} and {MAX_SIZE_ML:,} ml "
                "(750 is a standard bottle, 1750 a handle)."
            )
        return size

    def clean(self):
        cleaned = super().clean()
        status = cleaned.get("status")
        if error := rules.status_change_error(self._original, status):
            self.add_error("status", error)
        elif status == Bottle.Status.SEALED and cleaned.get("opened_on"):
            self.add_error("opened_on", "A sealed bottle can't have an opened date.")
        return cleaned

    def apply_fill_rules(self, bottle):
        """Keep remaining_ml consistent with size and status (shared with #7's quick
        controls via inventory.rules). Returns notes for the user."""
        return rules.apply_fill_rules(bottle, self._original)


def validate_age(value):
    if value is not None and not (1 <= value <= 100):
        raise forms.ValidationError(
            "Age must be between 1 and 100 years. Leave it blank if none is stated."
        )


class ProductFormBase(forms.ModelForm):
    """Shared by the inline new-product fields (#6) and the product edit page (#30).
    Only product-level facts: barrel-specific ones (pick proof, barrel number) stay on
    the Bottle / PickDetails."""

    class Meta:
        model = Product
        fields = []
        labels = {"default_proof": "Usual proof", "age_years": "Age (years)"}
        widgets = {
            "default_proof": forms.NumberInput(attrs={"step": "0.1", "inputmode": "decimal"}),
            "age_years": forms.NumberInput(attrs={"inputmode": "numeric"}),
        }

    def __init__(self, *args, household_id, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.household_id = household_id
        self.fields["category"] = forms.TypedChoiceField(
            choices=[("", "Choose a category"), *category_options(list(Category.objects.all()))],
            coerce=int,
            initial=self.instance.category_id if self.instance.pk else None,
        )
        self.fields["default_proof"].validators.append(validate_proof)
        if "age_years" in self.fields:
            self.fields["age_years"].validators.append(validate_age)

    def clean_category(self):
        return Category.objects.get(pk=self.cleaned_data["category"])

    def clean_name(self):
        return " ".join(self.cleaned_data["name"].split())

    def duplicate_message(self, name, category):
        return f'You already have "{name}" in {category.name}.'

    def clean(self):
        cleaned = super().clean()
        name, category = cleaned.get("name"), cleaned.get("category")
        if name and category:
            exists = (
                Product.objects.filter(
                    household_id=self.household_id, name__iexact=name, category=category
                )
                .exclude(pk=self.instance.pk)
                .exists()
            )
            if exists:
                self.add_error("name", self.duplicate_message(name, category))
        return cleaned

    def _post_clean(self):
        # The household isn't a form field; set it before model validation runs.
        self.instance.household_id = self.household_id
        super()._post_clean()


class NewProductForm(ProductFormBase):
    """Inline 'create a new product' fields, shown when the search finds nothing."""

    class Meta(ProductFormBase.Meta):
        fields = [
            "name",
            "category",
            "style",
            "brand",
            "default_proof",
            "age_years",
            "is_bottled_in_bond",
            "is_barrel_proof",
        ]

    def duplicate_message(self, name, category):
        return f'You already have "{name}" in {category.name}: search and pick it instead.'


class ProductForm(ProductFormBase):
    """Edit a product (#30). Changes apply to every bottle of it."""

    class Meta(ProductFormBase.Meta):
        fields = [
            "name",
            "category",
            "style",
            "brand",
            "distillery",
            "age_years",
            "default_proof",
            "mashbill",
            "is_bottled_in_bond",
            "is_barrel_proof",
        ]
        help_texts = {
            "default_proof": "The usual proof. A specific bottle's proof (a barrel-proof pick, "
            "say) goes on that bottle.",
            "mashbill": 'e.g. "75% corn, 13% rye, 12% malted barley"',
        }

    def __init__(self, *args, instance, **kwargs):
        # Duplicate checks run within the product's own household.
        super().__init__(*args, instance=instance, household_id=instance.household_id, **kwargs)


class PickDetailsForm(forms.ModelForm):
    """Optional store-pick section. Checking 'This is a store pick' creates PickDetails
    (which marks the bottle sipping-only by default); unchecking removes them."""

    is_pick = forms.BooleanField(required=False, label="This is a store pick")

    class Meta:
        model = PickDetails
        fields = ["store", "pick_name", "barrel_no", "warehouse", "rick", "bottled_on"]
        widgets = {"bottled_on": DATE_WIDGET}

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["is_pick"].initial = bool(self.instance.pk)
        self.fields["bottled_on"].validators.append(validate_not_future)

    @property
    def wants_pick(self) -> bool:
        return bool(self.is_valid() and self.cleaned_data.get("is_pick"))

    def _post_clean(self):
        # Copy the data onto the instance, but skip model validation: the bottle FK is
        # attached on save (the bottle may not exist yet).
        self.instance = construct_instance(self, self.instance, self._meta.fields)


class TastingForm(forms.ModelForm):
    """Notes on one tasting (#8). Several per bottle, so an open bottle's change shows."""

    class Meta:
        model = Tasting
        fields = ["tasted_on", "rating", "nose", "palate", "finish", "notes"]
        widgets = {
            "tasted_on": DATE_WIDGET,
            "rating": forms.NumberInput(attrs={"min": 0, "max": 100, "inputmode": "numeric"}),
            "nose": forms.Textarea(attrs={"rows": 2}),
            "palate": forms.Textarea(attrs={"rows": 2}),
            "finish": forms.Textarea(attrs={"rows": 2}),
            "notes": forms.Textarea(attrs={"rows": 3}),
        }
        labels = {"tasted_on": "Tasted on", "rating": "Rating"}
        help_texts = {"rating": "0–100. Leave blank to skip."}

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["tasted_on"].validators.append(validate_not_future)
        rating_error = "Rating must be a whole number from 0 to 100."
        self.fields["rating"] = forms.IntegerField(
            label="Rating",
            required=False,
            min_value=0,
            max_value=100,
            help_text=self.fields["rating"].help_text,
            widget=self.fields["rating"].widget,
            error_messages={k: rating_error for k in ("min_value", "max_value", "invalid")},
        )

    def clean(self):
        cleaned = super().clean()
        has_text = any(
            (cleaned.get(f) or "").strip() for f in ("nose", "palate", "finish", "notes")
        )
        if cleaned.get("rating") is None and not has_text and not self.errors:
            raise forms.ValidationError("Add a rating or at least one note.")
        return cleaned


class PantryItemForm(HouseholdScopedFormMixin, forms.ModelForm):
    """Add or edit a pantry item (#9). Aliases are typed as a comma-separated list."""

    aliases = forms.CharField(
        required=False,
        label="Also known as",
        help_text='Other names, separated by commas, e.g. "club soda, seltzer". '
        "Recipes and imports match these as well as the name.",
    )

    class Meta:
        model = PantryItem
        fields = [
            "name",
            "kind",
            "in_stock",
            "quantity",
            "location",
            "aliases",
            "notes",
            "needs_review",
            "review_note",
        ]
        widgets = {"notes": forms.Textarea(attrs={"rows": 3})}
        labels = {"in_stock": "In stock", "needs_review": "Needs review"}

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["location"].empty_label = "No location"
        if self.instance.pk:
            self.initial["aliases"] = ", ".join(self.instance.aliases)
        else:  # review flags are for fixing imported rows
            del self.fields["needs_review"]
            del self.fields["review_note"]

    def clean_aliases(self):
        raw = self.cleaned_data.get("aliases") or ""
        aliases = [a.strip() for a in raw.split(",") if a.strip()]
        if too_long := [a for a in aliases if len(a) > 200]:
            raise forms.ValidationError(f'"{too_long[0][:40]}…" is too long (200 characters max).')
        return aliases

    def clean(self):
        cleaned = super().clean()
        name = cleaned.get("name")
        if not name:
            return cleaned
        norm_name = normalize_name(name)
        aliases, norm_aliases = clean_aliases(cleaned.get("aliases"), norm_name)
        cleaned["aliases"] = aliases
        others = PantryItem.objects.filter(household_id=self.household_id).exclude(
            pk=self.instance.pk
        )
        if clash := others.named([norm_name]).first():
            self.add_error("name", f'"{name}" is already the name or an alias of {clash.name}.')
        for alias, norm in zip(aliases, norm_aliases, strict=True):
            if clash := others.named([norm]).first():
                self.add_error(
                    "aliases", f'"{alias}" is already the name or an alias of {clash.name}.'
                )
        return cleaned

    def _post_clean(self):
        self.instance.household_id = self.household_id
        super()._post_clean()


# ---------------------------------------------------------------- locations (#10)


class LocationForm(HouseholdScopedFormMixin, forms.ModelForm):
    class Meta:
        model = Location
        fields = ["name"]
        help_texts = {"name": 'Where things live, e.g. "Bar cart" or "Bourbon shelf".'}

    def __init__(self, *args, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)

    def clean_name(self):
        name = " ".join(self.cleaned_data["name"].split())
        taken = Location.objects.filter(household_id=self.household_id, name__iexact=name)
        if taken.exclude(pk=self.instance.pk).exists():
            raise forms.ValidationError(f'There\'s already a location called "{name}".')
        return name

    def _post_clean(self):
        self.instance.household_id = self.household_id
        super()._post_clean()


class LocationDeleteForm(forms.Form):
    """Where a deleted location's bottles and pantry items go: another location in the
    same household, or none. Bottles are moved, never deleted."""

    move_to = forms.ModelChoiceField(
        queryset=Location.objects.none(),
        required=False,
        empty_label="No location",
        label="Move its bottles and pantry items to",
    )

    def __init__(self, *args, location, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["move_to"].queryset = Location.objects.filter(
            household_id=location.household_id
        ).exclude(pk=location.pk)


class BottleMoveForm(forms.Form):
    """Bulk move (#10): the chosen bottles all go to one location (or none).

    `bottles` and `to_location` are limited to what the user may write; a bottle can
    only move to a location in its own household.
    """

    bottles = forms.ModelMultipleChoiceField(
        queryset=Bottle.objects.none(),
        error_messages={"required": "Tick at least one bottle to move."},
    )
    to_location = forms.ModelChoiceField(
        queryset=Location.objects.none(),
        required=False,
        empty_label="No location",
        label="Move to",
    )

    def __init__(self, *args, bottles, locations, **kwargs):
        kwargs.setdefault("label_suffix", "")
        super().__init__(*args, **kwargs)
        self.fields["bottles"].queryset = bottles
        self.fields["to_location"].queryset = locations

    def clean(self):
        cleaned = super().clean()
        bottles, dest = cleaned.get("bottles"), cleaned.get("to_location")
        if bottles and dest:
            elsewhere = [b for b in bottles if b.household_id != dest.household_id]
            if elsewhere:
                names = ", ".join(str(b.product) for b in elsewhere[:3])
                raise forms.ValidationError(
                    f"{dest.name} is in another household than {names}"
                    f"{' and others' if len(elsewhere) > 3 else ''}: "
                    "a bottle can only move to a location in its own household."
                )
        return cleaned
