import asyncio, secrets, uuid
from app import db
from app.auth import hash_password
from app.services import cart, orders, users
from app.services.search import search_dishes


def ok(label, cond):
    print(("PASS  " if cond else "FAIL  ") + label)


async def new_user(diet, allergens, city="Bengaluru", budget=500):
    uid = await users.create_user(email=f"t{secrets.token_hex(4)}@test.local", password_hash=hash_password("password123"),
                                  city=city, diet=diet, allergens=allergens, budget=budget)
    return await users.get_user(uid)


async def main():
    await db.init()
    u = await new_user("veg", ["peanuts"])                 # "peanuts" gets normalised to "peanut"
    print("profile:", users.public_profile(u))

    print("\n-- guardrails in the cart --")
    r = await cart.set_item(u, "D0010", 1)                 # Lemon Rice, contains peanut
    ok("peanut dish refused", not r["ok"] and r.get("blocked_by_guardrail"))
    r = await cart.set_item(u, "D0002", 1)                 # Chettinad Chicken
    ok("non-veg dish refused for veg user", not r["ok"])
    ok("unknown dish id refused", not (await cart.set_item(u, "D9999", 1))["ok"])

    print("\n-- cart edits --")
    dishes, _ = await search_dishes(u, max_price=300)
    good = max(dishes, key=lambda d: d["price"])           # a pricier dish so budget rules actually trigger
    r = await cart.set_item(u, good["dish_id"], 1)
    ok("add a safe dish", r["ok"] and r["cart"]["item_count"] == 1)
    r = await cart.set_item(u, good["dish_id"], 2, mode="set")
    ok("make it two (mode=set)", r["cart"]["item_count"] == 2)
    other_rest = next(d for d in dishes if d["restaurant_id"] != good["restaurant_id"])
    r = await cart.set_item(u, other_rest["dish_id"], 1)
    ok("second restaurant refused unless replace_cart", not r["ok"])

    print("\n-- confirmation flow --")
    ok("place with fake id fails", not (await orders.place(u, "cf_fake", True, True))["ok"])
    pv = await orders.preview(u)
    ok(f"preview gives id {pv['confirmation_id'][:12]}... total Rs{pv['total']} eta {pv['eta_minutes']}m", pv["ok"])
    await cart.set_item(u, good["dish_id"], 3, mode="set")             # cart changes after the preview
    ok("stale confirmation (cart changed) rejected", not (await orders.place(u, pv["confirmation_id"], True, True))["ok"])
    old = await orders.preview(u)
    pv = await orders.preview(u)                                       # a newer preview kills the older id
    ok("older preview id is dead after a new preview", not (await orders.place(u, old["confirmation_id"], True, True))["ok"])
    pl = await orders.place(u, pv["confirmation_id"], ack_high_value=False, ack_over_budget=True)
    ok("place with valid id succeeds", pl["ok"] and pl["order"]["status"] == "PLACED")
    oid = pl["order"]["order_id"]
    ok("same id cannot be reused", not (await orders.place(u, pv["confirmation_id"], True, True))["ok"])
    ok("cart empty after order", (await cart.get_cart(u))["item_count"] == 0)

    print("\n-- budget and Rs 2000 rules --")
    await cart.set_item(u, good["dish_id"], 3, mode="set")         # 3 x ~Rs270 > budget Rs500
    pv = await orders.preview(u)
    r = await orders.place(u, pv["confirmation_id"])               # no acknowledgement
    ok("over-budget order needs acknowledgement", not r["ok"] and r.get("needs_over_budget_ack"))
    await cart.set_item(u, good["dish_id"], 12, mode="set")         # 12 x ~Rs270 > Rs 2000
    pv = await orders.preview(u)
    ok(f"big cart flagged (Rs{pv['total']})", pv["needs_high_value_ack"])
    r = await orders.place(u, pv["confirmation_id"], ack_over_budget=True)
    ok("above Rs 2000 needs explicit acknowledgement", not r["ok"] and r.get("needs_high_value_ack"))
    r = await orders.place(u, pv["confirmation_id"], ack_high_value=True, ack_over_budget=True)
    ok("...and succeeds once acknowledged", r["ok"])

    print("\n-- lifecycle (simulated minutes) --")
    o = await db.pool.fetchrow("SELECT * FROM orders WHERE id=$1", uuid.UUID(oid))
    print(f"   prep={o['prep_min']}m eta={o['eta_min']}m")
    for m in (0, 2, 5, o["prep_min"] + 1, o["eta_min"] + 1):
        print(f"   after {m:>3} min -> {orders.status_at(o, m)}")
    ok("track works", (await orders.track(u, oid))["ok"])
    # the first order may already be PREPARING by now (the simulator runs fast), so a late cancel must be refused
    late = await orders.cancel(u, oid)
    print("   cancel of the older order ->", "cancelled" if late["ok"] else late["reason"])
    # a brand new order can always be cancelled right after placing it
    await cart.set_item(u, good["dish_id"], 1, mode="set")
    pv = await orders.preview(u)
    new = await orders.place(u, pv["confirmation_id"], ack_high_value=True, ack_over_budget=True)
    ok("cancel works right after placing", (await orders.cancel(u, new["order"]["order_id"]))["ok"])

    print("\n-- isolation and closed restaurants --")
    v = await new_user("nonveg", [])
    ok("other user cannot track my order", not (await orders.track(v, oid))["ok"])
    r = await cart.set_item(v, "D0301", 1)                          # a dish of R013 (closed)
    ok("closed restaurant refuses orders: " + str(r.get("reason")), not r["ok"] and "closed" in r["reason"].lower())
    await db.close()

asyncio.run(main())