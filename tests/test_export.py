"""#13 CSV export: a backup that round-trips through import_inventory."""

import csv
import io
from datetime import date
from decimal import Decimal

import pytest
from django.core.management import call_command
from django.urls import reverse

from accounts.models import Household, HouseholdMembership, User
from inventory import rules
from inventory.exporters.csv_inventory import COLUMNS, write_csv
from inventory.importers import parsing as p
from inventory.importers.csv_inventory import InventoryImporter
from inventory.models import Bottle, PantryItem, PickDetails, Product, Tasting

pytestmark = pytest.mark.django_db


def run(path, household_name="Test House", **kwargs):
    return InventoryImporter(household_name=household_name, **kwargs).run(path)


def export_text(household) -> str:
    buf = io.StringIO()
    write_csv(household, buf)
    return buf.getvalue()


def export_file(household, tmp_path, name="export.csv"):
    path = tmp_path / name
    path.write_text(export_text(household), encoding="utf-8")
    return path


def rows(text) -> list[dict]:
    return list(csv.DictReader(io.StringIO(text)))


def created(report) -> int:
    return report.bottles_created + report.pantry_created + report.products_created


@pytest.fixture
def imported(sample_csv, household):
    run(sample_csv)
    return household


# ------------------------------------------------------------------------- contents


def test_header_and_one_row_per_bottle_and_pantry_item(imported):
    out = rows(export_text(imported))
    assert list(out[0]) == COLUMNS
    assert sum(r["Type"] == "bottle" for r in out) == Bottle.objects.count() == 10
    assert sum(r["Type"] == "pantry" for r in out) == PantryItem.objects.count() == 3
    assert all(r["Qty"] == "1" for r in out)
    ids = [r["ID"] for r in out]
    assert all(ids) and len(set(ids)) == len(ids)


def test_ids_are_the_stored_import_keys(imported):
    out = {r["ID"] for r in rows(export_text(imported))}
    keys = set(Bottle.objects.values_list("import_key", flat=True)) | set(
        PantryItem.objects.values_list("import_key", flat=True)
    )
    assert out == keys
    assert all(k.startswith("h:") for k in keys)  # the sample has no ID column: hash keys


def test_pick_details_fill_and_status(imported):
    out = {r["Bottle"]: r for r in rows(export_text(imported))}
    pick = out["Millpond Single Barrel"]
    assert pick["Store pick"] == "yes"
    assert pick["Store"] == "Lakeside ABC"
    assert pick["Pick name"] == "Lakeside ABC 2025"
    assert pick["Barrel"] == "1142"
    assert pick["Warehouse"] == "K"
    assert pick["Bottled on"] == "2025-03-14"
    assert pick["Proof"] == "118.4"
    assert pick["Sipping only"] == "yes"

    rye = out["Harbor Light Rye"]
    assert (rye["Status"], rye["Fill"], rye["Remaining ml"]) == ("Open", "½", "375")
    assert out["Cedar Ridge Small Batch"]["Store pick"] == "no"
    assert out["Cedar Ridge Small Batch"]["Pick name"] == ""
    assert out["Cedar Ridge Small Batch (375 ml)"]["Size ml"] == "375"


def test_whole_number_proof_is_plain(household, make_bottle):
    make_bottle(proof=Decimal("100.00"))
    assert rows(export_text(household))[0]["Proof"] == "100"


def test_pantry_columns(imported):
    out = {r["Bottle"]: r for r in rows(export_text(imported))}
    hibiscus = out["Dried hibiscus"]
    assert (hibiscus["Type"], hibiscus["Category"], hibiscus["Quantity"]) == (
        "pantry",
        "Pantry",
        "4 oz",
    )
    assert hibiscus["In stock"] == "yes"
    assert out["Sparkle Light Tonic Water"]["Category"] == "Mixer"


def test_only_the_given_household(imported, other_household, make_bottle):
    make_bottle("Not Mine", hh=other_household)
    assert "Not Mine" not in export_text(imported)
    assert "Not Mine" in export_text(other_household)


# ----------------------------------------------------------------------- round trip


def test_dry_run_import_of_a_fresh_export_creates_nothing(imported, tmp_path):
    path = export_file(imported, tmp_path)
    report = run(path, dry_run=True)
    assert created(report) == 0
    assert report.bottles_skipped == 10 and report.pantry_skipped == 3


def test_real_import_of_an_export_changes_nothing(imported, tmp_path):
    before = sorted(Bottle.objects.values_list("pk", "import_key", "status", "remaining_ml"))
    report = run(export_file(imported, tmp_path))
    assert created(report) == 0 and report.locations_created == 0
    assert sorted(Bottle.objects.values_list("pk", "import_key", "status", "remaining_ml")) == (
        before
    )
    assert PantryItem.objects.count() == 3


def test_restore_into_an_empty_household(imported, tmp_path):
    path = export_file(imported, tmp_path)
    report = run(path, household_name="Restored")
    restored = Household.objects.get(name="Restored")
    assert report.bottles_created == 10 and report.pantry_created == 3
    assert report.products_created == 8  # the 375 ml shares its product, as in the sheet

    def facts(hh):
        return sorted(
            Bottle.objects.filter(household=hh).values_list(
                "import_key", "product__name", "size_ml", "proof", "location__name"
            )
        )

    assert facts(restored) == facts(imported)
    assert PantryItem.objects.get(household=restored, name="Dried hibiscus").quantity == "4 oz"

    # The restored household re-imports its own export, the original export and
    # the original sheet (hash keys) without duplicates.
    again = export_file(restored, tmp_path, "again.csv")
    assert {r["ID"] for r in rows(again.read_text(encoding="utf-8"))} == {
        r["ID"] for r in rows(path.read_text(encoding="utf-8"))
    }
    for source in (again, path):
        assert created(run(source, household_name="Restored")) == 0


def test_original_sheet_after_restore_creates_nothing(imported, tmp_path, sample_csv):
    run(export_file(imported, tmp_path), household_name="Restored")
    assert created(run(sample_csv, household_name="Restored")) == 0


# --------------------------------------------------------------- restore (#80)


def test_restore_round_trips_status_fill_and_pick_details(imported, tmp_path):
    path = export_file(imported, tmp_path)
    run(path, household_name="Restored")
    restored = Household.objects.get(name="Restored")

    rye = Bottle.objects.get(household=restored, product__name="Harbor Light Rye")
    assert (rye.status, rye.remaining_ml, rye.fill_label) == ("open", 375, "½")

    pick = Bottle.objects.get(household=restored, product__name="Millpond Single Barrel")
    assert pick.sipping_only is True
    assert str(pick.proof) == "118.40"
    assert pick.pick_details.store == "Lakeside ABC"
    assert pick.pick_details.pick_name == "Lakeside ABC 2025"
    assert pick.pick_details.barrel_no == "1142"
    assert pick.pick_details.warehouse == "K"
    assert str(pick.pick_details.bottled_on) == "2025-03-14"

    decanter = Bottle.objects.get(household=restored, product__name="Mystery decanter")
    assert decanter.needs_review is True
    assert decanter.review_note == 'notes: "Identify"'

    # Re-exporting the restored household reproduces the same rows (#13's guarantee).
    again = export_file(restored, tmp_path, "restored-export.csv")
    assert sorted(rows(path.read_text(encoding="utf-8")), key=lambda r: r["ID"]) == sorted(
        rows(again.read_text(encoding="utf-8")), key=lambda r: r["ID"]
    )


def test_restore_round_trips_sipping_only_switched_off_for_a_store_pick(
    household, make_bottle, tmp_path
):
    # PickDetails.save() defaults a new store pick to sipping-only; Chris switched
    # this one off, and the restore must not bring the default back (review on #80).
    bottle = make_bottle("Ridgeline Select", status=Bottle.Status.SEALED, size_ml=750)
    PickDetails.objects.create(bottle=bottle, store="Ridgeline ABC", pick_name="Ridgeline ABC 2025")
    bottle.sipping_only = False
    bottle.save(update_fields=["sipping_only"])

    path = export_file(household, tmp_path)
    assert {r["Bottle"]: r["Sipping only"] for r in rows(path.read_text(encoding="utf-8"))}[
        "Ridgeline Select"
    ] == "no"

    run(path, household_name="Restored")
    restored = Bottle.objects.get(household__name="Restored", product__name="Ridgeline Select")
    assert restored.sipping_only is False
    assert restored.pick_details.store == "Ridgeline ABC"

    # Re-exporting the restored household reproduces the same row.
    again = export_file(Household.objects.get(name="Restored"), tmp_path, "again.csv")
    assert rows(path.read_text(encoding="utf-8")) == rows(again.read_text(encoding="utf-8"))


def test_restore_round_trips_financials_and_reopening_a_finished_bottle(
    household, make_bottle, tmp_path
):
    make_bottle(
        "Top Shelf Bourbon",
        status=Bottle.Status.FINISHED,
        size_ml=750,
        remaining_ml=0,
        remaining_before_finish=200,
        purchase_price=Decimal("39.99"),
        purchased_on=date(2026, 1, 1),
    )
    path = export_file(household, tmp_path)
    run(path, household_name="Restored")
    restored = Bottle.objects.get(household__name="Restored", product__name="Top Shelf Bourbon")
    assert restored.status == "finished"
    assert restored.remaining_ml == 0
    assert restored.remaining_before_finish == 200
    assert restored.purchase_price == Decimal("39.99")
    assert restored.purchased_on == date(2026, 1, 1)

    # The export gained "Remaining before finish" (#80 item 2) so this fill comes back.
    error, _notes = rules.change_status(restored, Bottle.Status.OPEN)
    assert error is None and restored.remaining_ml == 200


def test_restore_flags_a_fill_conflict_for_review(household, tmp_path):
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        ID="h:conflictedbourbon1:1",
        Bottle="Conflicted Bourbon",
        Category="Bourbon",
        Qty="1",
        Type="bottle",
        Status="Sealed",
        Fill="full",
        **{"Remaining ml": "375", "Size ml": "750", "Needs review": "no"},
    )
    path = tmp_path / "conflict.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerow(row)

    report = run(path, household_name="Restored")
    assert report.bottles_created == 1
    bottle = Bottle.objects.get(household__name="Restored", product__name="Conflicted Bourbon")
    assert bottle.status == "sealed"
    assert bottle.remaining_ml == 750  # sealed means full; the rules win over the raw cell
    assert bottle.needs_review is True
    assert "conflicts with status sealed" in bottle.review_note
    assert len(report.needs_review) == 1


def test_restore_round_trips_pantry_stock_and_aliases(household, tmp_path):
    PantryItem.objects.create(
        household=household,
        name="Dried hibiscus",
        in_stock=False,
        aliases=["Hibiscus flowers"],
    )
    path = export_file(household, tmp_path)
    run(path, household_name="Restored")
    restored = PantryItem.objects.get(household__name="Restored", name="Dried hibiscus")
    assert restored.in_stock is False
    assert restored.aliases == ["Hibiscus flowers"]


def test_sheet_with_id_column_round_trips(household, tmp_path):
    sheet = tmp_path / "sheet.csv"
    sheet.write_text(
        "ID,Bottle,Category,Style,Proof,Qty,Location,Notes\n"
        "B-7,Fake Twin Bourbon,Bourbon,Standard,90,2,Shelf,\n"
        "P-1,Fake Orange Bitters,Bitters,,,1,Shelf,\n",
        encoding="utf-8",
    )
    run(sheet)
    keys = set(Bottle.objects.values_list("import_key", flat=True))
    assert keys == {"id:B-7:1", "id:B-7:2"}

    out = export_file(household, tmp_path)
    assert {r["ID"] for r in rows(out.read_text(encoding="utf-8"))} >= keys
    assert created(run(out)) == 0
    assert created(run(sheet)) == 0
    report = run(out, household_name="Restored")
    assert (report.bottles_created, report.pantry_created) == (2, 1)
    assert created(run(sheet, household_name="Restored")) == 0


def test_rows_made_in_the_app_round_trip(household, make_bottle, tmp_path):
    made = make_bottle("App Made", size_ml=1000, notes="from the form")
    item = PantryItem.objects.create(household=household, name="Fake Cherry Syrup")
    assert p.full_key(made.import_key) and p.full_key(item.import_key)

    path = export_file(household, tmp_path)
    assert created(run(path, dry_run=True)) == 0

    run(path, household_name="Restored")
    restored = Bottle.objects.get(household__name="Restored")
    assert (restored.import_key, restored.size_ml, restored.notes) == (
        made.import_key,
        1000,
        "from the form",
    )
    # A bottle made later in the restored household gets its own key, so the next
    # export can't list two bottles under one ID.
    later = Bottle.objects.create(
        household=restored.household, product=restored.product, notes="later"
    )
    assert later.import_key != restored.import_key


def test_import_keys_are_set_on_create_and_unique():
    a, b = Bottle(import_key=""), Bottle(import_key="")
    from inventory.models import new_app_key

    assert new_app_key() != new_app_key()
    assert len(new_app_key()) <= Bottle._meta.get_field("import_key").max_length
    assert a.import_key == b.import_key == ""  # only save() assigns one


def test_exported_key_with_qty_above_one_imports_one_bottle(household, make_bottle, tmp_path):
    key = make_bottle("Only One").import_key
    sheet = tmp_path / "edited.csv"
    sheet.write_text(
        f"ID,Bottle,Category,Style,Proof,Qty,Location,Notes\n{key},Only One,Bourbon,,,3,,\n",
        encoding="utf-8",
    )
    report = run(sheet, household_name="Restored")
    assert report.bottles_created == 1
    assert any("Qty 3" in w for w in report.warnings)


def test_ids_that_only_look_like_keys_are_sheet_ids():
    assert p.full_key("h:0123456789abcdef0123:2") == "h:0123456789abcdef0123:2"
    assert p.full_key("id:b-7:1") == "id:b-7:1"
    assert p.full_key("app:" + "a" * 32) == "app:" + "a" * 32
    for sheet_id in ("B-7", "app:12", "h:xyz:1", "id:b-7", "app:" + "A" * 32):
        assert p.full_key(sheet_id) is None


# --------------------------------------------------------------- formula escaping


@pytest.mark.parametrize(
    "text", ['=HYPERLINK("http://x")', "+1 bonus", "@SUM(A1)", "-ish", "'quoted", "plain"]
)
def test_escape_round_trip(text):
    assert p.unescape_cell(p.escape_cell(text)) == text


def test_formula_cells_are_escaped_and_restored(household, make_bottle, tmp_path):
    make_bottle("=Evil Bourbon", notes='=HYPERLINK("http://example.invalid")')
    text = export_text(household)
    row = rows(text)[0]
    assert row["Bottle"] == "'=Evil Bourbon"
    assert row["Notes"].startswith("'=")
    assert "\n=" not in text and ",=" not in text

    path = tmp_path / "x.csv"
    path.write_text(text, encoding="utf-8")
    run(path, household_name="Restored")
    restored = Bottle.objects.get(household__name="Restored")
    assert restored.product.name == "=Evil Bourbon"
    assert restored.notes == '=HYPERLINK("http://example.invalid")'


# --------------------------------------------------------------------- tastings (#81)


def test_tasting_export_links_to_its_bottle_by_import_key(household, make_bottle, user):
    bottle = make_bottle("Tasted Bourbon")
    Tasting.objects.create(
        bottle=bottle,
        user=user,
        tasted_on=date(2026, 5, 1),
        nose="vanilla",
        palate="oak",
        finish="long",
        rating=88,
        notes="great pour",
    )
    out = rows(export_text(household))
    tasting_rows = [r for r in out if r["Type"] == "tasting"]
    assert len(tasting_rows) == 1
    row = tasting_rows[0]
    assert row["ID"] == bottle.import_key
    assert row["Taster"] == "owner"
    assert (row["Tasted on"], row["Nose"], row["Palate"], row["Finish"], row["Rating"]) == (
        "2026-05-01",
        "vanilla",
        "oak",
        "long",
        "88",
    )
    assert row["Notes"] == "great pour"


def test_tasting_restore_maps_author_by_matching_username(household, make_bottle, user, tmp_path):
    bottle = make_bottle("Mapped Bourbon")
    Tasting.objects.create(bottle=bottle, user=user, tasted_on=date(2026, 5, 2), rating=90)
    path = export_file(household, tmp_path)

    run(path, household_name="Restored", user=user)
    restored_bottle = Bottle.objects.get(household__name="Restored", import_key=bottle.import_key)
    tasting = Tasting.objects.get(bottle=restored_bottle)
    assert tasting.user == user
    assert tasting.rating == 90


def test_tasting_restore_falls_back_to_restoring_user_when_author_not_found(
    household, make_bottle, user, tmp_path
):
    bottle = make_bottle("Unmapped Bourbon")
    guest = User.objects.create_user("guest")
    HouseholdMembership.objects.create(user=guest, household=household, role="member")
    Tasting.objects.create(bottle=bottle, user=guest, tasted_on=date(2026, 5, 3), rating=75)
    path = export_file(household, tmp_path)

    # "guest" isn't a member of "Restored"; the tasting is attributed to the user
    # doing the restore instead.
    run(path, household_name="Restored", user=user)
    restored_bottle = Bottle.objects.get(household__name="Restored", import_key=bottle.import_key)
    tasting = Tasting.objects.get(bottle=restored_bottle)
    assert tasting.user == user


def test_tasting_reimport_creates_no_duplicates(household, make_bottle, user, tmp_path):
    bottle = make_bottle("Repeat Bourbon")
    Tasting.objects.create(
        bottle=bottle, user=user, tasted_on=date(2026, 5, 4), nose="smoke", rating=82
    )
    path = export_file(household, tmp_path)

    report = run(path, user=user)
    assert report.tastings_created == 0 and report.tastings_skipped == 1
    assert Tasting.objects.count() == 1


def test_tasting_free_text_is_escaped_and_restored(household, make_bottle, user, tmp_path):
    bottle = make_bottle("Formula Bourbon")
    Tasting.objects.create(
        bottle=bottle,
        user=user,
        tasted_on=date(2026, 5, 5),
        nose="=SUM(A1)",
        palate="+sweet",
        finish="@finish",
        notes='=HYPERLINK("http://example.invalid")',
    )
    text = export_text(household)
    row = next(r for r in rows(text) if r["Type"] == "tasting")
    assert row["Nose"].startswith("'=") and row["Palate"].startswith("'+")
    assert row["Finish"].startswith("'@") and row["Notes"].startswith("'=")

    path = tmp_path / "tasting.csv"
    path.write_text(text, encoding="utf-8")
    run(path, household_name="Restored", user=user)
    restored_bottle = Bottle.objects.get(household__name="Restored", import_key=bottle.import_key)
    restored = Tasting.objects.get(bottle=restored_bottle)
    assert (restored.nose, restored.palate, restored.finish) == ("=SUM(A1)", "+sweet", "@finish")
    assert restored.notes == '=HYPERLINK("http://example.invalid")'


def test_tasting_cannot_attach_to_another_households_bottle(
    household, other_household, make_bottle, tmp_path
):
    theirs = make_bottle("Theirs Bourbon", hh=other_household)
    row = dict.fromkeys(COLUMNS, "")
    row.update(ID=theirs.import_key, Bottle="Theirs Bourbon", Type="tasting", Rating="80")
    path = tmp_path / "cross-household.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerow(row)

    report = run(path, household_name="Test House")
    assert report.tastings_created == 0
    assert any("no matching bottle" in w for w in report.warnings)
    assert Tasting.objects.count() == 0


@pytest.mark.parametrize("bad_rating", ["150", "-5"])
def test_tasting_rating_outside_0_100_is_dropped_with_a_warning(
    household, make_bottle, tmp_path, bad_rating
):
    bottle = make_bottle("Overrated Bourbon")
    row = dict.fromkeys(COLUMNS, "")
    row.update(
        ID=bottle.import_key,
        Bottle="Overrated Bourbon",
        Type="tasting",
        **{"Tasted on": "2026-05-06"},
        Rating=bad_rating,
    )
    path = tmp_path / "bad-rating.csv"
    with path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerow(row)

    report = run(path, household_name="Test House")
    assert report.tastings_created == 1
    tasting = Tasting.objects.get(bottle=bottle)
    assert tasting.rating is None
    assert any("outside 0-100" in w for w in report.warnings)


def test_full_round_trip_with_bottles_pantry_and_tastings_is_identical_after_restore(
    imported, user, tmp_path
):
    bottle = Bottle.objects.filter(household=imported).first()
    Tasting.objects.create(
        bottle=bottle,
        user=user,
        tasted_on=date(2026, 5, 7),
        nose="caramel",
        palate="spice",
        finish="long",
        rating=91,
        notes="for the round trip",
    )
    path = export_file(imported, tmp_path)

    # Restore into a fresh household, same user doing the restore.
    run(path, household_name="Restored", user=user)
    restored = Household.objects.get(name="Restored")
    assert Bottle.objects.filter(household=restored).count() == 10
    assert PantryItem.objects.filter(household=restored).count() == 3
    assert Tasting.objects.filter(bottle__household=restored).count() == 1

    again = export_file(restored, tmp_path, "again.csv")

    def sort_key(r):
        return (r["Type"], r["ID"], r["Tasted on"])

    assert sorted(rows(path.read_text(encoding="utf-8")), key=sort_key) == sorted(
        rows(again.read_text(encoding="utf-8")), key=sort_key
    )


# ---------------------------------------------------------------------------- view


@pytest.fixture
def c(client, user):
    client.force_login(user)
    return client


URL = reverse("inventory_export")


def test_view_requires_login(client, imported):
    response = client.get(URL)
    assert response.status_code == 302 and "login" in response["Location"]


def test_view_downloads_the_current_household(c, imported, other_household, make_bottle):
    make_bottle("Not Mine", hh=other_household)
    response = c.get(URL)
    assert response.status_code == 200
    assert response["Content-Type"].startswith("text/csv")
    assert response["Cache-Control"] == "no-store"
    disposition = response["Content-Disposition"]
    assert disposition.startswith('attachment; filename="myhomepour-test-house-')
    assert disposition.endswith('.csv"')
    body = response.content.decode("utf-8")
    assert body.startswith("﻿ID,Bottle,")
    assert "Millpond Single Barrel" in body and "Not Mine" not in body


def test_view_other_household_of_the_user(c, user, other_household, make_bottle):
    make_bottle("Theirs", hh=other_household)
    assert c.get(URL, {"household": other_household.pk}).status_code == 404
    HouseholdMembership.objects.create(user=user, household=other_household, role="member")
    response = c.get(URL, {"household": other_household.pk})
    assert response.status_code == 200 and b"Theirs" in response.content
    assert "other-house" in response["Content-Disposition"]


def test_view_bad_household_param(c, imported):
    assert c.get(URL, {"household": "abc"}).status_code == 400
    assert c.get(URL, {"household": "999999"}).status_code == 404


def test_view_superuser_gets_no_extra_households(client, imported, other_household, user):
    user.is_superuser = True
    user.save()
    client.force_login(user)
    assert client.get(URL, {"household": other_household.pk}).status_code == 404


def test_view_export_reimports_as_no_op(c, imported, tmp_path):
    path = tmp_path / "download.csv"
    path.write_bytes(c.get(URL).content)
    assert created(run(path, dry_run=True)) == 0


def test_bottle_list_links_to_the_export(c, imported):
    assert URL in c.get(reverse("bottle_list")).content.decode()


# ------------------------------------------------------------------------- command


def test_command_writes_a_file(imported, tmp_path):
    out = tmp_path / "backup.csv"
    err = io.StringIO()
    call_command("export_inventory", "--household", "test house", "-o", str(out), stderr=err)
    assert out.read_bytes().startswith(b"\xef\xbb\xbfID,")
    assert "Exported 13 rows for Test House" in err.getvalue()
    assert created(run(out, dry_run=True)) == 0


def test_command_stdout(imported):
    stdout = io.StringIO()
    call_command("export_inventory", stdout=stdout, stderr=io.StringIO())
    assert len(rows(stdout.getvalue())) == 13
    assert Product.objects.count() == 8
