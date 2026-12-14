"""Bottle add/edit forms (#6): the bottle itself, an optional inline new Product, and
optional store-pick details."""

from decimal import Decimal

from django import forms
from django.forms.models import construct_instance
from django.utils import timezone

from core.forms import HouseholdScopedFormMixin

from .filters import category_options
from .models import Bottle, Category, PickDetails, Product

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


class BottleForm(HouseholdScopedFormMixin, forms.ModelForm):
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
        self._original = (
            {"status": self.instance.status, "size_ml": self.instance.size_ml}
            if self.instance.pk
            else None
        )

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
        if cleaned.get("status") == Bottle.Status.SEALED and cleaned.get("opened_on"):
            self.add_error("opened_on", "A sealed bottle can't have an opened date.")
        return cleaned

    def apply_fill_rules(self, bottle):
        """Keep remaining_ml consistent with size and status (no fill editing here)."""
        size = bottle.size_ml
        if self._original is None or bottle.status == Bottle.Status.SEALED:
            bottle.remaining_ml = size  # new bottles start full; sealed means full
        elif bottle.status == Bottle.Status.FINISHED:
            bottle.remaining_ml = 0
        else:
            bottle.remaining_ml = min(bottle.remaining_ml, size)
        was_sealed = self._original is None or self._original["status"] == Bottle.Status.SEALED
        if bottle.status == Bottle.Status.OPEN and was_sealed and not bottle.opened_on:
            bottle.opened_on = timezone.localdate()
        return bottle


class NewProductForm(forms.ModelForm):
    """Inline 'create a new product' fields, shown when the search finds nothing.
    Only product-level facts: barrel-specific ones stay on the Bottle / PickDetails."""

    class Meta:
        model = Product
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
        )
        self.fields["default_proof"].validators.append(validate_proof)

    def clean_category(self):
        return Category.objects.get(pk=self.cleaned_data["category"])

    def clean(self):
        cleaned = super().clean()
        name, category = cleaned.get("name"), cleaned.get("category")
        if name and category:
            exists = Product.objects.filter(
                household_id=self.household_id, name__iexact=name.strip(), category=category
            ).exists()
            if exists:
                self.add_error(
                    "name",
                    f'You already have "{name}" in {category.name}: search and pick it instead.',
                )
        return cleaned

    def _post_clean(self):
        # The household isn't a form field; set it before model validation runs.
        self.instance.household_id = self.household_id
        super()._post_clean()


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
