"""Pure parsing helpers for the inventory CSV. No database access here, so they
are easy to test and reuse (e.g. by a future upload UI)."""

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal, InvalidOperation

from django.utils.text import slugify

from core.text import SIZE_PAREN_RE, normalize_name

# --------------------------------------------------------------------------- routing

#: CSV Category values (normalized) that become PantryItems rather than Bottles.
PANTRY_CATEGORIES = {
    "mixer",
    "mixers",
    "pantry",
    "bitters",
    "syrup",
    "syrups",
    "botanical",
    "botanicals",
    "citrus",
    "spice",
    "spices",
}

#: CSV Category value (normalized) -> Category slug, for names that differ from the slug.
CATEGORY_ALIASES = {
    "whisky": "whiskey",
    "bourbon whiskey": "bourbon",
    "rye whiskey": "rye",
    "scotch whisky": "scotch",
    "irish": "irish-whiskey",
    "japanese": "japanese-whisky",
    "red wine": "wine",
    "white wine": "wine",
    "sparkling": "sparkling-wine",
    "champagne": "sparkling-wine",
    "liqueurs": "liqueur",
}

#: Style (normalized) keyword -> PantryItem.kind
PANTRY_KIND_KEYWORDS = [
    ("bitters", "bitters"),
    ("syrup", "syrup"),
    ("grenadine", "syrup"),
    ("soda", "mixer"),
    ("tonic", "mixer"),
    ("juice", "mixer"),
    ("mixer", "mixer"),
    ("botanical", "botanical"),
    ("spice", "botanical"),
    ("herb", "botanical"),
    ("tea", "botanical"),
    ("citrus", "citrus"),
    ("fruit", "citrus"),
]


def is_pantry_category(category: str) -> bool:
    return normalize_name(category) in PANTRY_CATEGORIES


def category_slug(category: str) -> str:
    norm = normalize_name(category)
    return CATEGORY_ALIASES.get(norm, slugify(norm))


def pantry_kind(category: str, style: str) -> str:
    for text in (style, category):
        norm = normalize_name(text)
        for keyword, kind in PANTRY_KIND_KEYWORDS:
            if keyword in norm:
                return kind
    return "other"


# --------------------------------------------------------------------------- names & sizes

PICK_PAREN_RE = re.compile(r"\(([^)]*\bpick\b[^)]*)\)", re.IGNORECASE)
NOTES_SIZE_RE = re.compile(r"\b(\d+(?:\.\d+)?)\s*(ml|l|liter|litre)\b", re.IGNORECASE)


@dataclass
class ParsedName:
    product_name: str
    size_ml: int | None = None
    size_text: str = ""  # "4 oz" for pantry items
    pick_label: str = ""  # "(WC 2024 pick)" -> "WC 2024 pick"


def _to_ml(num: str, unit: str) -> int | None:
    unit = unit.lower()
    value = Decimal(num)
    if unit == "ml":
        return int(value)
    if unit in ("l", "liter", "litre"):
        return int(value * 1000)
    return None


def parse_name(raw: str) -> ParsedName:
    """Split size and pick-label parentheticals off a CSV 'Bottle' value.

    'Maker's Mark (375 ml)' -> product 'Maker's Mark', size 375.
    'Woodford Double Oaked (WC 2024 pick)' -> product 'Woodford Double Oaked',
    pick label 'WC 2024 pick'. Other parentheticals ('(2023-02 batch)') stay.
    """
    name = raw.strip()
    result = ParsedName(product_name=name)
    if m := SIZE_PAREN_RE.search(name):
        result.size_ml = _to_ml(m["num"], m["unit"])
        result.size_text = f"{m['num']} {m['unit']}"
        name = SIZE_PAREN_RE.sub("", name, count=1)
    if m := PICK_PAREN_RE.search(name):
        result.pick_label = m.group(1).strip()
        name = PICK_PAREN_RE.sub("", name, count=1)
    result.product_name = re.sub(r"\s{2,}", " ", name).strip()
    return result


def size_from_notes(notes: str) -> int | None:
    if m := NOTES_SIZE_RE.search(notes or ""):
        return _to_ml(m.group(1), m.group(2))
    return None


# --------------------------------------------------------------------------- numbers

ABV_RE = re.compile(r"(\d+(?:\.\d+)?)\s*%\s*abv", re.IGNORECASE)


def parse_proof(raw: str) -> tuple[Decimal | None, bool]:
    """Lenient proof parsing. Returns (proof, ok). Blank -> (None, True).

    Accepts '90', '90.', '~101', '101.2 proof', '50.5% ABV', '50.5%'.
    """
    text = (raw or "").strip().lower()
    if not text:
        return None, True
    is_abv = "%" in text or "abv" in text
    cleaned = re.sub(r"[~≈]|proof|pf|abv|%", "", text).strip().rstrip(".")
    try:
        value = Decimal(cleaned)
    except InvalidOperation:
        return None, False
    if is_abv:
        value *= 2
    if not (0 < value <= 200):
        return None, False
    return value.quantize(Decimal("0.01")), True


def proof_from_notes(notes: str) -> Decimal | None:
    if m := ABV_RE.search(notes or ""):
        return (Decimal(m.group(1)) * 2).quantize(Decimal("0.01"))
    return None


def parse_qty(raw: str) -> tuple[int | None, bool]:
    """Returns (qty, ok). Blank -> (None, True)."""
    text = (raw or "").strip()
    if not text:
        return None, True
    try:
        value = Decimal(text)
    except InvalidOperation:
        return None, False
    if value != value.to_integral_value() or value < 0:
        return None, False
    return int(value), True


AGE_RE = re.compile(r"\b(\d{1,2})\s*(?:-\s*)?(?:yr|yrs|year|years)\b", re.IGNORECASE)
NAME_AGE_RE = re.compile(r"\b(\d{1,2})\b(?!\s*(?:ml|l|oz|%|\.\d))", re.IGNORECASE)


def parse_age(name: str, style: str) -> int | None:
    for text in (style, name):
        if m := AGE_RE.search(text or ""):
            return int(m.group(1))
    bare_name = re.sub(r"\([^)]*\)", "", name or "")
    for m in NAME_AGE_RE.finditer(bare_name):
        age = int(m.group(1))
        if 3 <= age <= 30:
            return age
    return None


BIB_RE = re.compile(r"bottled[\s-]+in[\s-]+bond|\bbib\b", re.IGNORECASE)
BARREL_PROOF_RE = re.compile(r"barrel[\s-]+proof|cask[\s-]+strength|barrel[\s-]+strength", re.I)


def is_bottled_in_bond(*texts: str) -> bool:
    return any(BIB_RE.search(t or "") for t in texts)


def is_barrel_proof(*texts: str) -> bool:
    return any(BARREL_PROOF_RE.search(t or "") for t in texts)


# --------------------------------------------------------------------------- status / fill

OPEN_RE = re.compile(r"\bopen(?:ed)?\b", re.IGNORECASE)
ONE_OPEN_RE = re.compile(
    r"\b(?:one|1)\s+open(?:ed)?\b(?:\s+(?:in|on|at)\s+(?:the\s+)?([^,;.]+))?", re.I
)
FILL_PATTERNS = [
    (re.compile(r"(?<![\d/])3/4(?![\d/])|¾|three[\s-]quarters?", re.I), 0.75),
    (re.compile(r"(?<![\d/])1/2(?![\d/])|½|\bhalf\b", re.I), 0.5),
    (re.compile(r"(?<![\d/])1/4(?![\d/])|¼|\bquarter\b", re.I), 0.25),
    (re.compile(r"\b(?:nearly|almost)\s+empty\b|\blow\b", re.I), 0.1),
]
PCT_FILL_RE = re.compile(r"\b(\d{1,3})\s*%\s*(?:full|left|remaining)\b", re.I)


def parse_fill_fraction(notes: str) -> float | None:
    text = notes or ""
    if m := PCT_FILL_RE.search(text):
        return min(int(m.group(1)), 100) / 100
    for pattern, fraction in FILL_PATTERNS:
        if pattern.search(text):
            return fraction
    return None


def open_unit_indexes(notes: str, qty: int, unit_locations: list[str]) -> set[int]:
    """Which units (1-based) the notes say are open.

    'open' on a single bottle -> {1}. 'One open in pantry, one boxed' with two
    units -> the unit whose location matches 'pantry', else unit 1.
    """
    text = notes or ""
    if qty > 1 and (m := ONE_OPEN_RE.search(text)):
        where = normalize_name(m.group(1) or "")
        if where:
            for i, loc in enumerate(unit_locations, start=1):
                loc_norm = normalize_name(loc)
                if loc_norm and (where in loc_norm or loc_norm in where):
                    return {i}
                if loc_norm and set(where.split()) & set(loc_norm.split()):
                    return {i}
        return {1}
    if OPEN_RE.search(text):
        return set(range(1, qty + 1))
    return set()


def split_locations(raw: str, qty: int) -> tuple[list[str], bool]:
    """'Pantry shelf / Bookcase' with Qty 2 -> one location per unit.

    Returns (per-unit locations, ok). ok=False when the parts don't line up with Qty.
    """
    parts = [p.strip() for p in (raw or "").split("/") if p.strip()]
    if not parts:
        return [""] * qty, True
    if len(parts) == 1:
        return parts * qty, True
    if len(parts) == qty:
        return parts, True
    return [parts[min(i, len(parts) - 1)] for i in range(qty)], False


# --------------------------------------------------------------------------- review flags

REVIEW_RE = re.compile(
    r"\b(identify|identified|confirm|unconfirmed|verify|check|unknown|tbd|not sure)\b|\?",
    re.IGNORECASE,
)


def review_reason(name: str, style: str, notes: str) -> str:
    """A short reason if the row looks unconfirmed, else ''."""
    for label, text in (("notes", notes), ("style", style), ("name", name)):
        if text and REVIEW_RE.search(text):
            return f'{label}: "{text.strip()}"'
    return ""


# --------------------------------------------------------------------------- store picks

STRONG_PICK_RE = re.compile(
    r"\bstore\s+pick\b|\bpicks?\b|\bprivate\s+(?:barrel|selection)\b|\bpersonal\s+selection\b"
    r"|\bbarrel\s+select\b|\bselect(?:ed)?\s+by\b",
    re.IGNORECASE,
)
WEAK_PICK_RE = re.compile(r"\bsingle\s+barrel\b", re.IGNORECASE)
WEAK_PICK_NOTES_RE = re.compile(r"\bbarrel\s*(?:#|no\.?|number)?\s*:?\s*\d[\w-]*", re.IGNORECASE)
STORE_RE = re.compile(r"\b((?:[A-Z][\w'&.-]*\s+)+ABC)\b")
BARREL_NO_RE = re.compile(
    r"\bbarrel\s*(?:#|no\.?|number)?\s*:?\s*([A-Za-z]*\d[\w-]*)", re.IGNORECASE
)
WAREHOUSE_RE = re.compile(r"\bwarehouse\s+([A-Za-z0-9]{1,6})\b", re.IGNORECASE)
RICK_RE = re.compile(r"\brick\s*#?\s*([A-Za-z0-9-]{1,10})\b", re.IGNORECASE)
BOTTLED_RE = re.compile(r"\bbottled(?:\s+on)?\s+(\d{1,2})/(\d{1,2})/(\d{2,4})\b", re.IGNORECASE)
YEAR_RE = re.compile(r"\b(20\d{2})\b")
SHORT_PICK_NAME_RE = re.compile(r"\b([A-Z]{2,})\s+((?i:pick|barrel select))\b")


@dataclass
class PickInfo:
    certain: bool  # strong signal: create PickDetails
    store: str = ""
    pick_name: str = ""
    barrel_no: str = ""
    warehouse: str = ""
    rick: str = ""
    bottled_on: date | None = None
    signals: list[str] = field(default_factory=list)

    @property
    def parsed_anything(self) -> bool:
        return any([self.store, self.pick_name, self.barrel_no, self.warehouse, self.rick])


def _parse_us_date(month: str, day: str, year: str) -> date | None:
    y = int(year)
    if y < 100:
        y += 2000
    try:
        return date(y, int(month), int(day))
    except ValueError:
        return None


def detect_pick(name: str, style: str, notes: str, pick_label: str = "") -> PickInfo | None:
    """Strong signals ('store pick', 'private barrel', '... ABC') -> certain pick.
    Weak signals ('single barrel', 'barrel 1234' alone) -> possible pick, reported only."""
    name, style, notes = name or "", style or "", notes or ""
    all_text = " ".join([name, style, notes, pick_label])
    store_m = STORE_RE.search(" ".join([notes, style, name]))
    strong = bool(pick_label or STRONG_PICK_RE.search(all_text) or store_m)
    weak = bool(WEAK_PICK_RE.search(f"{name} {style}") or WEAK_PICK_NOTES_RE.search(notes))
    if not (strong or weak):
        return None

    info = PickInfo(certain=strong)
    if store_m:
        info.store = store_m.group(1).strip()
    if m := BARREL_NO_RE.search(notes):
        info.barrel_no = m.group(1)
    if m := WAREHOUSE_RE.search(notes):
        info.warehouse = m.group(1)
    if m := RICK_RE.search(notes):
        info.rick = m.group(1)
    if m := BOTTLED_RE.search(notes):
        info.bottled_on = _parse_us_date(*m.groups())

    if pick_label:
        info.pick_name = pick_label
    elif info.store:
        after_store = all_text[all_text.find(info.store) :]
        year = YEAR_RE.search(after_store) or YEAR_RE.search(all_text)
        info.pick_name = f"{info.store} {year.group(1)}" if year else info.store
    elif m := SHORT_PICK_NAME_RE.search(f"{notes} {style}"):
        info.pick_name = f"{m.group(1)} {m.group(2)}"

    if m := STRONG_PICK_RE.search(all_text):
        info.signals.append(m.group(0))
    if store_m:
        info.signals.append(info.store)
    if weak:
        if m := WEAK_PICK_RE.search(f"{name} {style}"):
            info.signals.append(m.group(0))
        if m := WEAK_PICK_NOTES_RE.search(notes):
            info.signals.append(m.group(0))
    return info


# --------------------------------------------------------------------------- import keys


def content_key_base(name: str, category: str, style: str, occurrence: int) -> str:
    """Fallback key base when the CSV has no ID: stable across edits to Notes,
    Location, Proof and Qty."""
    payload = "|".join([normalize_name(name), normalize_name(category), normalize_name(style)])
    digest = hashlib.sha1(f"{payload}#{occurrence}".encode(), usedforsecurity=False).hexdigest()[
        :20
    ]
    return f"h:{digest}"


def id_key_base(row_id: str) -> str:
    return f"id:{row_id.strip()}"


def unit_key(base: str, unit_index: int) -> str:
    return f"{base}:{unit_index}"


# Exports (#13) write each row's import key as its ID, so re-importing an export (or
# the original sheet) finds the same keys. Rows made in the app have "app:<uuid hex>"
# (see inventory.models.new_app_key).
FULL_KEY_RE = re.compile(r"^(?:(?:id:.+|h:[0-9a-f]{20}):\d+|app:[0-9a-f]{32})$")


def full_key(row_id: str) -> str | None:
    """The ID verbatim when it's already a complete import key, else None."""
    row_id = row_id.strip()
    return row_id if FULL_KEY_RE.match(row_id) else None


# --------------------------------------------------------------------------- restore (#80)
# The export's extra columns (status, fill, pick details, pantry stock/aliases) are for
# people to read, but a restore into an empty household should bring them back too.

#: Bottle.Status values, mirrored here so this module stays free of model imports.
BOTTLE_STATUSES = {"sealed", "open", "finished", "gifted"}


def parse_status(raw: str) -> str | None:
    text = (raw or "").strip().lower()
    return text if text in BOTTLE_STATUSES else None


def parse_bool(raw: str) -> bool | None:
    """'yes'/'no' (as the export writes) -> True/False. Blank or unrecognized -> None."""
    text = (raw or "").strip().lower()
    if text in ("yes", "true", "1"):
        return True
    if text in ("no", "false", "0"):
        return False
    return None


def parse_date_iso(raw: str) -> date | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text)
    except ValueError:
        return None


def parse_decimal_field(raw: str) -> Decimal | None:
    text = (raw or "").strip()
    if not text:
        return None
    try:
        return Decimal(text)
    except InvalidOperation:
        return None


def parse_int_field(raw: str) -> int | None:
    value = parse_decimal_field(raw)
    return int(value) if value is not None else None


def parse_aliases(raw: str) -> list[str]:
    return [a.strip() for a in (raw or "").split(",") if a.strip()]


@dataclass
class RestoreFields:
    """A bottle row's export-only columns, parsed back for `_import_bottles`."""

    status: str | None = None
    remaining_ml: int | None = None
    remaining_before_finish: int | None = None
    size_ml: int | None = None
    opened_on: date | None = None
    sipping_only: bool | None = None
    purchase_price: Decimal | None = None
    purchased_on: date | None = None
    needs_review: bool | None = None
    review_note: str = ""
    store_pick: bool | None = None
    pick_name: str = ""
    store: str = ""
    barrel_no: str = ""
    warehouse: str = ""
    rick: str = ""
    bottled_on: date | None = None


def parse_restore_fields(row: dict) -> RestoreFields:
    return RestoreFields(
        status=parse_status(row.get("status", "")),
        remaining_ml=parse_int_field(row.get("remaining ml", "")),
        remaining_before_finish=parse_int_field(row.get("remaining before finish", "")),
        size_ml=parse_int_field(row.get("size ml", "")),
        opened_on=parse_date_iso(row.get("opened on", "")),
        sipping_only=parse_bool(row.get("sipping only", "")),
        purchase_price=parse_decimal_field(row.get("purchase price", "")),
        purchased_on=parse_date_iso(row.get("purchased on", "")),
        needs_review=parse_bool(row.get("needs review", "")),
        review_note=row.get("review note", ""),
        store_pick=parse_bool(row.get("store pick", "")),
        pick_name=row.get("pick name", ""),
        store=row.get("store", ""),
        barrel_no=row.get("barrel", ""),
        warehouse=row.get("warehouse", ""),
        rick=row.get("rick", ""),
        bottled_on=parse_date_iso(row.get("bottled on", "")),
    )


@dataclass
class PantryRestoreFields:
    """A pantry row's export-only columns, parsed back for `_import_pantry`."""

    needs_review: bool | None = None
    review_note: str = ""
    in_stock: bool | None = None
    aliases: list[str] = field(default_factory=list)


def parse_pantry_restore_fields(row: dict) -> PantryRestoreFields:
    return PantryRestoreFields(
        needs_review=parse_bool(row.get("needs review", "")),
        review_note=row.get("review note", ""),
        in_stock=parse_bool(row.get("in stock", "")),
        aliases=parse_aliases(row.get("also known as", "")),
    )


@dataclass
class TastingRestoreFields:
    """A tasting row's columns, parsed back for `_import_tasting` (#81)."""

    taster: str = ""
    tasted_on: date | None = None
    nose: str = ""
    palate: str = ""
    finish: str = ""
    rating: int | None = None
    rating_ok: bool = True
    notes: str = ""


def parse_tasting_fields(row: dict) -> TastingRestoreFields:
    rating_raw = row.get("rating", "")
    rating = parse_int_field(rating_raw)
    rating_ok = rating is None or 0 <= rating <= 100
    return TastingRestoreFields(
        taster=row.get("taster", ""),
        tasted_on=parse_date_iso(row.get("tasted on", "")),
        nose=row.get("nose", ""),
        palate=row.get("palate", ""),
        finish=row.get("finish", ""),
        rating=rating if rating_ok else None,
        rating_ok=rating_ok,
        notes=row.get("notes", ""),
    )


# Spreadsheet apps run cells starting with these as formulas. Exports prefix them with
# an apostrophe; imports remove it again so the round trip is exact.
FORMULA_PREFIXES = ("=", "+", "@")


def escape_cell(value: str) -> str:
    return f"'{value}" if value.startswith(FORMULA_PREFIXES) else value


def unescape_cell(value: str) -> str:
    if value.startswith("'") and value[1:].startswith(FORMULA_PREFIXES):
        return value[1:]
    return value
