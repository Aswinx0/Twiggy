import contextvars, hashlib, secrets
from argon2 import PasswordHasher
from . import db

# The MCP middleware sets this per request; tools read it to know who is calling.
current_user_id: contextvars.ContextVar[str | None] = contextvars.ContextVar("current_user_id", default=None)

_ph = PasswordHasher()


def hash_password(password: str) -> str:
    return _ph.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return _ph.verify(password_hash, password)
    except Exception:
        return False


def _digest(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


async def issue_token(user_id) -> str:
    token = secrets.token_hex(32)
    await db.pool.execute("INSERT INTO tokens(token_hash, user_id) VALUES($1,$2)", _digest(token), user_id)
    return token          # shown once; only the hash is stored


async def user_id_from_token(token: str) -> str | None:
    row = await db.pool.fetchrow("SELECT user_id FROM tokens WHERE token_hash=$1", _digest(token))
    return str(row["user_id"]) if row else None