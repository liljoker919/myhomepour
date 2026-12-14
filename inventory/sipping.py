"""Sipping-only defaults: bottles too good to mix, matched by product name."""

import re
from dataclasses import dataclass, field

from core.text import normalize_name
from inventory.models import Bottle

#: (label, regexes that must ALL match the normalized product name or category slug)
SIPPING_DEFAULTS = [
    ("Willett rye", [r"\bwillett\b", r"\brye\b"]),
    ("Elijah Craig 18", [r"\belijah craig 18\b"]),
    ("Macallan 15", [r"\bmacallan 15\b"]),
    ("Macallan 18", [r"\bmacallan 18\b"]),
]


@dataclass
class SippingReport:
    matched: list[tuple[str, Bottle, bool]] = field(default_factory=list)  # rule, bottle, changed
    unmatched_rules: list[str] = field(default_factory=list)

    @property
    def changed(self) -> int:
        return sum(1 for *_, changed in self.matched if changed)


def _haystack(bottle: Bottle) -> str:
    return f"{normalize_name(bottle.product.name)} {bottle.product.category.slug}"


def apply_sipping_defaults(household, *, dry_run: bool = False) -> SippingReport:
    report = SippingReport()
    bottles = list(
        Bottle.objects.filter(household=household)
        .select_related("product__category", "pick_details")
        .order_by("product__name", "id")
    )
    hit_rules = set()
    for bottle in bottles:
        rule = next(
            (
                label
                for label, patterns in SIPPING_DEFAULTS
                if all(re.search(rx, _haystack(bottle)) for rx in patterns)
            ),
            None,
        )
        if rule is None and bottle.is_pick:
            rule = "store pick"
        if rule is None:
            continue
        hit_rules.add(rule)
        changed = not bottle.sipping_only
        if changed and not dry_run:
            Bottle.objects.filter(pk=bottle.pk).update(sipping_only=True)
        report.matched.append((rule, bottle, changed))
    report.unmatched_rules = [label for label, _ in SIPPING_DEFAULTS if label not in hit_rules]
    return report
