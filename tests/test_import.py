from datetime import date
from decimal import Decimal

import pytest
from django.core.management import CommandError, call_command

from accounts.models import Household
from inventory.importers import parsing as p
from inventory.importers.csv_inventory import InventoryImporter
from inventory.models import Bottle, Location, PantryItem, PickDetails, Product

pytestmark = pytest.mark.django_db


def run(path, **kwargs):
    kwargs.setdefault("household_name", "Test House")
    return InventoryImporter(**kwargs).run(path)


def test_counts(sample_csv):
    report = run(sample_csv)
    assert report.rows_read == 12
    assert Bottle.objects.count() == report.bottles_created == 10
    assert PantryItem.objects.count() == report.pantry_created == 3
    # Cedar Ridge 750 and 375 ml share one Product
    assert Product.objects.count() == report.products_created == 8
    assert Location.objects.count() == 6


def test_qty_two_makes_two_bottles_with_split_locations(sample_csv):
    run(sample_csv)
    bottles = Bottle.objects.filter(product__name="Old Lantern Bottled-in-Bond").order_by(
        "import_key"
    )
    assert bottles.count() == 2
    by_location = {b.location.name: b for b in bottles}
    assert set(by_location) == {"Bourbon shelf", "Bar cart"}
    assert by_location["Bar cart"].status == "open"
    assert by_location["Bourbon shelf"].status == "sealed"
    assert all(b.product.is_bottled_in_bond for b in bottles)


def test_size_from_name(sample_csv):
    run(sample_csv)
    sizes = sorted(
        Bottle.objects.filter(product__name="Cedar Ridge Small Batch").values_list(
            "size_ml", flat=True
        )
    )
    assert sizes == [375, 750]


def test_fill_from_notes(sample_csv):
    run(sample_csv)
    rye = Bottle.objects.get(product__name="Harbor Light Rye")
    assert rye.status == "open" and rye.remaining_ml == 375 and rye.fill_label == "½"
    assert rye.product.age_years == 6


def test_pantry_routing(sample_csv):
    run(sample_csv)
    names = {i.name: i for i in PantryItem.objects.all()}
    assert set(names) == {"Orchard Aromatic Bitters", "Dried hibiscus", "Sparkle Light Tonic Water"}
    assert names["Orchard Aromatic Bitters"].kind == "bitters"
    assert names["Dried hibiscus"].kind == "botanical"
    assert names["Dried hibiscus"].quantity == "4 oz"
    assert names["Sparkle Light Tonic Water"].kind == "mixer"
    assert not Bottle.objects.filter(product__name__icontains="bitters").exists()


def test_pick_detection(sample_csv):
    report = run(sample_csv)
    pick = PickDetails.objects.get()
    assert pick.bottle.product.name == "Millpond Single Barrel"
    assert pick.store == "Lakeside ABC"
    assert pick.pick_name == "Lakeside ABC 2025"
    assert pick.barrel_no == "1142"
    assert pick.warehouse == "K"
    assert str(pick.bottled_on) == "2025-03-14"
    assert pick.bottle.sipping_only is True
    assert pick.bottle.product.default_proof is None  # proof is barrel-specific
    assert str(pick.bottle.proof) == "118.40"
    assert report.picks_created == 1


def test_needs_review(sample_csv):
    report = run(sample_csv)
    flagged = Bottle.objects.filter(needs_review=True)
    assert [b.product.name for b in flagged] == ["Mystery decanter"]
    assert flagged.get().review_note == 'notes: "Identify"'
    assert [n.name for n in report.needs_review] == ["Mystery decanter"]


def test_new_bottles_sealed_and_full_by_default(sample_csv):
    run(sample_csv)
    scotch = Bottle.objects.get(product__name="Highland Thistle 12")
    assert scotch.status == "sealed" and scotch.remaining_ml == scotch.size_ml == 750
    wine = Bottle.objects.get(product__category__slug="wine")
    assert wine.product.name == "Vineyard Lane Cabernet (2022)"


def test_idempotent(sample_csv):
    run(sample_csv)
    second = run(sample_csv)
    assert second.bottles_created == 0 and second.pantry_created == 0
    assert second.bottles_skipped == 10 and second.pantry_skipped == 3
    assert Bottle.objects.count() == 10 and PantryItem.objects.count() == 3
    assert PickDetails.objects.count() == 1


def test_qty_increase_adds_only_new_units(sample_csv, tmp_path):
    run(sample_csv)
    text = sample_csv.read_text(encoding="utf-8")
    bumped = text.replace(
        "Highland Thistle 12,Scotch,Single malt,86,1,",
        "Highland Thistle 12,Scotch,Single malt,86,2,",
    ).replace(",Boxed", ",Boxed; moved")
    path = tmp_path / "bumped.csv"
    path.write_text(bumped, encoding="utf-8")
    report = run(path)
    assert report.bottles_created == 1
    assert Bottle.objects.filter(product__name="Highland Thistle 12").count() == 2


def test_dry_run_writes_nothing(sample_csv):
    report = run(sample_csv, dry_run=True)
    assert report.bottles_created == 10 and report.dry_run
    assert Bottle.objects.count() == 0
    assert PantryItem.objects.count() == 0
    assert Product.objects.count() == 0
    assert not Household.objects.exists()


def test_id_column_used_as_key(tmp_path, household):
    path = tmp_path / "with_id.csv"
    path.write_text(
        "ID,Bottle,Category,Style,Proof,Qty,Location,Notes\nB-1,Foo Bourbon,Bourbon,,90,2,Shelf,\n",
        encoding="utf-8",
    )
    report = run(path)
    assert sorted(Bottle.objects.values_list("import_key", flat=True)) == ["id:B-1:1", "id:B-1:2"]
    assert not any("No ID column" in w for w in report.warnings)
    # Renaming the bottle keeps the same key, so nothing new is created.
    path.write_text(path.read_text().replace("Foo Bourbon", "Foo Bourbon Renamed"))
    assert run(path).bottles_created == 0


def test_missing_id_warns(sample_csv):
    assert any("No ID column" in w for w in run(sample_csv).warnings)


def test_pantry_matches_existing_staple(sample_csv, household):
    PantryItem.objects.create(household=household, name="Dried Hibiscus", kind="botanical")
    report = run(sample_csv)
    assert report.pantry_matched == 1
    assert PantryItem.objects.filter(normalized_name="dried hibiscus").count() == 1


def test_command_end_to_end(sample_csv, capsys):
    call_command("import_inventory", str(sample_csv), "--household", "Test House", "--dry-run")
    out = capsys.readouterr().out
    assert "DRY RUN" in out and "Mystery decanter" in out
    assert Bottle.objects.count() == 0
    call_command(
        "import_inventory", str(sample_csv), "--household", "Test House", "--apply-sipping-defaults"
    )
    out = capsys.readouterr().out
    assert "Bottles:       10 created" in out
    assert "Sipping-only defaults" in out


def test_command_requires_household_when_none_exist(sample_csv):
    with pytest.raises(CommandError, match="--household"):
        call_command("import_inventory", str(sample_csv))


# --------------------------------------------------------------------- parsing units


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("90.", "90.00"), ("~101", "101.00"), ("50.5% ABV", "101.00"), ("", None), ("cask", None)],
)
def test_parse_proof(raw, expected):
    value, _ok = p.parse_proof(raw)
    assert (str(value) if value is not None else None) == expected


@pytest.mark.parametrize(
    ("name", "style", "notes", "certain"),
    [
        ("Foo Single Barrel", "Barrel proof store pick", "", True),
        ("Foo Private Barrel", "", "", True),
        ("Foo", "Private selection", "", True),
        ("Foo", "NC barrel select", "", True),
        ("Foo", "", "Somewhere ABC 2024", True),
        ("Foo Original Single Barrel", "Single barrel", "", False),
        ("Foo", "Barrel Finish Select", "", None),
        ("Foo", "Standard", "", None),
    ],
)
def test_detect_pick(name, style, notes, certain):
    info = p.detect_pick(name, style, notes)
    assert (info.certain if info else None) == certain


def test_parse_name():
    parsed = p.parse_name("Woodford Double Oaked (WC 2024 pick)")
    assert parsed.product_name == "Woodford Double Oaked"
    assert parsed.pick_label == "WC 2024 pick"
    assert p.parse_name("Double Black (1 L)").size_ml == 1000


# --------------------------------------------------------------- restore parsing (#80)


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("Sealed", "sealed"), ("open", "open"), ("FINISHED", "finished"), ("", None), ("bogus", None)],
)
def test_parse_status(raw, expected):
    assert p.parse_status(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [("yes", True), ("No", False), ("true", True), ("0", False), ("", None), ("maybe", None)],
)
def test_parse_bool(raw, expected):
    assert p.parse_bool(raw) == expected


def test_parse_date_iso():
    assert p.parse_date_iso("2025-03-14") == date(2025, 3, 14)
    assert p.parse_date_iso("") is None
    assert p.parse_date_iso("03/14/2025") is None


def test_parse_decimal_field():
    assert p.parse_decimal_field("39.99") == Decimal("39.99")
    assert p.parse_decimal_field("") is None
    assert p.parse_decimal_field("not a number") is None


def test_parse_int_field():
    assert p.parse_int_field("375") == 375
    assert p.parse_int_field("") is None


def test_parse_aliases():
    assert p.parse_aliases("Foo, Bar,  Baz ") == ["Foo", "Bar", "Baz"]
    assert p.parse_aliases("") == []


def test_parse_restore_fields():
    row = {
        "status": "Open",
        "remaining ml": "300",
        "remaining before finish": "",
        "size ml": "750",
        "opened on": "2025-01-02",
        "sipping only": "yes",
        "purchase price": "39.99",
        "purchased on": "2025-01-01",
        "needs review": "no",
        "review note": "",
        "store pick": "no",
        "pick name": "",
        "store": "",
        "barrel": "",
        "warehouse": "",
        "rick": "",
        "bottled on": "",
    }
    restore = p.parse_restore_fields(row)
    assert restore.status == "open"
    assert restore.remaining_ml == 300
    assert restore.remaining_before_finish is None
    assert restore.size_ml == 750
    assert restore.opened_on == date(2025, 1, 2)
    assert restore.sipping_only is True
    assert restore.purchase_price == Decimal("39.99")
    assert restore.purchased_on == date(2025, 1, 1)
    assert restore.needs_review is False
    assert restore.store_pick is False


def test_parse_pantry_restore_fields():
    row = {"needs review": "yes", "review note": "check", "in stock": "no", "also known as": "A, B"}
    restore = p.parse_pantry_restore_fields(row)
    assert restore.needs_review is True
    assert restore.review_note == "check"
    assert restore.in_stock is False
    assert restore.aliases == ["A", "B"]
