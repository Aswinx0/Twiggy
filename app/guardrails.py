from .constants import ALLERGEN_ALIASES, VALID_ALLERGENS

def normalize_allergens(raw: list[str]) -> set[str]:
    out = set()
    for a in raw:
        a = a.strip().lower().replace("-", " ")
        if a in VALID_ALLERGENS:
            out.add(a)
        elif a in ALLERGEN_ALIASES:
            out |= ALLERGEN_ALIASES[a]
        else:
            out.add(a.replace(" ", "_"))   # unknown: keep it, still compared
    return out

def check_dish(user, dish, restaurant):
    """Return (ok, reason). The single rule used by search, cart, preview and place."""
    banned = normalize_allergens(list(user["allergens"]))
    hit = banned & set(dish["allergens"])
    if hit:
        return False, f"Contains {', '.join(sorted(hit))}, which you're allergic to"

    diet, vt = user["diet"], dish["veg_type"]
    if diet == "veg" and vt != "veg":
        return False, "Not vegetarian"
    if diet == "eggetarian" and vt == "nonveg":
        return False, "Contains meat"
    if diet == "jain" and not dish["jain_friendly"]:
        return False, "Not Jain-friendly"

    if not restaurant["is_open"]:
        return False, "Restaurant is closed"
    return True, None