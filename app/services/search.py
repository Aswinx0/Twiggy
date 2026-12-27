import re
from collections import Counter
from decimal import Decimal

from .. import db
from ..geo import travel_minutes, user_location
from ..guardrails import check_dish, safe_text

DISH_SQL = """
SELECT d.id, d.restaurant_id, d.name, d.veg_type, d.jain_friendly, d.spice_level, d.allergens,
       d.price, d.prep_minutes, d.rating,
       r.name AS restaurant_name, r.city AS r_city, r.cuisine AS r_cuisine, r.lat AS r_lat, r.lng AS r_lng,
       r.is_open AS r_is_open, r.rating AS r_rating
FROM dishes d JOIN restaurants r ON r.id = d.restaurant_id
"""

STOP = {"food", "dish", "dishes", "something", "some", "a", "an", "the", "for", "me", "i", "want", "please",
        "get", "order", "and", "with", "under", "in", "of", "to", "nice", "good", "meal", "lunch", "dinner",
        "jain", "vegetarian", "nonveg", "light", "healthy", "tasty", "yummy", "spicy", "cheap", "quick",
        "fast", "hot"}

def f(x):
    return float(x) if isinstance(x, Decimal) else x


def dish_view(row, loc) -> dict:
    travel = travel_minutes(loc[0], loc[1], row["r_lat"], row["r_lng"])
    return {
        "dish_id": row["id"], "name": safe_text(row["name"]), "restaurant_id": row["restaurant_id"],
        "restaurant_name": safe_text(row["restaurant_name"]), "cuisine": row["r_cuisine"],
        "price": row["price"], "veg_type": row["veg_type"], "jain_friendly": row["jain_friendly"],
        "spice_level": row["spice_level"], "allergens": list(row["allergens"]),
        "rating": f(row["rating"]), "restaurant_rating": f(row["r_rating"]),
        "prep_minutes": row["prep_minutes"], "eta_minutes": row["prep_minutes"] + travel,
    }


def _tokens(query):
    return [t for t in re.findall(r"[a-z0-9]+", (query or "").lower()) if t not in STOP]


def _matches(tokens, text) -> bool:
    words = set(re.findall(r"[a-z0-9]+", text.lower()))
    for t in tokens:
        stem = t[:-1] if t.endswith("s") and len(t) > 3 else t
        if not (t in words or stem in words or (len(t) >= 4 and any(w.startswith(t) for w in words))):
            return False
    return True


async def search_dishes(user, *, query=None, cuisine=None, veg_only=False, max_price=None, min_rating=None,
                        max_eta=None, min_spice=None, max_spice=None):
    """Returns (dishes, excluded_by_profile). Only the user's city, only open restaurants."""
    rows = await db.pool.fetch(DISH_SQL + " WHERE r.city=$1 AND r.is_open=true", user["city"])
    loc, toks = user_location(user), _tokens(query)
    out, excluded = [], Counter()
    for row in rows:
        # cheap filters first
        if cuisine and cuisine.lower() not in row["r_cuisine"].lower():
            continue
        if veg_only and row["veg_type"] != "veg":
            continue
        if max_price is not None and row["price"] > max_price:
            continue
        if min_rating is not None and f(row["rating"]) < min_rating:
            continue
        if min_spice is not None and row["spice_level"] < min_spice:
            continue
        if max_spice is not None and row["spice_level"] > max_spice:
            continue
        if toks and not _matches(toks, f'{row["name"]} {row["restaurant_name"]} {row["r_cuisine"]}'):
            continue
        v = dish_view(row, loc)
        if max_eta is not None and v["eta_minutes"] > max_eta:
            continue
        # the safety rule
        ok, reason = check_dish(user, row, {"is_open": row["r_is_open"]})
        if not ok:
            excluded[reason] += 1
            continue
        out.append(v)
    out.sort(key=lambda d: (-d["rating"], d["price"]))
    return out, dict(excluded)


async def search_restaurants(user, *, limit=5, dishes_per_restaurant=3, **filters):
    dishes, excluded = await search_dishes(user, **filters)
    groups: dict[str, list] = {}
    for d in dishes:
        groups.setdefault(d["restaurant_id"], []).append(d)
    res = [{
        "restaurant_id": rid, "name": ds[0]["restaurant_name"], "cuisine": ds[0]["cuisine"],
        "rating": ds[0]["restaurant_rating"], "best_eta_minutes": min(x["eta_minutes"] for x in ds),
        "matching_dishes": len(ds), "dishes": ds[:dishes_per_restaurant],
    } for rid, ds in groups.items()]
    res.sort(key=lambda r: (-r["rating"], r["best_eta_minutes"]))
    return res[:limit], excluded


async def get_menu(user, restaurant_id: str, include_unsuitable=False):
    r = await db.pool.fetchrow("SELECT * FROM restaurants WHERE id=$1", restaurant_id)
    if not r:
        return None
    rows = await db.pool.fetch(DISH_SQL + " WHERE d.restaurant_id=$1 ORDER BY d.name, d.price", restaurant_id)
    loc = user_location(user)
    items, hidden = [], 0
    for row in rows:
        ok, reason = check_dish(user, row, {"is_open": row["r_is_open"]})
        v = dish_view(row, loc)
        if ok:
            items.append(v)
        else:
            hidden += 1
            if include_unsuitable:
                items.append({**v, "unsuitable_reason": reason})
    restaurant = {"restaurant_id": r["id"], "name": safe_text(r["name"]), "city": r["city"],
                  "cuisine": r["cuisine"], "rating": f(r["rating"]), "is_open": r["is_open"],
                  "delivers_to_your_city": r["city"] == user["city"]}
    return restaurant, items, hidden