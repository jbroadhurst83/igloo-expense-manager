"""Category suggestions using only categories that exist in the user's Perk account."""
from __future__ import annotations

from typing import Optional

from .models import FormOptions
from .store import Store

# merchant keyword -> words to look for in live category names (illustrative, not company data)
KEYWORDS: list[tuple[tuple[str, ...], tuple[str, ...]]] = [
    (("uber", "didi", "ola ", "taxi", "cab", "13cabs", "lyft"), ("taxi", "transport")),
    (("hotel", "motel", "inn", "resort", "airbnb", "ibis", "novotel", "hilton", "marriott"), ("accommodation", "hotel")),
    (("parking", "wilson", "secure park", "care park"), ("parking",)),
    (("petrol", "fuel", "shell", "bp ", "ampol", "caltex", "7-eleven", "united petroleum"), ("fuel", "petrol")),
    (("qantas", "virgin", "jetstar", "rex ", "airline", "airways"), ("flight", "air")),
    (("bunnings", "jaycar", "officeworks", "hardware"), ("hardware", "equipment", "materials", "consumables")),
    (("hertz", "avis", "budget", "europcar", "thrifty", "car hire", "car rental"), ("car",)),
    (("cafe", "coffee", "bakery", "quickshots"), ("breakfast", "lunch", "meal")),
    (("restaurant", "bistro", "grill", "pizza", "sushi", "kitchen", "bar ", "pub", "hotel bar"), ("dinner", "lunch", "meal")),
]


def suggest(merchant: str, fo: Optional[FormOptions], store: Optional[Store] = None, current: str = "") -> Optional[str]:
    """Category id to suggest, or None. Learned preferences win over keywords."""
    if not fo or not fo.categories or not merchant:
        return None
    valid = {c.id for c in fo.categories}
    if store:
        learned = store.preferred_category(merchant)
        if learned in valid:
            return learned
    m = f" {merchant.lower()} "
    prefix = ""
    if current:
        name = fo.name_of("categories", current)
        prefix = name.split(" - ")[0].lower() if " - " in name else ""
    for merchant_words, category_words in KEYWORDS:
        if any(w in m for w in merchant_words):
            matches = [c for c in fo.categories if any(cw in c.name.lower() for cw in category_words)]
            if prefix:
                same = [c for c in matches if c.name.lower().startswith(prefix)]
                matches = same or matches
            if matches:
                return matches[0].id
    return None
