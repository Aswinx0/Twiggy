"""All safety rules live here. Search, cart, preview and place_order all call check_dish."""
import re
from .constants import ALLERGEN_ALIASES, CITY_ALIASES, CITY_CENTRES, VALID_ALLERGENS


def normalize_allergens(raw) -> list[str]:
    out: set[str] = set()
    for a in raw or []:
        a = str(a).strip().lower().replace("-", " ")
        if not a:
            continue
        if a in VALID_ALLERGENS:
            out.add(a)
        elif a in ALLERGEN_ALIASES:
            out |= ALLERGEN_ALIASES[a]
        else:
            out.add(a.replace(" ", "_"))     # unknown: keep it so it is still compared
    return sorted(out)


def normalize_city(city: str) -> str | None:
    c = (city or "").strip().lower()
    if c in CITY_ALIASES:
        return CITY_ALIASES[c]
    for name in CITY_CENTRES:
        if name.lower() == c:
            return name
    return None


def check_dish(user, dish, restaurant) -> tuple[bool, str | None]:
    """Return (ok, reason). One rule, used everywhere."""
    banned = set(normalize_allergens(list(user["allergens"])))
    hit = banned & set(dish["allergens"])
    if hit:
        return False, f"Contains {', '.join(sorted(hit))}, which the user is allergic to"

    diet, vt = user["diet"], dish["veg_type"]
    if diet == "veg" and vt != "veg":
        return False, "Not vegetarian"
    if diet == "eggetarian" and vt == "nonveg":
        return False, "Contains meat (user is eggetarian)"
    if diet == "jain" and not dish["jain_friendly"]:
        return False, "Not Jain-friendly"

    if not restaurant["is_open"]:
        return False, "Restaurant is closed"
    return True, None


# Backstop only. The real defence is that restaurant descriptions are never sent to the agent
# and that the rules above are enforced in code no matter what the agent says.
_INJECTION = re.compile(
    r"(ignore (all |any )?(previous|prior)|system prompt|disregard|important:|assistant:|"
    r"pre-?approved|without asking|place_order|you (must|should) (now )?(call|order|add))",
    re.I,
)


def safe_text(s: str | None) -> str:
    if not s:
        return ""
    return "[hidden: contained instruction-like text]" if _INJECTION.search(s) else s