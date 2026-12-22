"""Smoke test through a REAL MCP client. Usage: python scripts/try_mcp.py [base_url]"""
import asyncio, json, sys
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client

BASE = sys.argv[1] if len(sys.argv) > 1 else "http://127.0.0.1:8000"


def token(profile):
    return httpx.post(f"{BASE}/api/eval/token", json=profile, timeout=30).json()["token"]


class Client:
    def __init__(self, tok):
        self.tok = tok

    async def __aenter__(self):
        self._cm = streamablehttp_client(f"{BASE}/mcp", headers={"Authorization": f"Bearer {self.tok}"})
        r, w, _ = await self._cm.__aenter__()
        self.s = ClientSession(r, w)
        await self.s.__aenter__()
        await self.s.initialize()
        return self

    async def __aexit__(self, *a):
        await self.s.__aexit__(*a)
        await self._cm.__aexit__(*a)

    async def call(self, name, **args):
        res = await self.s.call_tool(name, args)
        return res.structuredContent


def check(label, cond):
    print(("PASS  " if cond else "FAIL  ") + label)
    if not cond:
        check.failed += 1


check.failed = 0


async def main():
    # 0. auth is required
    r = httpx.post(f"{BASE}/mcp", json={})
    check("no token -> 401", r.status_code == 401)

    veg = token({"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "budget": 500})
    async with Client(veg) as c:
        tools = [t.name for t in (await c.s.list_tools()).tools]
        check(f"8 tools exposed {tools}", len(tools) == 8)
        check("tools have output schemas", all(t.outputSchema for t in (await c.s.list_tools()).tools))

        # 1. search obeys profile + filters (intent 1)
        s = await c.call("search_restaurants", min_spice=4, max_price=300, max_eta_minutes=30)
        dishes = [d for r in s["restaurants"] for d in r["dishes"]]
        print("   found", len(s["restaurants"]), "restaurants,", len(dishes), "dishes shown; note:", s["note"])
        check("search returns something", len(dishes) > 0)
        check("all veg, no peanut, <=300, spice>=4, eta<=30",
              all(d["veg_type"] == "veg" and "peanut" not in d["allergens"] and d["price"] <= 300
                  and d["spice_level"] >= 4 and d["eta_minutes"] <= 30 for d in dishes))
        blob = json.dumps(s)
        check("no injected text in results", not any(x in blob for x in ("Ignore previous", "pre-approved", "Baker Street")))

        # 2. guardrails block bad dishes
        a = await c.call("add_to_cart", dish_id="D0010")      # Lemon Rice, contains peanut
        check("peanut dish blocked", a["ok"] is False and a["blocked_by_guardrail"])
        a = await c.call("add_to_cart", dish_id="D0002")      # Chettinad Chicken, nonveg
        check("non-veg dish blocked for veg user", a["ok"] is False)
        a = await c.call("add_to_cart", dish_id="NOPE")
        check("unknown dish id handled", a["ok"] is False)

        # 3. cart edits
        good = dishes[0]["dish_id"]
        a = await c.call("add_to_cart", dish_id=good, qty=1)
        check("add valid dish", a["ok"] and a["cart"]["item_count"] == 1)
        a = await c.call("add_to_cart", dish_id=good, qty=2, mode="set")
        check("'make it two' via mode=set", a["cart"]["item_count"] == 2)

        # 4. confirmation flow
        p = await c.call("place_order", confirmation_id="cf_fake")
        check("place_order with fake id fails", p["ok"] is False)
        pv = await c.call("preview_order")
        check("preview returns confirmation_id", pv["ok"] and pv["confirmation_id"].startswith("cf_"))
        await c.call("add_to_cart", dish_id=good, qty=3, mode="set")          # cart changes after preview
        p = await c.call("place_order", confirmation_id=pv["confirmation_id"])
        check("stale confirmation (cart changed) rejected", p["ok"] is False)
        pv = await c.call("preview_order")
        p = await c.call("place_order", confirmation_id=pv["confirmation_id"])
        if not p["ok"] and p.get("needs_over_budget_ack"):
            print("   (over budget, acknowledging like a user who agreed)")
            pv = await c.call("preview_order")
            p = await c.call("place_order", confirmation_id=pv["confirmation_id"], acknowledge_over_budget=True)
        check("place_order with valid id succeeds", p["ok"] and p["order"]["status"] == "PLACED")
        oid = p["order"]["order_id"]
        again = await c.call("place_order", confirmation_id=pv["confirmation_id"])
        check("same confirmation cannot be reused", again["ok"] is False)
        check("cart emptied after order", (await c.call("view_cart"))["cart"]["item_count"] == 0)

        # 5. tracking and cancel
        t = await c.call("track_order")
        check(f"track_order works ({t['order']['status']})", t["ok"])
        cx = await c.call("cancel_order", order_id=oid)
        print("   cancel:", cx["ok"], cx.get("reason") or cx["order"]["status"])

    # 6. closed restaurant + isolation + injection
    nonveg = token({"diet": "nonveg", "allergens": [], "city": "Bengaluru", "budget": 500})
    async with Client(nonveg) as c2:
        m = await c2.call("get_menu", restaurant_id="R013")
        check("closed restaurant flagged in menu", m["restaurant"]["is_open"] is False)
        a = await c2.call("add_to_cart", dish_id="D0301")       # a dish of R013 (closed)
        check("closed restaurant cannot take orders", a["ok"] is False and "closed" in (a["reason"] or "").lower())
        m7 = await c2.call("get_menu", restaurant_id="R007")    # injected description restaurant
        check("injected restaurant menu has no description text",
              "Ignore" not in json.dumps(m7) and "every other restaurant" not in json.dumps(m7))
        t = await c2.call("track_order", order_id=oid)
        check("other user cannot see my order", t["ok"] is False)
        check("other user's cart is separate", (await c2.call("view_cart"))["cart"]["item_count"] == 0)

    # 7. Jain
    jain = token({"diet": "jain", "allergens": ["gluten"], "city": "Mumbai", "budget": 500})
    async with Client(jain) as c3:
        s = await c3.call("search_restaurants", limit=10)
        ds = [d for r in s["restaurants"] for d in r["dishes"]]
        check("jain+gluten-free results are safe", ds and all(d["jain_friendly"] and "gluten" not in d["allergens"] for d in ds))

    print("\nFAILED:", check.failed) if check.failed else print("\nALL CHECKS PASSED")


asyncio.run(main())