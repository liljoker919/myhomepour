from decimal import Decimal

from django import template

register = template.Library()


@register.filter
def proof(value):
    """118.40 -> "118.4", 90.00 -> "90", None -> ""."""
    if value is None or value == "":
        return ""
    return f"{Decimal(value).normalize():f}"
