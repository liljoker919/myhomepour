import pytest

from inventory.fill import EMPTY, FULL, HALF, QUARTER, SEALED, THREE_QUARTERS, fill_label


@pytest.mark.parametrize(
    ("remaining", "expected"),
    [
        (800, FULL),
        (700, FULL),  # exactly 7/8
        (699, THREE_QUARTERS),
        (500, THREE_QUARTERS),  # exactly 5/8
        (499, HALF),
        (300, HALF),  # exactly 3/8
        (299, QUARTER),
        (1, QUARTER),
        (0, EMPTY),
    ],
)
def test_open_bottle_boundaries(remaining, expected):
    assert fill_label("open", remaining, 800) == expected


def test_sealed_is_sealed_regardless_of_ml():
    assert fill_label("sealed", 750, 750) == SEALED
    assert fill_label("sealed", 10, 750) == SEALED


def test_finished_is_empty():
    assert fill_label("finished", 300, 750) == EMPTY


def test_gifted_uses_ml():
    assert fill_label("gifted", 750, 750) == FULL


def test_zero_size_is_empty():
    assert fill_label("open", 0, 0) == EMPTY


@pytest.mark.django_db
def test_bottle_property_uses_remaining_ml(make_bottle):
    bottle = make_bottle(status="open", size_ml=750, remaining_ml=375)
    assert bottle.fill_label == HALF
