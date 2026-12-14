"""Text helpers shared by the importer, seed commands and models."""

import re
import unicodedata

# "(4 oz)", "(375 ml)", "(1 L)", "(1.5 oz)"
SIZE_PAREN_RE = re.compile(
    r"\(\s*(?P<num>\d+(?:\.\d+)?)\s*(?P<unit>ml|l|liter|litre|oz|g|lb)\s*\)", re.IGNORECASE
)


def strip_accents(value: str) -> str:
    decomposed = unicodedata.normalize("NFKD", value)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def normalize_name(value: str) -> str:
    """Canonical form for matching names: 'Tippleman's Ginger-Honey Syrup (8 oz)'
    -> 'tipplemans ginger honey syrup'."""
    value = SIZE_PAREN_RE.sub(" ", value or "")
    value = strip_accents(value).lower()
    value = re.sub(r"['’`]", "", value)
    value = re.sub(r"[^a-z0-9]+", " ", value)
    return value.strip()
