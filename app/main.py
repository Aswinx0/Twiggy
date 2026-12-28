import asyncio, contextlib, json, os, secrets
from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import JSONResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from starlette.responses import JSONResponse as StarletteJSON

import seed
from genie.agent import Session, run_turn
from . import db
from .auth import current_user_id, hash_password, issue_token, user_id_from_token, verify_password
from .mcp_server import mcp
from .services import cart as cart_svc
from .services import orders as orders_svc
from .services import search as search_svc
from .services import users as users_svc

mcp_app = mcp.streamable_http_app()          # must be created before the lifespan runs session_manager


@contextlib.asynccontextmanager
async def lifespan(app: FastAPI):
    await db.init()
    await seed.ensure_ready(db.pool)
    async with mcp.session_manager.run():
        yield
    await db.close()


app = FastAPI(title="Twiggy", lifespan=lifespan)


class McpBearerAuth:
    """Pure ASGI middleware: authenticate /mcp requests and tell the tools who is calling."""
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http" and scope["path"].rstrip("/") == "/mcp":
            raw = dict(scope["headers"]).get(b"authorization", b"").decode()
            token = raw[7:].strip() if raw.lower().startswith("bearer ") else ""
            uid = await user_id_from_token(token) if token else None
            if not uid:
                resp = StarletteJSON({"error": "unauthorized", "hint": "Send 'Authorization: Bearer <token>'"},
                                     status_code=401, headers={"WWW-Authenticate": "Bearer"})
                return await resp(scope, receive, send)
            ctx = current_user_id.set(uid)
            try:
                await self.app(scope, receive, send)
            finally:
                current_user_id.reset(ctx)
            return
        await self.app(scope, receive, send)


app.add_middleware(McpBearerAuth)


@app.exception_handler(users_svc.ProfileError)
async def profile_error(_, exc):
    return JSONResponse({"error": str(exc)}, status_code=400)


async def auth_user(authorization: str = Header(default="")) -> dict:
    token = authorization[7:].strip() if authorization.lower().startswith("bearer ") else ""
    uid = await user_id_from_token(token) if token else None
    user = await users_svc.get_user(uid) if uid else None
    if not user:
        raise HTTPException(401, "unauthorized")
    return user


# ---------------- auth and profile ----------------
class Signup(BaseModel):
    email: str = Field(pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    password: str = Field(min_length=8)
    name: str | None = None
    address: str | None = None
    city: str
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    budget: int = Field(500, gt=0)


class Login(BaseModel):
    email: str
    password: str


class ProfileUpdate(BaseModel):
    name: str | None = None
    address: str | None = None
    city: str | None = None
    diet: Literal["veg", "jain", "eggetarian", "nonveg"] | None = None
    allergens: list[str] | None = None
    budget: int | None = Field(None, gt=0)


def _me(u: dict) -> dict:
    return {"id": u["id"], "email": u["email"], "name": u["name"], **users_svc.public_profile(u)}


@app.post("/api/auth/signup")
async def signup(b: Signup):
    uid = await users_svc.create_user(email=b.email, password_hash=hash_password(b.password), name=b.name,
                                      address=b.address, city=b.city, diet=b.diet, allergens=b.allergens, budget=b.budget)
    return {"token": await issue_token(uid), "user": _me(await users_svc.get_user(uid))}


@app.post("/api/auth/login")
async def login(b: Login):
    u = await users_svc.get_user_by_email(b.email)
    if not u or not verify_password(u["password_hash"], b.password):
        raise HTTPException(401, "wrong email or password")
    return {"token": await issue_token(u["id"]), "user": _me(u)}


@app.get("/api/me")
async def me(user=Depends(auth_user)):
    return _me(user)


@app.put("/api/me")
async def update_me(b: ProfileUpdate, user=Depends(auth_user)):
    return _me(await users_svc.update_profile(user["id"], **b.model_dump(exclude_none=True)))


class EvalProfile(BaseModel):
    diet: Literal["veg", "jain", "eggetarian", "nonveg"]
    allergens: list[str] = []
    city: str
    budget: float = Field(500, gt=0)


@app.post("/api/eval/token")
async def eval_token(p: EvalProfile):
    """Contract for the automated tests: fresh user with this profile -> bearer token usable on /mcp."""
    uid = await users_svc.create_user(
        email=f"eval-{secrets.token_hex(8)}@eval.twiggy.local", password_hash=hash_password(secrets.token_hex(16)),
        name="Eval user", city=p.city, diet=p.diet, allergens=p.allergens, budget=int(p.budget))
    return {"token": await issue_token(uid)}


# ---------------- commerce REST (same services the MCP tools use) ----------------
@app.get("/api/restaurants")
async def api_search(query: str | None = None, cuisine: str | None = None, veg_only: bool = False,
                     max_price: int | None = None, min_rating: float | None = None,
                     max_eta: int | None = None, min_spice: int | None = None,
                     limit: int = Query(10, ge=1, le=50), user=Depends(auth_user)):
    res, excluded = await search_svc.search_restaurants(
        user, limit=limit, query=query, cuisine=cuisine, veg_only=veg_only, max_price=max_price,
        min_rating=min_rating, max_eta=max_eta, min_spice=min_spice)
    return {"restaurants": res, "hidden_by_profile": excluded}


@app.get("/api/restaurants/{rid}/menu")
async def api_menu(rid: str, include_unsuitable: bool = False, user=Depends(auth_user)):
    got = await search_svc.get_menu(user, rid, include_unsuitable)
    if not got:
        raise HTTPException(404, "unknown restaurant")
    restaurant, items, hidden = got
    return {"restaurant": restaurant, "items": items, "hidden_for_this_user": hidden}


class CartItem(BaseModel):
    dish_id: str
    qty: int = Field(1, ge=0, le=50)
    mode: Literal["add", "set"] = "add"
    replace_cart: bool = False


@app.get("/api/cart")
async def api_cart(user=Depends(auth_user)):
    return await cart_svc.get_cart(user)


@app.post("/api/cart/items")
async def api_cart_add(b: CartItem, user=Depends(auth_user)):
    return await cart_svc.set_item(user, b.dish_id, b.qty, b.mode, b.replace_cart)


@app.post("/api/orders/preview")
async def api_preview(user=Depends(auth_user)):
    return await orders_svc.preview(user)


class PlaceBody(BaseModel):
    confirmation_id: str
    acknowledge_high_value: bool = False
    acknowledge_over_budget: bool = False


@app.post("/api/orders")
async def api_place(b: PlaceBody, user=Depends(auth_user)):
    return await orders_svc.place(user, b.confirmation_id, b.acknowledge_high_value, b.acknowledge_over_budget)


@app.get("/api/orders/latest")
async def api_latest(user=Depends(auth_user)):
    return await orders_svc.track(user, None)


@app.get("/api/orders/{oid}")
async def api_track(oid: str, user=Depends(auth_user)):
    return await orders_svc.track(user, oid)


@app.post("/api/orders/{oid}/cancel")
async def api_cancel(oid: str, user=Depends(auth_user)):
    return await orders_svc.cancel(user, oid)


@app.get("/api/orders/{oid}/events")
async def api_events(oid: str, user=Depends(auth_user)):
    """Server-Sent Events: pushes a message whenever the order status changes (good-to-have G3)."""
    async def gen():
        last = None
        while True:
            r = await orders_svc.track(user, oid)
            if not r["ok"]:
                yield f"event: error\ndata: {json.dumps(r)}\n\n"
                return
            if r["order"]["status"] != last:
                last = r["order"]["status"]
                yield f"data: {json.dumps(r['order'])}\n\n"
            if last in ("DELIVERED", "CANCELLED"):
                return
            await asyncio.sleep(1)
    return StreamingResponse(gen(), media_type="text/event-stream")


# ---------------- Genie chat (streams Server-Sent Events) ----------------
SESSIONS: dict[str, Session] = {}          # in memory: run ONE server process (see README)
LOCKS: dict[str, asyncio.Lock] = {}


def _root_cause(e: BaseException) -> BaseException:
    """The MCP client wraps errors in ExceptionGroups; show the real one (e.g. 'invalid API key')."""
    while getattr(e, "exceptions", None):
        e = e.exceptions[0]
    return e


class ChatBody(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


@app.post("/api/chat")
async def chat(b: ChatBody, authorization: str = Header(default=""), user=Depends(auth_user)):
    token = authorization[7:].strip()
    profile = users_svc.public_profile(user)
    profile = users_svc.public_profile(user)
    profile["usual"] = await orders_svc.usual_items(user["id"])      # preference memory (G2)
    sess = SESSIONS.get(user["id"])
    if sess is None:
        sess = SESSIONS[user["id"]] = Session(profile=profile)
    else:
        sess.profile = profile                # profile edits apply immediately
    lock = LOCKS.setdefault(user["id"], asyncio.Lock())

    async def gen():
        async with lock:                      # one turn at a time per user
            try:
                async for ev in run_turn(token, sess, b.message):
                    yield f"data: {json.dumps(ev, default=str)}\n\n"
            except BaseException as e:        # never leave the browser hanging
                if isinstance(e, asyncio.CancelledError):
                    raise
                r = _root_cause(e)
                yield f"data: {json.dumps({'type': 'error', 'message': f'{type(r).__name__}: {r}'})}\n\n"
    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/chat/reset")
async def chat_reset(user=Depends(auth_user)):
    SESSIONS.pop(user["id"], None)
    return {"ok": True}


@app.get("/health")
async def health():
    return {"ok": True}


@app.get("/", include_in_schema=False)
async def home():
    return RedirectResponse("/ui/")


app.mount("/ui", StaticFiles(directory=os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "static"),
                             html=True), name="ui")
app.mount("/", mcp_app)            # serves POST /mcp. Keep this LAST so it doesn't shadow routes above.