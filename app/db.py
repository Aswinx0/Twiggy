import asyncpg
from .config import DATABASE_URL

pool: asyncpg.Pool | None = None


async def init():
    global pool
    # statement_cache_size=0 keeps it working behind Neon's pooled connection
    pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5, statement_cache_size=0)


async def close():
    if pool:
        await pool.close()