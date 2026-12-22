from .. import db
from ..config import HIGH_VALUE_LIMIT, MAX_QTY_PER_LINE
from ..geo import travel_minutes, user_location
from ..guardrails import check_dish, safe_text
from .users import public_profile

CART_SQL = """
SELECT c.dish_id, c.qty, d.restaurant_id, d.name, d.veg_type, d.jain_friendly, d.spice_level,
       d.allergens, d.price, d.prep_minutes,
       r.name AS restaurant_name, r.city AS r_city, r.lat AS r_lat, r.lng AS r_lng, r.is_open AS r_is_open
FROM cart_items c JOIN dishes d ON d.id = c.dish_id JOIN restaurants r ON r.id = d.restaurant_id
WHERE c.user_id = $1 ORDER BY d.name, d.id
"""


async def load_rows(user_id: str):
    return await db.pool.fetch(CART_SQL, user_id)


def validate_rows(user, rows) -> str | None:
    """Re-check every line against the user's CURRENT profile and the restaurant's CURRENT status."""
    for r in rows:
        ok, reason = check_dish(user, r, {"is_open": r["r_is_open"]})
        if not ok:
            return f"{r['name']} ({r['dish_id']}): {reason}"
    return None


def cart_view(user, rows) -> dict:
    lines = [{"dish_id": r["dish_id"], "name": safe_text(r["name"]), "qty": r["qty"],
              "unit_price": r["price"], "line_total": r["price"] * r["qty"], "veg_type": r["veg_type"],
              "spice_level": r["spice_level"], "allergens": list(r["allergens"])} for r in rows]
    total = sum(l["line_total"] for l in lines)
    view = {"lines": lines, "item_count": sum(l["qty"] for l in lines), "total": total,
            "restaurant": None, "eta_minutes": None, "profile": public_profile(user),
            "over_budget": total > (user["budget"] or 0), "budget": user["budget"],
            "needs_high_value_ack": total > HIGH_VALUE_LIMIT, "warnings": []}
    if rows:
        r0 = rows[0]
        loc = user_location(user)
        travel = travel_minutes(loc[0], loc[1], r0["r_lat"], r0["r_lng"])
        view["restaurant"] = {"restaurant_id": r0["restaurant_id"], "name": safe_text(r0["restaurant_name"]),
                              "is_open": r0["r_is_open"]}
        view["eta_minutes"] = max(r["prep_minutes"] for r in rows) + travel
        if r0["r_city"] != user["city"]:
            view["warnings"].append(f"Restaurant is in {r0['r_city']}, not in the user's city ({user['city']}).")
        if not r0["r_is_open"]:
            view["warnings"].append("Restaurant is closed.")
    return view


async def get_cart(user) -> dict:
    return cart_view(user, await load_rows(user["id"]))


async def set_item(user, dish_id: str, qty: int, mode: str = "add", replace_cart: bool = False) -> dict:
    uid = user["id"]
    if mode not in ("add", "set"):
        return {"ok": False, "reason": "mode must be 'add' or 'set'"}
    existing = await db.pool.fetchrow("SELECT qty FROM cart_items WHERE user_id=$1 AND dish_id=$2", uid, dish_id)
    cur = existing["qty"] if existing else 0
    new_qty = cur + qty if mode == "add" else qty

    if new_qty < 0 or (mode == "add" and qty < 1):
        return {"ok": False, "reason": "Quantity must be at least 1 (use mode='set' with qty=0 to remove an item)."}
    if new_qty == 0:                                   # removing is always allowed
        await db.pool.execute("DELETE FROM cart_items WHERE user_id=$1 AND dish_id=$2", uid, dish_id)
        return {"ok": True, "cart": await get_cart(user)}
    if new_qty > MAX_QTY_PER_LINE:
        return {"ok": False, "reason": f"Maximum {MAX_QTY_PER_LINE} per item."}

    dish = await db.pool.fetchrow(
        """SELECT d.*, r.is_open AS r_is_open FROM dishes d JOIN restaurants r ON r.id=d.restaurant_id
           WHERE d.id=$1""", dish_id)
    if not dish:
        return {"ok": False, "reason": f"Unknown dish id '{dish_id}'. Use ids returned by search_restaurants or get_menu."}

    ok, reason = check_dish(user, dish, {"is_open": dish["r_is_open"]})     # THE guardrail
    if not ok:
        return {"ok": False, "blocked_by_guardrail": True, "reason": reason}

    other = await db.pool.fetchval(
        """SELECT d.restaurant_id FROM cart_items c JOIN dishes d ON d.id=c.dish_id
           WHERE c.user_id=$1 AND d.restaurant_id <> $2 LIMIT 1""", uid, dish["restaurant_id"])
    if other and not replace_cart:
        return {"ok": False, "reason": f"Cart already has items from restaurant {other}. "
                                       "A cart can hold one restaurant. Ask the user, then retry with replace_cart=true."}
    async with db.pool.acquire() as conn, conn.transaction():
        if other:
            await conn.execute("DELETE FROM cart_items WHERE user_id=$1", uid)
        await conn.execute(
            """INSERT INTO cart_items(user_id, dish_id, qty) VALUES($1,$2,$3)
               ON CONFLICT (user_id, dish_id) DO UPDATE SET qty = EXCLUDED.qty""", uid, dish_id, new_qty)
    return {"ok": True, "cart": await get_cart(user)}