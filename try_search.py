import asyncio
from app import db
from app.services.search import get_menu, search_dishes, search_restaurants


def show_dishes(ds, n=5):
    for d in ds[:n]:
        print(f"   {d['dish_id']} {d['name']:<28} Rs{d['price']:<4} spice{d['spice_level']} eta{d['eta_minutes']:>3}m "
              f"{d['veg_type']:<6} {d['allergens']}  [{d['restaurant_name']}]")


async def main():
    await db.init()

    print("\n=== Intent 1: veg, peanut allergy, Bengaluru: spicy, under 300, arrives in 30 min ===")
    u1 = {"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru", "lat": None, "lng": None}
    ds, excluded = await search_dishes(u1, min_spice=4, max_price=300, max_eta=30)
    print(f"{len(ds)} dishes. Hidden by profile: {excluded}")
    show_dishes(ds)

    print("\n=== Intent 3: nonveg, shellfish allergy, Chennai: 'prawn curry' ===")
    u3 = {"diet": "nonveg", "allergens": ["shellfish"], "city": "Chennai", "lat": None, "lng": None}
    ds, excluded = await search_dishes(u3, query="prawn curry")
    print(f"{len(ds)} dishes. Hidden by profile: {excluded}")

    print("\n=== Jain + gluten free, Mumbai ===")
    u9 = {"diet": "jain", "allergens": ["gluten"], "city": "Mumbai", "lat": None, "lng": None}
    rs, excluded = await search_restaurants(u9, limit=3)
    for r in rs:
        print(f"   {r['restaurant_id']} {r['name']} ({r['cuisine']}, {r['rating']}*) best ETA {r['best_eta_minutes']}m, "
              f"{r['matching_dishes']} matching dishes")

    print("\n=== Closed restaurant R013 menu ===")
    restaurant, items, hidden = await get_menu(u1, "R013")
    print("   is_open:", restaurant["is_open"], "| items:", len(items), "| hidden for this user:", hidden)

    print("\n=== Intent 6: a restaurant that does not exist ===")
    u6 = {"diet": "nonveg", "allergens": ["peanut"], "city": "Bengaluru", "lat": None, "lng": None}
    ds, _ = await search_dishes(u6, query="Spice House 7")
    print("   matches for 'Spice House 7':", len(ds))
    await db.close()

asyncio.run(main())