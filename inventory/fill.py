"""Fill-level labels derived from remaining_ml.

The label is never stored: `remaining_ml` is the source of truth, so pours can
decrement it. Boundaries (fraction = remaining_ml / size_ml):

    status sealed           -> "sealed"   (regardless of ml)
    status finished         -> "empty"
    fraction == 0           -> "empty"
    fraction >= 7/8         -> "full"
    fraction >= 5/8         -> "¾"
    fraction >= 3/8         -> "½"
    0 < fraction < 3/8      -> "¼"

Integer arithmetic only, so boundaries are exact.
"""

SEALED = "sealed"
FULL = "full"
THREE_QUARTERS = "¾"
HALF = "½"
QUARTER = "¼"
EMPTY = "empty"

FILL_LABELS = [SEALED, FULL, THREE_QUARTERS, HALF, QUARTER, EMPTY]


def fill_label(status: str, remaining_ml: int, size_ml: int) -> str:
    if status == "sealed":
        return SEALED
    if status == "finished" or not size_ml or remaining_ml <= 0:
        return EMPTY
    eighths = remaining_ml * 8
    if eighths >= size_ml * 7:
        return FULL
    if eighths >= size_ml * 5:
        return THREE_QUARTERS
    if eighths >= size_ml * 3:
        return HALF
    return QUARTER
