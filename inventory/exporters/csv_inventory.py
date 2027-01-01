"""Export a household's bottles and pantry items to CSV (#13), as a backup.

The first columns are the importer's own (ID, Bottle, Category, Style, Proof, Qty,
Location, Notes), so `import_inventory` reads an export directly:
- one row per bottle (Qty 1);
- ID is the row's import key, verbatim: the original sheet's "id:<ID>:<n>" or
  "h:<hash>:<n>", or "app:<uuid hex>" for a row made in the app.
  The importer recognises these and skips rows that already exist, so re-importing
  an export into the same household creates nothing;
- a bottle that isn't 750 ml carries its size in the name, as the sheet did.
The remaining columns (status, fill, pick details, pantry stock/aliases...) are for
people to read, but `import_inventory` also restores them into a new household from
these columns (#80): Fill is still derived, never read back. Cells that would run as
spreadsheet formulas are prefixed with "'".

Tastings go in the same file, after the bottle and pantry rows, as `Type=tasting` rows
(owner decision on #46/#81): one file is one complete backup. A tasting has no import
key of its own; its ID column carries its bottle's import key instead, which is how
the importer links it back on restore.
"""

import csv
from decimal import Decimal

from django.db.models.functions import Lower

from inventory.importers.parsing import escape_cell
from inventory.models import Bottle, PantryItem, Tasting

COLUMNS = [
    "ID",
    "Bottle",
    "Category",
    "Style",
    "Proof",
    "Qty",
    "Location",
    "Notes",
    "Type",
    "Status",
    "Fill",
    "Remaining ml",
    "Remaining before finish",
    "Size ml",
    "Opened on",
    "Sipping only",
    "Store pick",
    "Pick name",
    "Store",
    "Barrel",
    "Warehouse",
    "Rick",
    "Bottled on",
    "Purchase price",
    "Purchased on",
    "Needs review",
    "Review note",
    "Quantity",
    "In stock",
    "Also known as",
    "Taster",
    "Tasted on",
    "Nose",
    "Palate",
    "Finish",
    "Rating",
]


def _fmt(value) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "yes" if value else "no"
    if isinstance(value, Decimal):
        return f"{value.normalize():f}"
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


def bottle_row(b: Bottle) -> dict:
    pick = getattr(b, "pick_details", None)
    name = b.product.name if b.size_ml == 750 else f"{b.product.name} ({b.size_ml} ml)"
    return {
        "ID": b.import_key,
        "Bottle": name,
        "Category": b.product.category.name,
        "Style": b.product.style,
        "Proof": b.proof if b.proof is not None else b.product.default_proof,
        "Qty": 1,
        "Location": b.location.name if b.location else "",
        "Notes": b.notes,
        "Type": "bottle",
        "Status": b.get_status_display(),
        "Fill": b.fill_label,
        "Remaining ml": b.remaining_ml,
        "Remaining before finish": b.remaining_before_finish,
        "Size ml": b.size_ml,
        "Opened on": b.opened_on,
        "Sipping only": b.sipping_only,
        "Store pick": pick is not None,
        "Pick name": pick.pick_name if pick else "",
        "Store": pick.store if pick else "",
        "Barrel": pick.barrel_no if pick else "",
        "Warehouse": pick.warehouse if pick else "",
        "Rick": pick.rick if pick else "",
        "Bottled on": pick.bottled_on if pick else None,
        "Purchase price": b.purchase_price,
        "Purchased on": b.purchased_on,
        "Needs review": b.needs_review,
        "Review note": b.review_note,
    }


def pantry_row(item: PantryItem) -> dict:
    return {
        "ID": item.import_key,
        "Bottle": item.name,
        # "Mixer" and "Pantry" are the importer's pantry categories; Style picks the kind.
        "Category": "Mixer" if item.kind == PantryItem.Kind.MIXER else "Pantry",
        "Style": item.get_kind_display(),
        "Qty": 1,
        "Location": item.location.name if item.location else "",
        "Notes": item.notes,
        "Type": "pantry",
        "Needs review": item.needs_review,
        "Review note": item.review_note,
        "Quantity": item.quantity,
        "In stock": item.in_stock,
        "Also known as": ", ".join(item.aliases),
    }


def tasting_row(t: Tasting) -> dict:
    return {
        "ID": t.bottle.import_key,
        "Bottle": t.bottle.product.name,
        "Notes": t.notes,
        "Type": "tasting",
        "Taster": t.user.username if t.user else "",
        "Tasted on": t.tasted_on,
        "Nose": t.nose,
        "Palate": t.palate,
        "Finish": t.finish,
        "Rating": t.rating,
    }


def rows_for(household):
    bottles = (
        Bottle.objects.filter(household=household)
        .select_related("product__category", "location", "pick_details")
        .order_by(Lower("product__name"), "size_ml", "pk")
    )
    items = (
        PantryItem.objects.filter(household=household)
        .select_related("location")
        .order_by("kind", Lower("name"), "pk")
    )
    tastings = (
        Tasting.objects.filter(bottle__household=household)
        .select_related("bottle__product", "user")
        .order_by(Lower("bottle__product__name"), "tasted_on", "pk")
    )
    yield from (bottle_row(b) for b in bottles)
    yield from (pantry_row(i) for i in items)
    yield from (tasting_row(t) for t in tastings)


def write_csv(household, fh) -> int:
    """Write the household's inventory to a text file handle. Returns the row count."""
    writer = csv.DictWriter(fh, fieldnames=COLUMNS, extrasaction="raise", lineterminator="\n")
    writer.writeheader()
    n = 0
    for row in rows_for(household):
        writer.writerow({col: escape_cell(_fmt(row.get(col))) for col in COLUMNS})
        n += 1
    return n
