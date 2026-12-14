"""Bottle list search, filters and sort. Every value lives in the URL query string,
so filtered views can be bookmarked and Back works."""

from django import forms
from django.db.models import CharField, F, Func, Q, Value
from django.db.models.functions import Coalesce, Lower

from core.scoping import scope_queryset
from core.text import normalize_name

from .models import Bottle, Category, Location, PantryItem

ACTIVE = ""  # default: sealed + open
NO_LOCATION = "none"
STATUS_CHOICES = [
    (ACTIVE, "On the shelf"),
    (Bottle.Status.SEALED, "Sealed"),
    (Bottle.Status.OPEN, "Open"),
    (Bottle.Status.FINISHED, "Finished"),
    (Bottle.Status.GIFTED, "Gifted"),
    ("all", "All, including finished"),
]
ON_THE_SHELF = [Bottle.Status.SEALED, Bottle.Status.OPEN]

SORTS = {
    "name": ("Name", [Lower("product__name").asc(), "id"]),
    "proof_desc": (
        "Proof, high to low",
        [F("_proof").desc(nulls_last=True), Lower("product__name")],
    ),
    "proof": ("Proof, low to high", [F("_proof").asc(nulls_last=True), Lower("product__name")]),
    "category": ("Category", [Lower("product__category__name"), Lower("product__name")]),
}
DEFAULT_SORT = "name"


def category_options(categories):
    """(id, label) pairs in tree order, children indented under their parent."""
    by_parent = {}
    for c in categories:
        by_parent.setdefault(c.parent_id, []).append(c)
    options = []

    def walk(parent_id, depth):
        for c in sorted(by_parent.get(parent_id, []), key=lambda c: c.name.lower()):
            options.append((str(c.pk), " " * depth + c.name))
            walk(c.pk, depth + 1)

    walk(None, 0)
    return options


def descendant_ids(category_id, categories) -> set[int]:
    ids, frontier = {category_id}, [category_id]
    while frontier:
        parent = frontier.pop()
        for c in categories:
            if c.parent_id == parent and c.pk not in ids:
                ids.add(c.pk)
                frontier.append(c.pk)
    return ids


class BottleFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search")
    category = forms.ChoiceField(required=False)
    location = forms.ChoiceField(required=False)
    status = forms.ChoiceField(required=False, choices=STATUS_CHOICES)
    sipping = forms.BooleanField(required=False, label="Sipping only")
    review = forms.BooleanField(required=False, label="Needs review")
    sort = forms.ChoiceField(
        required=False, choices=[(k, label) for k, (label, _) in SORTS.items()]
    )

    def __init__(self, data, *, user):
        super().__init__(data)
        self.user = user
        all_categories = list(Category.objects.all())
        # Only offer categories the user's bottles use, plus their ancestors.
        used = set(
            scope_queryset(Bottle.objects.all(), user).values_list(
                "product__category_id", flat=True
            )
        )
        keep = set()
        by_id = {c.pk: c for c in all_categories}
        for cid in used:
            node = by_id.get(cid)
            while node is not None and node.pk not in keep:
                keep.add(node.pk)
                node = by_id.get(node.parent_id)
        self.categories = all_categories
        offered = [c for c in all_categories if c.pk in keep]
        self.fields["category"].choices = [("", "All categories"), *category_options(offered)]
        locations = scope_queryset(Location.objects.all(), user).order_by(Lower("name"))
        self.fields["location"].choices = [
            ("", "All locations"),
            *((str(loc.pk), loc.name) for loc in locations),
            (NO_LOCATION, "No location"),
        ]

    @property
    def active_count(self) -> int:
        """How many filters (not search or sort) differ from the defaults."""
        if not self.is_bound or not self.is_valid():
            return 0
        d = self.cleaned_data
        return sum(bool(d.get(k)) for k in ("category", "location", "status", "sipping", "review"))

    def filter(self, qs):
        # Invalid values (e.g. another household's location id) are ignored, not 500s.
        d = self.cleaned_data if self.is_valid() else {}
        if q := (d.get("q") or "").strip():
            for term in q.split():
                qs = qs.filter(Q(product__name__icontains=term) | Q(product__brand__icontains=term))
        if d.get("category"):
            qs = qs.filter(
                product__category_id__in=descendant_ids(int(d["category"]), self.categories)
            )
        if d.get("location") == NO_LOCATION:
            qs = qs.filter(location__isnull=True)
        elif d.get("location"):
            qs = qs.filter(location_id=int(d["location"]))
        status = d.get("status", ACTIVE)
        if status == ACTIVE:
            qs = qs.filter(status__in=ON_THE_SHELF)
        elif status != "all":
            qs = qs.filter(status=status)
        if d.get("sipping"):
            qs = qs.filter(sipping_only=True)
        if d.get("review"):
            qs = qs.filter(needs_review=True)
        sort = d.get("sort") or DEFAULT_SORT
        qs = qs.annotate(_proof=Coalesce("proof", "product__default_proof"))
        return qs.order_by(*SORTS[sort][1])


# ---------------------------------------------------------------- pantry (#9)

STOCK_CHOICES = [("", "In and out of stock"), ("in", "In stock"), ("out", "Out of stock")]


class PantryFilterForm(forms.Form):
    q = forms.CharField(required=False, label="Search")
    kind = forms.ChoiceField(required=False, choices=[("", "All kinds"), *PantryItem.Kind.choices])
    stock = forms.ChoiceField(required=False, choices=STOCK_CHOICES)

    def filter(self, qs):
        d = self.cleaned_data if self.is_valid() else {}
        if q := (d.get("q") or "").strip():
            # Aliases are searched too, so "seltzer" finds an item called "Soda water".
            qs = qs.annotate(
                _aliases=Func(
                    F("normalized_aliases"),
                    Value(" "),
                    function="array_to_string",
                    output_field=CharField(),
                )
            )
            for term in q.split():
                alias_term = normalize_name(term) or term
                qs = qs.filter(Q(name__icontains=term) | Q(_aliases__icontains=alias_term))
        if d.get("kind"):
            qs = qs.filter(kind=d["kind"])
        if d.get("stock"):
            qs = qs.filter(in_stock=d["stock"] == "in")
        return qs.order_by("kind", Lower("name"), "pk")
