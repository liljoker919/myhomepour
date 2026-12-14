"""Import a home-bar inventory CSV into Bottles and PantryItems.

Expected columns (case-insensitive): Bottle, Category, Style, Proof, Qty, Location,
Notes, and optionally ID. See inventory/importers/parsing.py for the parsing rules.

Idempotent: each Bottle unit gets a stable import key (ID + unit index, or a
normalized content hash + unit index when the CSV has no ID). Rows whose key
already exists are skipped. An ID that is already a complete key (as written by
the CSV export, #13) is used verbatim, so an export re-imports as a no-op.
--dry-run runs everything in a transaction and rolls it back, so it reports
exactly what a real run would create.
"""

import csv
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path

from django.db import transaction
from django.utils.text import slugify

from accounts.models import Household
from core.text import normalize_name
from inventory.models import Bottle, Category, Location, PantryItem, PickDetails, Product

from . import parsing as p

REQUIRED_COLUMNS = {"bottle", "category"}


class InventoryImportError(Exception):
    """Raised for problems that stop the whole import (bad file, unknown household)."""


@dataclass
class RowNote:
    row: int
    name: str
    message: str

    def __str__(self):
        return f"row {self.row}: {self.name} — {self.message}"


@dataclass
class ImportReport:
    dry_run: bool = False
    household: str = ""
    rows_read: int = 0
    bottles_created: int = 0
    bottles_skipped: int = 0
    pantry_created: int = 0
    pantry_matched: int = 0
    pantry_skipped: int = 0
    products_created: int = 0
    locations_created: int = 0
    categories_created: list[str] = field(default_factory=list)
    picks_created: int = 0
    actions: list[str] = field(default_factory=list)
    needs_review: list[RowNote] = field(default_factory=list)
    picks: list[RowNote] = field(default_factory=list)
    possible_picks: list[RowNote] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def summary_lines(self) -> list[str]:
        head = "DRY RUN — nothing was written" if self.dry_run else "Import complete"
        lines = [
            f"{head} (household: {self.household}, {self.rows_read} rows read)",
            f"  Bottles:       {self.bottles_created} created, "
            f"{self.bottles_skipped} skipped (already imported)",
            f"  Pantry items:  {self.pantry_created} created, {self.pantry_matched} matched "
            f"existing, {self.pantry_skipped} skipped (already imported)",
            f"  Products:      {self.products_created} created",
            f"  Locations:     {self.locations_created} created",
            f"  Store picks:   {self.picks_created} created",
        ]
        if self.categories_created:
            lines.append(f"  New categories (top level): {', '.join(self.categories_created)}")
        for title, notes in (
            ("Rows needing review", self.needs_review),
            ("Store picks detected", self.picks),
            (
                "Possible picks (no PickDetails created; add them in the admin if right)",
                self.possible_picks,
            ),
        ):
            lines.append(f"{title} ({len(notes)}):")
            lines.extend(f"  - {n}" for n in notes)
        if self.warnings:
            lines.append(f"Warnings ({len(self.warnings)}):")
            lines.extend(f"  - {w}" for w in self.warnings)
        return lines


class _DryRunRollback(Exception):
    pass


class InventoryImporter:
    def __init__(self, *, household_name: str | None = None, user=None, dry_run: bool = False):
        self.household_name = household_name
        self.user = user
        self.dry_run = dry_run
        self.report = ImportReport(dry_run=dry_run)
        self._categories: dict[str, Category] = {}
        self._locations: dict[str, Location] = {}

    # ------------------------------------------------------------------ entry point

    def run(self, path: str | Path) -> ImportReport:
        rows = self._read(path)
        try:
            with transaction.atomic():
                self.household = self._resolve_household()
                self.report.household = self.household.name
                occurrences: Counter = Counter()
                for row_no, row in rows:
                    self.report.rows_read += 1
                    self._import_row(row_no, row, occurrences)
                if self.dry_run:
                    raise _DryRunRollback
        except _DryRunRollback:
            pass
        return self.report

    # ------------------------------------------------------------------ setup

    def _read(self, path) -> list[tuple[int, dict[str, str]]]:
        path = Path(path)
        if not path.exists():
            raise InventoryImportError(f"File not found: {path}")
        with path.open(newline="", encoding="utf-8-sig") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise InventoryImportError("CSV has no header row")
            columns = {(c or "").strip().lower() for c in reader.fieldnames}
            missing = REQUIRED_COLUMNS - columns
            if missing:
                raise InventoryImportError(
                    f"CSV is missing column(s): {', '.join(sorted(missing))}"
                )
            self.has_id_column = "id" in columns
            if not self.has_id_column:
                self.report.warnings.append(
                    "No ID column: using normalized Bottle+Category+Style hashes as import "
                    "keys. Renaming a bottle or changing its category/style in the sheet will "
                    "import it again. Add an ID column for fully stable keys."
                )
            rows = []
            for i, raw in enumerate(reader, start=2):  # row 1 is the header
                row = {
                    (k or "").strip().lower(): p.unescape_cell((v or "").strip())
                    for k, v in raw.items()
                }
                if not any(row.values()):
                    continue
                rows.append((i, row))
            return rows

    def _resolve_household(self) -> Household:
        if self.household_name:
            household = Household.objects.filter(name__iexact=self.household_name).first()
            if household is None:
                household = Household.objects.create(name=self.household_name)
                self.report.actions.append(f"+ Household: {household.name}")
                if self.user is not None:
                    household.memberships.create(user=self.user, role="owner")
            return household
        households = list(Household.objects.all()[:2])
        if len(households) == 1:
            return households[0]
        if not households:
            raise InventoryImportError(
                "No household exists yet. Pass --household NAME to create one."
            )
        raise InventoryImportError("More than one household exists. Pass --household NAME.")

    # ------------------------------------------------------------------ rows

    def _import_row(self, row_no: int, row: dict[str, str], occurrences: Counter):
        name = row.get("bottle", "")
        category_raw = row.get("category", "")
        style = row.get("style", "")
        notes = row.get("notes", "")
        if not name:
            self.report.warnings.append(f"row {row_no}: no Bottle name, skipped")
            return

        row_id = row.get("id", "") if self.has_id_column else ""
        exact_key = p.full_key(row_id) if row_id else None
        key_base = None
        if exact_key:
            pass  # an exported row: its ID is the complete key (see parsing.full_key)
        elif row_id:
            key_base = p.id_key_base(row_id)
        else:
            sig = (normalize_name(name), normalize_name(category_raw), normalize_name(style))
            occurrences[sig] += 1
            key_base = p.content_key_base(name, category_raw, style, occurrences[sig])
            if self.has_id_column:
                self.report.warnings.append(
                    f"row {row_no}: {name} has no ID; using a content-hash key"
                )

        qty, qty_ok = p.parse_qty(row.get("qty", ""))
        if not qty_ok:
            self.report.warnings.append(
                f'row {row_no}: {name} — unreadable Qty "{row.get("qty")}", assumed 1'
            )

        review = p.review_reason(name, style, notes)

        if p.is_pantry_category(category_raw):
            key = exact_key or p.unit_key(key_base, 1)
            self._import_pantry(row_no, row, key, qty, review)
        else:
            if qty == 0:
                self.report.warnings.append(f"row {row_no}: {name} has Qty 0, skipped")
                return
            if qty is None:
                if qty_ok:
                    self.report.warnings.append(f"row {row_no}: {name} has no Qty, assumed 1")
                qty = 1
            if exact_key:
                if qty != 1:
                    self.report.warnings.append(
                        f"row {row_no}: {name} has the exported ID {exact_key} but Qty {qty}; "
                        "an exported row is one bottle, so imported 1"
                    )
                keys = [exact_key]
            else:
                keys = [p.unit_key(key_base, i) for i in range(1, qty + 1)]
            self._import_bottles(row_no, row, keys, review)

    def _existing_keys(self, model, keys) -> set[str]:
        return set(
            model.objects.filter(household=self.household, import_key__in=keys).values_list(
                "import_key", flat=True
            )
        )

    def _import_bottles(self, row_no, row, keys, review):
        name = row["bottle"]
        category_raw = row.get("category", "")
        style = row.get("style", "")
        notes = row.get("notes", "")

        qty = len(keys)
        existing = self._existing_keys(Bottle, keys)
        self.report.bottles_skipped += len(existing)
        if len(existing) == len(keys):
            return

        parsed = p.parse_name(name)
        size_ml = parsed.size_ml or p.size_from_notes(notes) or 750

        proof, proof_ok = p.parse_proof(row.get("proof", ""))
        extra_notes = []
        if not proof_ok:
            extra_notes.append(f"Proof (raw): {row.get('proof')}")
            self.report.warnings.append(
                f'row {row_no}: {name} — unreadable Proof "{row.get("proof")}", kept in notes'
            )
        if proof is None and proof_ok:
            proof = p.proof_from_notes(notes)

        pick = p.detect_pick(name, style, notes, parsed.pick_label)
        is_pick = bool(pick and pick.certain)

        category = self._category(category_raw)
        product = self._product(parsed.product_name, category, style, proof, is_pick)

        unit_locations, loc_ok = p.split_locations(row.get("location", ""), qty)
        if not loc_ok:
            self.report.warnings.append(
                f'row {row_no}: {name} — {qty} units but Location "{row.get("location")}" '
                "doesn't split evenly; check locations"
            )
        open_units = p.open_unit_indexes(notes, qty, unit_locations)
        fill_fraction = p.parse_fill_fraction(notes)
        if fill_fraction is not None and not open_units:
            open_units = {1}

        if review:
            self.report.needs_review.append(p_note(row_no, name, review))

        created_any = False
        for i, key in enumerate(keys, start=1):
            if key in existing:
                continue
            is_open = i in open_units
            remaining = size_ml
            if is_open and fill_fraction is not None:
                remaining = round(size_ml * fill_fraction)
            bottle = Bottle.objects.create(
                household=self.household,
                product=product,
                added_by=self.user,
                proof=proof,
                size_ml=size_ml,
                remaining_ml=remaining,
                location=self._location(unit_locations[i - 1]),
                status=Bottle.Status.OPEN if is_open else Bottle.Status.SEALED,
                needs_review=bool(review),
                review_note=review[:255],
                import_key=key,
                notes="\n".join([notes, *extra_notes]).strip(),
            )
            created_any = True
            self.report.bottles_created += 1
            label = bottle.status if is_open is False else f"open, {bottle.fill_label}"
            self.report.actions.append(
                f"+ Bottle: {product.name} [{category.name}] {size_ml} ml"
                f" @ {bottle.location or '—'} ({label})"
                + (f" unit {i}/{qty}" if qty > 1 else "")
                + (" NEEDS REVIEW" if review else "")
            )
            if is_pick:
                PickDetails.objects.create(
                    bottle=bottle,
                    store=pick.store,
                    pick_name=pick.pick_name,
                    barrel_no=pick.barrel_no,
                    warehouse=pick.warehouse,
                    rick=pick.rick,
                    bottled_on=pick.bottled_on,
                )
                self.report.picks_created += 1

        if pick and created_any:
            if pick.certain:
                fields = {
                    "store": pick.store,
                    "pick": pick.pick_name,
                    "barrel": pick.barrel_no,
                    "warehouse": pick.warehouse,
                    "bottled": pick.bottled_on.isoformat() if pick.bottled_on else "",
                }
                parsed_fields = ", ".join(f"{k} {v}" for k, v in fields.items() if v)
                msg = parsed_fields or "no details parsed (raw text is in the bottle notes)"
                self.report.picks.append(p_note(row_no, name, msg))
            else:
                self.report.possible_picks.append(
                    p_note(row_no, name, f"signals: {', '.join(pick.signals)}")
                )

    def _import_pantry(self, row_no, row, key, qty, review):
        name = row["bottle"]
        notes = row.get("notes", "")
        if self._existing_keys(PantryItem, [key]):
            self.report.pantry_skipped += 1
            return

        parsed = p.parse_name(name)
        clean_name = parsed.product_name
        size = parsed.size_text
        if qty and qty > 1:
            quantity = f"{qty} × {size}" if size else str(qty)
        else:
            quantity = size or (str(qty) if qty else "")
        quantity = row.get("quantity") or quantity  # exports carry the item's own text
        location_name = p.split_locations(row.get("location", ""), 1)[0][0]
        kind = p.pantry_kind(row.get("category", ""), row.get("style", ""))
        if review:
            self.report.needs_review.append(p_note(row_no, name, review))

        # Reuse an item with this name or alias (e.g. a staple from seed_recipes).
        norm = normalize_name(clean_name)
        matches = list(PantryItem.objects.filter(household=self.household).named([norm]))
        item = next(
            (i for i in matches if i.normalized_name == norm), matches[0] if matches else None
        )
        if item is None:
            item = PantryItem.objects.create(
                household=self.household,
                added_by=self.user,
                name=clean_name,
                kind=kind,
                quantity=quantity,
                location=self._location(location_name),
                notes=notes,
                needs_review=bool(review),
                review_note=review[:255],
                import_key=key,
            )
            self.report.pantry_created += 1
            self.report.actions.append(
                f"+ PantryItem: {item.name} ({item.kind}) {quantity}".rstrip()
                + f" @ {item.location or '—'}"
            )
            return

        # Matched an existing item (e.g. a staple from seed_recipes): fill blanks only.
        item.import_key = key
        item.in_stock = True  # it's in the inventory sheet, so it's on hand
        item.quantity = item.quantity or quantity
        item.location = item.location or self._location(location_name)
        item.notes = item.notes or notes
        if review:
            item.needs_review = True
            item.review_note = review[:255]
        item.save()
        self.report.pantry_matched += 1
        self.report.actions.append(f"= PantryItem matched existing: {item.name}")

    # ------------------------------------------------------------------ lookups

    def _category(self, raw: str) -> Category:
        slug = p.category_slug(raw) or "uncategorized"
        if slug in self._categories:
            return self._categories[slug]
        category = (
            Category.objects.filter(slug=slug).first()
            or Category.objects.filter(name__iexact=raw.strip()).first()
        )
        if category is None:
            name = raw.strip() or "Uncategorized"
            category = Category.objects.create(name=name, slug=slugify(slug) or "uncategorized")
            self.report.categories_created.append(name)
            self.report.actions.append(f"+ Category (top level): {name}")
        self._categories[slug] = category
        return category

    def _location(self, name: str) -> Location | None:
        name = (name or "").strip()
        if not name:
            return None
        key = name.lower()
        if key in self._locations:
            return self._locations[key]
        location = Location.objects.filter(household=self.household, name__iexact=name).first()
        if location is None:
            location = Location.objects.create(household=self.household, name=name)
            self.report.locations_created += 1
            self.report.actions.append(f"+ Location: {name}")
        self._locations[key] = location
        return location

    def _product(self, name, category, style, proof, is_pick) -> Product:
        product = Product.objects.filter(
            household=self.household, name__iexact=name, category=category
        ).first()
        if product is not None:
            return product
        product = Product.objects.create(
            household=self.household,
            name=name,
            category=category,
            style=style,
            age_years=p.parse_age(name, style),
            # A pick's proof is barrel-specific: keep it on the Bottle only.
            default_proof=None if is_pick else proof,
            is_bottled_in_bond=p.is_bottled_in_bond(name, style),
            is_barrel_proof=p.is_barrel_proof(name, style),
        )
        self.report.products_created += 1
        self.report.actions.append(f"+ Product: {name} [{category.name}]")
        return product


def p_note(row_no: int, name: str, message: str) -> RowNote:
    return RowNote(row=row_no, name=name, message=message)
