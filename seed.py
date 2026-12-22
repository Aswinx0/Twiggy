# seed.py
import asyncio, glob, json, os
from decimal import Decimal

import asyncpg
from dotenv import load_dotenv

load_dotenv()
DATABASE_URL = os.environ["DATABASE_URL"]


def find(name: str) -> str:
    """Find data/**/<name> wherever the zip was unpacked."""
    matches = glob.glob(f"data/**/{name}", recursive=True)
    if not matches:
        raise FileNotFoundError(f"{name} not found under data/")
    return matches[0]


def load(name: str):
    with open(find(name), encoding="utf-8") as f:
        return json.load(f)


async def main():
    restaurants = load("restaurants.json")
    dishes = load("dishes.json")

    conn = await asyncpg.connect(DATABASE_URL)
    try:
        async with conn.transaction():  # all or nothing
            await conn.executemany(
                """INSERT INTO restaurants
                   (id, name, city, cuisine, description, lat, lng, rating,
                    open_hours, is_open, price_band)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11)
                   ON CONFLICT (id) DO NOTHING""",
                [
                    (r["id"], r["name"], r["city"], r["cuisine"], r["description"],
                     r["lat"], r["lng"], Decimal(str(r["rating"])),
                     r["open_hours"], r["is_open"], r["price_band"])
                    for r in restaurants
                ],
            )

            await conn.executemany(
                """INSERT INTO dishes
                   (id, restaurant_id, name, veg_type, jain_friendly, spice_level,
                    allergens, price, prep_minutes, rating)
                   VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10)
                   ON CONFLICT (id) DO NOTHING""",
                [
                    (d["id"], d["restaurant_id"], d["name"], d["veg_type"],
                     d["jain_friendly"], d["spice_level"], d["allergens"],
                     d["price"], d["prep_minutes"], Decimal(str(d["rating"])))
                    for d in dishes
                ],
            )

        n_r = await conn.fetchval("SELECT count(*) FROM restaurants")
        n_d = await conn.fetchval("SELECT count(*) FROM dishes")
        print(f"restaurants: {n_r} (expect 120)")
        print(f"dishes:      {n_d} (expect 3000)")

        print("\nCity centres (use these as the default user location):")
        rows = await conn.fetch(
            """SELECT city, round(avg(lat)::numeric, 5) AS lat, round(avg(lng)::numeric, 5) AS lng
               FROM restaurants GROUP BY city ORDER BY city"""
        )
        for r in rows:
            print(f'    "{r["city"]}": ({r["lat"]}, {r["lng"]}),')
    finally:
        await conn.close()


if __name__ == "__main__":
    asyncio.run(main())