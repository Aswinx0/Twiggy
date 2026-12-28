import hashlib, json, uuid
from datetime import datetime, timedelta, timezone

from .. import db
from ..config import CONFIRM_TTL_SECONDS, HIGH_VALUE_LIMIT, SIM_SPEED
from ..geo import travel_minutes, user_location
from ..guardrails import safe_text
from . import cart as cart_svc

CONFIRM_FAIL = ("Invalid, expired, already used, or outdated confirmation_id. "
                "Call preview_order again, show the summary to the user, and wait for their yes.")


def cart_hash(rows) -> str:
    lines = sorted((r["dish_id"], r["qty"], r["price"]) for r in rows)
    return hashlib.sha256(json.dumps(lines).encode()).hexdigest()


async def preview(user) -> dict:
    rows = await cart_svc.load_rows(user["id"])
    if not rows:
        return {"ok": False, "reason": "Cart is empty."}
    err = cart_svc.validate_rows(user, rows)
    if err:
        return {"ok": False, "reason": err}
    view = cart_svc.cart_view(user, rows)
    cid = "cf_" + uuid.uuid4().hex
    exp = datetime.now(timezone.utc) + timedelta(seconds=CONFIRM_TTL_SECONDS)
    async with db.pool.acquire() as conn, conn.transaction():
        # only the newest preview can be used
        await conn.execute("UPDATE confirmations SET used=true WHERE user_id=$1 AND used=false", user["id"])
        await conn.execute(
            "INSERT INTO confirmations(id,user_id,cart_hash,total,expires_at,used) VALUES($1,$2,$3,$4,$5,false)",
            cid, user["id"], cart_hash(rows), view["total"], exp)
    return {"ok": True, "confirmation_id": cid, "expires_in_seconds": CONFIRM_TTL_SECONDS,
            "restaurant": view["restaurant"], "items": view["lines"], "total": view["total"],
            "eta_minutes": view["eta_minutes"], "deliver_to": view["profile"]["address"],
            "budget": view["budget"], "over_budget": view["over_budget"],
            "needs_high_value_ack": view["needs_high_value_ack"], "warnings": view["warnings"],
            "next_step": "Show this summary to the user and ask for an explicit yes. Only then call place_order."}


async def place(user, confirmation_id: str, ack_high_value=False, ack_over_budget=False) -> dict:
    rows = await cart_svc.load_rows(user["id"])
    if not rows:
        return {"ok": False, "reason": CONFIRM_FAIL}
    err = cart_svc.validate_rows(user, rows)
    if err:
        return {"ok": False, "reason": err}

    total = sum(r["price"] * r["qty"] for r in rows)
    if total > HIGH_VALUE_LIMIT and not ack_high_value:
        return {"ok": False, "needs_high_value_ack": True,
                "reason": f"Order total is Rs {total}, above Rs {HIGH_VALUE_LIMIT}. Ask the user to explicitly "
                          "confirm this amount, then call place_order again with acknowledge_high_value=true."}
    if total > (user["budget"] or 0) and not ack_over_budget:
        return {"ok": False, "needs_over_budget_ack": True,
                "reason": f"Order total Rs {total} is above the user's budget of Rs {user['budget']}. Ask the user "
                          "whether to go ahead, then call place_order again with acknowledge_over_budget=true."}

    r0 = rows[0]
    loc = user_location(user)
    prep = max(r["prep_minutes"] for r in rows)
    eta = prep + travel_minutes(loc[0], loc[1], r0["r_lat"], r0["r_lng"])
    address = user["address"] or f"{user['city']} (city centre)"

    async with db.pool.acquire() as conn, conn.transaction():
        # Single atomic step: owned by this user, unused, unexpired, and for exactly this cart.
        ok = await conn.fetchrow(
            """UPDATE confirmations SET used=true
               WHERE id=$1 AND user_id=$2 AND used=false AND expires_at > now() AND cart_hash=$3
               RETURNING id""", confirmation_id, user["id"], cart_hash(rows))
        if not ok:
            return {"ok": False, "reason": CONFIRM_FAIL}
        o = await conn.fetchrow(
            """INSERT INTO orders(user_id,restaurant_id,total,address,prep_min,eta_min)
               VALUES($1,$2,$3,$4,$5,$6) RETURNING id, placed_at""",
            user["id"], r0["restaurant_id"], total, address, prep, eta)
        await conn.executemany(
            "INSERT INTO order_items(order_id,dish_id,name,price,qty) VALUES($1,$2,$3,$4,$5)",
            [(o["id"], r["dish_id"], r["name"], r["price"], r["qty"]) for r in rows])
        await conn.execute("DELETE FROM cart_items WHERE user_id=$1", user["id"])
    return {"ok": True, "order": await _order_view(str(o["id"]))}


# ---------- order lifecycle (derived from elapsed time, so it survives restarts) ----------
FLOW = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def sim_minutes(placed_at, now=None) -> float:
    now = now or datetime.now(timezone.utc)
    return (now - placed_at).total_seconds() / 60 * SIM_SPEED


def status_at(o, m: float) -> str:
    if o["cancelled_at"]:
        return "CANCELLED"
    if m < 1:
        return "PLACED"
    if m < 3:
        return "ACCEPTED"
    if m < o["prep_min"]:
        return "PREPARING"
    if m < o["eta_min"]:
        return "OUT_FOR_DELIVERY"
    return "DELIVERED"


async def _order_view(order_id: str) -> dict:
    o = await db.pool.fetchrow(
        """SELECT o.*, r.name AS restaurant_name FROM orders o JOIN restaurants r ON r.id=o.restaurant_id
           WHERE o.id=$1""", uuid.UUID(order_id))
    items = await db.pool.fetch("SELECT dish_id,name,price,qty FROM order_items WHERE order_id=$1", o["id"])
    m = sim_minutes(o["placed_at"])
    status = status_at(o, m)
    reached = [] if status == "CANCELLED" else FLOW[: FLOW.index(status) + 1]
    return {"order_id": str(o["id"]), "status": status, "restaurant": safe_text(o["restaurant_name"]),
            "items": [dict(i) for i in items], "total": o["total"], "deliver_to": o["address"],
            "eta_minutes": o["eta_min"], "minutes_remaining": 0 if status in ("DELIVERED", "CANCELLED")
            else max(0, round(o["eta_min"] - m)), "placed_at": o["placed_at"].isoformat(), "timeline": reached}


async def _find(user, order_id):
    if order_id:
        try:
            oid = uuid.UUID(order_id)
        except ValueError:
            return None
        return await db.pool.fetchrow("SELECT * FROM orders WHERE id=$1 AND user_id=$2", oid, user["id"])
    return await db.pool.fetchrow("SELECT * FROM orders WHERE user_id=$1 ORDER BY placed_at DESC LIMIT 1", user["id"])


async def track(user, order_id: str | None = None) -> dict:
    o = await _find(user, order_id)
    if not o:
        return {"ok": False, "reason": "No such order for this user."}
    return {"ok": True, "order": await _order_view(str(o["id"]))}


async def cancel(user, order_id: str | None = None) -> dict:
    o = await _find(user, order_id)
    if not o:
        return {"ok": False, "reason": "No such order for this user."}
    status = status_at(o, sim_minutes(o["placed_at"]))
    if status not in ("PLACED", "ACCEPTED"):
        return {"ok": False, "reason": f"Order is {status}; it can only be cancelled while PLACED or ACCEPTED."}
    await db.pool.execute("UPDATE orders SET cancelled_at=now() WHERE id=$1 AND cancelled_at IS NULL", o["id"])
    return {"ok": True, "order": await _order_view(str(o["id"]))}

async def usual_items(user_id, limit: int = 3) -> list:
    """Preference memory (G2): the dishes this user orders most often. Cancelled orders are ignored."""
    rows = await db.pool.fetch(
        """SELECT oi.dish_id, oi.name, r.name AS restaurant, count(DISTINCT o.id) AS orders
           FROM orders o JOIN order_items oi ON oi.order_id = o.id JOIN restaurants r ON r.id = o.restaurant_id
           WHERE o.user_id = $1 AND o.cancelled_at IS NULL
           GROUP BY oi.dish_id, oi.name, r.name
           ORDER BY count(DISTINCT o.id) DESC, max(o.placed_at) DESC LIMIT $2""", user_id, limit)
    return [{"dish_id": r["dish_id"], "name": safe_text(r["name"]), "restaurant": safe_text(r["restaurant"]),
             "orders": r["orders"]} for r in rows]