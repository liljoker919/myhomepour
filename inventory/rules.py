"""Status and fill-level rules, shared by the bottle form (#6) and the quick fill /
status controls (#7) so the two can never disagree.

remaining_ml is the source of truth for fill; these rules keep it consistent when the
size or status changes.
"""

from django.utils import timezone

from .models import Bottle

S = Bottle.Status
RESEAL_ERROR = "An opened bottle can't be resealed."
REOPENED_EMPTY_NOTE = (
    "Reopened with no fill level on record, so it shows as empty: "
    "set how much is left with the fill controls on the bottle page."
)


def snapshot(bottle):
    """The state rules compare against: None for a bottle that isn't saved yet."""
    if not bottle.pk:
        return None
    return {"status": bottle.status, "size_ml": bottle.size_ml, "opened_on": bottle.opened_on}


def status_change_error(previous, new_status):
    """A message if moving from `previous` (a snapshot) to `new_status` isn't allowed."""
    if previous is None or new_status != S.SEALED or previous["status"] == S.SEALED:
        return None
    was_opened = previous["status"] in (S.OPEN, S.FINISHED) or previous["opened_on"]
    return RESEAL_ERROR if was_opened else None


def apply_fill_rules(bottle, previous, *, today=None):
    """Make remaining_ml (and opened_on) consistent with bottle.status / size_ml.

    `previous` is snapshot() taken before the change (None for a new bottle).
    Call status_change_error() first: resealing is rejected, not handled here.
    Returns user-facing notes (e.g. reopened with an unknown fill level).
    """
    notes = []
    size = bottle.size_ml
    old_status = previous["status"] if previous else None
    if previous is None or bottle.status == S.SEALED:
        bottle.remaining_ml = size  # new bottles start full; sealed means full
    elif bottle.status == S.FINISHED:
        if old_status != S.FINISHED:
            bottle.remaining_before_finish = bottle.remaining_ml  # so it can be undone
        bottle.remaining_ml = 0
    elif old_status == S.FINISHED:
        if bottle.remaining_before_finish is not None:
            bottle.remaining_ml = min(bottle.remaining_before_finish, size)
        else:
            bottle.remaining_ml = 0
            notes.append(REOPENED_EMPTY_NOTE)
        bottle.remaining_before_finish = None
    else:
        bottle.remaining_ml = min(bottle.remaining_ml, size)

    opening = bottle.status == S.OPEN and (old_status is None or old_status == S.SEALED)
    if opening and not bottle.opened_on:
        bottle.opened_on = today or timezone.localdate()
    return notes


# ------------------------------------------------------------ quick controls (#7)

FILL_NOT_OPEN_ERROR = "Only an open bottle has a fill level to set. Open it first."

# key -> (quarters of the bottle, button label). Labels match inventory/fill.py.
FILL_LEVELS = {
    "full": (4, "full"),
    "three_quarters": (3, "¾"),
    "half": (2, "½"),
    "quarter": (1, "¼"),
    "empty": (0, "empty"),
}


def fill_level_ml(size_ml, level):
    """remaining_ml for a FILL_LEVELS key (rounded down: ¾ of 750 is 562)."""
    quarters, _label = FILL_LEVELS[level]
    return size_ml * quarters // 4


def set_fill(bottle, level):
    """Set remaining_ml to a FILL_LEVELS fraction. Returns an error, or None.

    Only for open bottles: a tap on a sealed bottle would open it, and opening
    can't be undone. Doesn't save.
    """
    if bottle.status != S.OPEN:
        return FILL_NOT_OPEN_ERROR
    previous = snapshot(bottle)
    bottle.remaining_ml = fill_level_ml(bottle.size_ml, level)
    apply_fill_rules(bottle, previous)
    return None


def change_status(bottle, new_status, *, today=None):
    """Move to new_status with the same rules as the form. Returns (error, notes).

    On error the bottle is left unchanged. Doesn't save.
    """
    previous = snapshot(bottle)
    if error := status_change_error(previous, new_status):
        return error, []
    bottle.status = new_status
    return None, apply_fill_rules(bottle, previous, today=today)
