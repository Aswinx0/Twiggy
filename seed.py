"""Create tables and load the dataset. Run: python seed.py   (safe to run twice)"""
import asyncio, glob, json, os
from decimal import Decimal

import asyncpg
from dotenv import load_dotenv

load_dotenv()
ROOT = os.path.dirname(os.path.abspath(__file__))


def _load(name: str):
    matches = glob.glob(os.path.join(ROOT, "data", "**", name), recursive=True)
    if not matches:
        raise FileNotFoundError(f"{name} not found under data/")
    with open(matches[0], encoding="utf-8") as f:
        return json.load(f)


async def ensure_schema(pool):
    with open(os.path.join(ROOT, "schema.sql"), encoding="utf-8") as f:
        await pool.execute(f.read())


async def seed(pool):
    restaurants, dishes = _load("restaurants.json"), _load("dishes.json")
    async with pool.acquire() as conn, conn.transaction():
        await conn.executemany(
            """INSERT INTO restaurants (id,name,city,cuisine,description,lat,lng,rating,open_hours,is_open,price_band)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10,$11) ON CONFLICT (id) DO NOTHING""",
            [(r["id"], r["name"], r["city"], r["cuisine"], r["description"], r["lat"], r["lng"],
              Decimal(str(r["rating"])), r["open_hours"], r["is_open"], r["price_band"]) for r in restaurants])
        await conn.executemany(
            """INSERT INTO dishes (id,restaurant_id,name,veg_type,jain_friendly,spice_level,allergens,price,prep_minutes,rating)
               VALUES ($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) ON CONFLICT (id) DO NOTHING""",
            [(d["id"], d["restaurant_id"], d["name"], d["veg_type"], d["jain_friendly"], d["spice_level"],
              d["allergens"], d["price"], d["prep_minutes"], Decimal(str(d["rating"]))) for d in dishes])


async def ensure_ready(pool):
    """Called on app start: create tables, and seed if the restaurants table is empty."""
    await ensure_schema(pool)
    if await pool.fetchval("SELECT count(*) FROM restaurants") == 0:
        await seed(pool)


async def main():
    pool = await asyncpg.create_pool(os.environ["DATABASE_URL"], statement_cache_size=0)
    await ensure_schema(pool)
    await seed(pool)
    print("restaurants:", await pool.fetchval("SELECT count(*) FROM restaurants"), "(expect 120)")
    print("dishes:     ", await pool.fetchval("SELECT count(*) FROM dishes"), "(expect 3000)")
    await pool.close()


if __name__ == "__main__":
    asyncio.run(main())