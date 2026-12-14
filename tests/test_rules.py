"""inventory.rules: the status/fill rules shared by the form and the quick controls."""

from datetime import date

import pytest

from inventory import rules

pytestmark = pytest.mark.django_db
TODAY = date(2026, 12, 14)


def prev(status, size_ml=750, opened_on=None):
    return {"status": status, "size_ml": size_ml, "opened_on": opened_on}


@pytest.mark.parametrize(
    ("previous", "new", "error"),
    [
        (None, "sealed", None),  # new bottle
        (prev("sealed"), "sealed", None),
        (prev("sealed"), "open", None),
        (prev("open"), "sealed", rules.RESEAL_ERROR),
        (prev("finished"), "sealed", rules.RESEAL_ERROR),
        (prev("gifted"), "sealed", None),  # gifted unopened
        (prev("gifted", opened_on=date(2026, 1, 1)), "sealed", rules.RESEAL_ERROR),
        (prev("open"), "finished", None),
    ],
)
def test_status_change_error(previous, new, error):
    assert rules.status_change_error(previous, new) == error


def test_new_bottle_starts_full(make_bottle):
    b = make_bottle(size_ml=375)
    b.remaining_ml = 10
    rules.apply_fill_rules(b, None, today=TODAY)
    assert b.remaining_ml == 375 and b.opened_on is None


def test_new_open_bottle_gets_opened_today(make_bottle):
    b = make_bottle()
    b.status = "open"
    rules.apply_fill_rules(b, None, today=TODAY)
    assert b.opened_on == TODAY and b.remaining_ml == 750


def test_opening_sealed_sets_opened_on_keeps_full(make_bottle):
    b = make_bottle()
    before = rules.snapshot(b)
    b.status = "open"
    rules.apply_fill_rules(b, before, today=TODAY)
    assert b.opened_on == TODAY and b.remaining_ml == 750


def test_finish_remembers_and_reopen_restores(make_bottle):
    b = make_bottle(status="open", remaining_ml=300, opened_on=TODAY)
    before = rules.snapshot(b)
    b.status = "finished"
    rules.apply_fill_rules(b, before)
    assert (b.remaining_ml, b.remaining_before_finish) == (0, 300)
    b.save()
    before = rules.snapshot(b)
    b.status = "open"
    assert rules.apply_fill_rules(b, before) == []
    assert (b.remaining_ml, b.remaining_before_finish) == (300, None)


def test_finished_again_does_not_overwrite_memory(make_bottle):
    b = make_bottle(status="finished", remaining_ml=0)
    b.remaining_before_finish = 250
    before = rules.snapshot(b)
    rules.apply_fill_rules(b, before)  # still finished (e.g. notes edited)
    assert b.remaining_before_finish == 250


def test_reopen_unknown_returns_note(make_bottle):
    b = make_bottle(status="finished", remaining_ml=0)
    before = rules.snapshot(b)
    b.status = "open"
    assert rules.apply_fill_rules(b, before) == [rules.REOPENED_EMPTY_NOTE]
    assert b.remaining_ml == 0


def test_size_shrink_clamps(make_bottle):
    b = make_bottle(status="open", remaining_ml=600)
    before = rules.snapshot(b)
    b.size_ml = 375
    rules.apply_fill_rules(b, before)
    assert b.remaining_ml == 375
