from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def proof(value):
    """118.40 -> "118.4", 90.00 -> "90", None -> ""."""
    if value is None or value == "":
        return ""
    return f"{Decimal(value).normalize():f}"


@register.inclusion_tag("inventory/_quick_controls.html", takes_context=True)
def quick_controls(context, bottle, view):
    """Fill and status buttons for one bottle (#7).

    `view` says what the response swaps: "shelf" (detail card) or "row" (list row).
    Which buttons are enabled comes from inventory.rules, as in the bottle form.
    """
    from inventory import rules
    from inventory.models import Bottle

    is_open = bottle.status == Bottle.Status.OPEN
    label = bottle.fill_label
    previous = rules.snapshot(bottle)
    target = f"#bottle-{bottle.pk}" if view == "row" else "#shelf"
    return {
        "bottle": bottle,
        "view": view,
        "target": target,
        "can_fill": is_open,
        "fills": [
            {"key": key, "label": lab, "pressed": is_open and label == lab}
            for key, (_q, lab) in rules.FILL_LEVELS.items()
        ],
        "statuses": [
            {
                "value": value,
                "label": text,
                "pressed": bottle.status == value,
                "error": rules.status_change_error(previous, value),
            }
            for value, text in Bottle.Status.choices
        ],
        "next": context.get("quick_next") or context["request"].get_full_path(),
        "error": context.get("quick_error"),
        "notes": context.get("quick_notes") or [],
        "csrf_token": context.get("csrf_token"),
    }
