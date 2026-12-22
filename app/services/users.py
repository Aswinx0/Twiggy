from .. import db
from ..constants import CITY_CENTRES, DIETS
from ..guardrails import normalize_allergens, normalize_city


class ProfileError(ValueError):
    pass


def _clean_profile(diet, allergens, city, budget):
    if diet not in DIETS:
        raise ProfileError(f"diet must be one of {sorted(DIETS)}")
    c = normalize_city(city)
    if not c:
        raise ProfileError(f"city must be one of {sorted(CITY_CENTRES)}")
    if budget is not None and budget <= 0:
        raise ProfileError("budget must be positive")
    return diet, normalize_allergens(allergens), c, budget


def _row(r) -> dict | None:
    if not r:
        return None
    u = dict(r)
    u["id"] = str(u["id"])
    u["allergens"] = list(u["allergens"])
    return u


async def create_user(*, email, password_hash, name=None, address=None, city, diet,
                      allergens=(), budget=500, lat=None, lng=None) -> str:
    diet, allergens, city, budget = _clean_profile(diet, allergens, city, budget)
    try:
        row = await db.pool.fetchrow(
            """INSERT INTO users(email,password_hash,name,address,city,lat,lng,diet,allergens,budget)
               VALUES($1,$2,$3,$4,$5,$6,$7,$8,$9,$10) RETURNING id""",
            email.lower().strip(), password_hash, name, address, city, lat, lng, diet, allergens, budget or 500)
    except Exception as e:
        if "unique" in str(e).lower():
            raise ProfileError("email already registered")
        raise
    return str(row["id"])


async def get_user(user_id: str) -> dict | None:
    return _row(await db.pool.fetchrow("SELECT * FROM users WHERE id=$1", user_id))


async def get_user_by_email(email: str) -> dict | None:
    return _row(await db.pool.fetchrow("SELECT * FROM users WHERE email=$1", email.lower().strip()))


async def update_profile(user_id: str, *, name=None, address=None, city=None, diet=None,
                         allergens=None, budget=None) -> dict:
    u = await get_user(user_id)
    diet, allergens_n, city_n, budget_n = _clean_profile(
        diet or u["diet"], allergens if allergens is not None else u["allergens"],
        city or u["city"], budget if budget is not None else u["budget"])
    await db.pool.execute(
        "UPDATE users SET name=$2,address=$3,city=$4,diet=$5,allergens=$6,budget=$7 WHERE id=$1",
        user_id, name if name is not None else u["name"], address if address is not None else u["address"],
        city_n, diet, allergens_n, budget_n)
    return await get_user(user_id)


def public_profile(u: dict) -> dict:
    return {"diet": u["diet"], "allergens": u["allergens"], "city": u["city"],
            "budget": u["budget"], "address": u["address"] or f"{u['city']} (city centre)"}