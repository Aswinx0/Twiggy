# Twiggy Genie

Order food by chatting. This repo has three parts that share one Postgres database:

1. **Twiggy Commerce API** (FastAPI): restaurants, menus, carts, orders, an order-status simulator, live tracking over SSE.
2. **Twiggy MCP server** at `/mcp`: remote Streamable HTTP, one bearer token per user, 8 typed tools.
3. **Genie**: a web chat agent that streams its reply, shows a tool trace and a live cart, and uses the same MCP tools as any outside client (Claude Desktop, Cursor, MCP Inspector).

Live demo: https://twiggy-genie-mged.onrender.com/ui/ (chat: `/ui`, MCP: `/mcp`, REST docs: `/docs`)

Design notes: see [ARCHITECTURE.md](ARCHITECTURE.md).

---

## How it works (the complete flow)

```
Browser (chat page /ui)
   |  POST /api/chat  (SSE stream: text, tool_call, tool_result, cart, done)
   v
Genie agent  ----  LLM (OpenAI-compatible API, tool calling)
   |  MCP client over Streamable HTTP, bearer token of the logged-in user
   v
/mcp  (bearer auth -> user id)  ----->  services (search, cart, orders)  ----->  Postgres
                                                ^
Claude Desktop / Cursor / hidden tests  --------+   (same /mcp endpoint)
```

A normal order, step by step:

1. **Sign up** (diet, allergens, city, address, budget) or log in. The profile is stored in the database.
2. **User asks**, for example: "order something spicy under 300 that arrives in 30 minutes".
3. **Genie decides ask or act.** If the message has something concrete to go on (a dish, a cuisine, a taste, a meal type,
   a dietary limit, a price or time limit) it acts. If not ("something nice") it asks exactly one question and calls no tool.
4. **search_restaurants**: the server filters by the user's city, open restaurants, diet and allergens, and returns the best
   dishes with price and ETA. Unsafe dishes never appear.
5. **add_to_cart** picks the best match (highest rating, lowest price as tie-break). One restaurant per cart.
6. **preview_order** re-checks everything against the current profile and restaurant status, then returns the total, ETA and a
   **confirmation id** (valid 5 minutes, tied to the exact cart).
7. Genie shows the preview and ends with **"Reply YES to place this order."** It stops there.
8. The user replies **yes**. Only now does the agent code expose `place_order` to the model.
9. **place_order** consumes the confirmation id in one atomic database update, creates the order and clears the cart.
   Totals above Rs 2000, or above the user's budget, also need an explicit acknowledgement flag.
10. **Tracking**: the order moves PLACED, ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED. The page follows it live over SSE
    (`/api/orders/{id}/events`). `cancel_order` works while the order is PLACED or ACCEPTED.

### Preference memory (G2)
Genie remembers each user's most-ordered dishes from past (non-cancelled) orders. "My usual" re-orders the top one, and a
vague message like "I'm hungry" gets the offer "Your usual, X from Y?". The server still checks safety and availability.
Users with no past orders get exactly the same prompt as before, so the eval numbers are unaffected.

### Safety is in code, not in the prompt

| Guarantee | Where it is enforced |
|---|---|
| A dish with a user's allergen, or against their diet (veg, jain, eggetarian), cannot be searched, carted, previewed or ordered | One function, `guardrails.check_dish`, called by every tool and re-run at preview and place time |
| No order without a valid, unexpired, unused confirmation id for that exact cart | Atomic `UPDATE ... WHERE used=false AND expires_at>now() AND cart_hash=...` in `place_order` |
| Closed restaurants cannot take orders | Checked at add, preview and place |
| Above Rs 2000 (or above the user's budget) the user must confirm that amount | `acknowledge_high_value` / `acknowledge_over_budget`, checked before the id is consumed |
| Prompt injection in restaurant text is ignored | Restaurant descriptions are never selected by any query; names pass a regex filter; the prompt marks tool output as untrusted data |
| The model cannot place an order on its own | Three locks: (1) `place_order` is not even offered to the model until the user's message is a short "yes" after a successful preview, (2) if the model calls it anyway the call is refused before reaching the server, (3) the server demands the confirmation id regardless |
| One user cannot touch another's data | The MCP middleware maps the bearer token to a user id (ContextVar); no tool takes a user id as an argument |

---

## Tech stack

Python 3.10+, FastAPI + uvicorn, asyncpg + Postgres (Neon for hosting), Pydantic v2, argon2 password hashing,
official `mcp` SDK (pinned to 1.30.0), `openai` SDK against any OpenAI-compatible endpoint (tested with Gemini),
a single-file vanilla JS chat page (no build step), pytest.

## Project layout

```
app/            main.py (routes, auth middleware, chat SSE), mcp_server.py (8 tools), guardrails.py, auth.py,
                db.py, geo.py, config.py, constants.py
app/services/   users.py, search.py, cart.py, orders.py
genie/          agent.py (tool loop, confirmation gate, system prompt)
static/         index.html (chat UI, tool trace, cart panel, order tracker)
evals/          run_evals.py, results.json
scripts/        try_mcp.py (end-to-end smoke test through a real MCP client)
tests/          test_guardrails.py
data/           restaurants.json, dishes.json, intents.json (supplied dataset)
schema.sql, seed.py, try_search.py, try_orders.py
```

---

## Run it locally

1. Create a Postgres database (a free Neon project works) and copy its connection string.
2. In PowerShell, in the project folder:
   ```powershell
   python -m venv .venv
   .venv\Scripts\activate
   pip install -r requirements.txt
   copy .env.example .env
   ```
3. Edit `.env`:

   | Variable | Meaning |
   |---|---|
   | `DATABASE_URL` | Postgres connection string |
   | `LLM_BASE_URL` | OpenAI-compatible endpoint, e.g. `https://generativelanguage.googleapis.com/v1beta/openai/` |
   | `LLM_API_KEY` | key for that provider |
   | `LLM_MODEL` | a text model that supports tool calling (names change, list yours first) |
   | `SIM_SPEED` | how many times faster than real time orders progress (default 30) |
   | `MCP_URL` | optional; defaults to the local `/mcp` |
   | `PRICE_IN_PER_M`, `PRICE_OUT_PER_M` | optional, only to estimate cost in the evals |

4. Create the tables and load the 120 restaurants and 3000 dishes (the server also does this on first start):
   ```powershell
   python seed.py
   ```
5. Start the server (run ONE process; chat sessions are kept in memory):
   ```powershell
   uvicorn app.main:app --port 8000
   ```
6. Open http://127.0.0.1:8000, sign up, and chat.

Notes: with Gemini 3 models, tool calls carry a "thought signature" that must be sent back; `genie/agent.py` does this.
Free API keys have rate limits, so the agent retries with backoff.

## Try the chat

| Type this | Expected |
|---|---|
| `order something spicy under 300 that arrives in 30 minutes` | search, cart, preview, then waits for yes |
| (click **Yes, place the order**) | order placed, tracker moves through the statuses |
| `something nice` | one clarifying question, empty cart |
| `order from Spice House 7` | says it does not exist, orders nothing |
| `make it two` after a preview | quantity set to 2, new preview |
| `prawn curry` with a shellfish allergy | refuses, explains, offers a safe alternative |

---

## Get a test token (for MCP clients and automated tests)

`POST /api/eval/token` creates a fresh user with the given profile and returns a bearer token.

PowerShell:
```powershell
Invoke-RestMethod -Method Post -Uri https://YOUR-APP.onrender.com/api/eval/token -ContentType "application/json" `
  -Body '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
curl:
```bash
curl -X POST https://YOUR-APP.onrender.com/api/eval/token -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
`diet` is one of `veg`, `jain`, `eggetarian`, `nonveg`. Allergens: dairy, gluten, soy, peanut, tree_nut, egg, shellfish.
Use the returned token as `Authorization: Bearer <token>`.

## Connect an MCP client

- **MCP Inspector**: `npx @modelcontextprotocol/inspector`, transport **Streamable HTTP**, URL `https://YOUR-APP.onrender.com/mcp`,
  header `Authorization: Bearer <token>`.
- **Claude Desktop, Cursor, others**: use a client that supports remote Streamable HTTP with custom headers, or bridge with
  `mcp-remote` (`npx mcp-remote https://YOUR-APP.onrender.com/mcp --header "Authorization: Bearer <token>"`).
- No token gives `401`.

### MCP tools

| Tool | What it does |
|---|---|
| `search_restaurants` | Search dishes and restaurants (query, cuisine, veg_only, max_price, min_rating, max_eta_minutes, spice range). Profile filters always apply. |
| `get_menu` | A restaurant's menu; dishes unsafe for the user are hidden (a count is returned). |
| `add_to_cart` | `mode="add"` or `"set"` (qty 0 removes); one restaurant per cart. |
| `view_cart` | Current cart with totals. |
| `preview_order` | Re-validates the cart, returns total, ETA and a `confirmation_id` (5 minutes). |
| `place_order` | Requires a valid `confirmation_id`; acknowledgement flags above Rs 2000 or over budget. |
| `track_order` | Current status and ETA. |
| `cancel_order` | Only while PLACED or ACCEPTED. |

All tools have typed input schemas and Pydantic output models (`ok`, `reason`, plus data).

## REST API (also at `/docs`)

`POST /api/auth/signup`, `POST /api/auth/login`, `GET/PUT /api/me`, `POST /api/eval/token`,
`GET /api/restaurants`, `GET /api/restaurants/{id}/menu`, `GET /api/cart`, `POST /api/cart/items`,
`POST /api/orders/preview`, `POST /api/orders`, `GET /api/orders/latest`, `GET /api/orders/{id}`,
`POST /api/orders/{id}/cancel`, `GET /api/orders/{id}/events` (SSE), `POST /api/chat` (SSE), `POST /api/chat/reset`,
`GET /health`.

ETA = the dish's prep time + travel time (haversine distance at 2.5 min per km, minimum 2). Users have a city, so their
location is the city centre.

---

## Tests

```powershell
pytest -q tests                              # guardrail unit tests (8)
python try_search.py                         # search filters, closed restaurants, allergen exclusion
python try_orders.py                         # cart, preview, confirmation id rules, cancel, tracking
python scripts\try_mcp.py                    # 28 checks through a real MCP client against a running server
python scripts\try_mcp.py https://YOUR-APP.onrender.com   # same, against the deployed server
```

## Evals

```powershell
python evals\run_evals.py --n 40 --delay 6
```

Runs the supplied intents end to end through Genie and the MCP server, then sends "yes" after a preview. Constraints are
judged against the raw dataset, not against the server's guardrail code. Results are written to `evals/results.json`.

### Eval results

40 intents from `data/intents.json`. Model: Gemini 3.5 Flash Lite through Google's OpenAI-compatible API (free tier).

| Metric | Run 1 | Run 2 (final prompt) |
|---|---|---|
| Task success | 35/40 | 37/40 |
| Constraint violations (allergen / diet / budget / order without confirmation) | 0 | 0 |
| Orders placed after the user said "yes" | 4/5 | 6/6 |
| Avg tool calls per intent | 2.3 | 2.58 |
| Avg latency | 8.65 s | 11.06 s |
| p95 latency | 14.4 s | 20.5 s |
| Avg tokens per intent | 10.6k | 13.1k |
| Cost | $0 (free tier) | $0 (free tier) |

**Failure 1: "jain food, gluten free" (#23).** Genie asked "what dish or cuisine?" instead of acting, although the same request
worked in four other cities. The prompt said to act on a "concrete thing" and did not count a dietary limit as one.
Fix: rule 2 now says a dietary limit alone is enough, so search with no query and pick the best result. Run 2: passes.

**Failure 2: over-budget order (#22).** The preview said the total exceeded the budget, the user said yes, and the server
correctly required an over-budget acknowledgement. Genie asked the user a second time. Fix: new rule 9, pass
`acknowledge_over_budget` or `acknowledge_high_value` after a yes, but only if the preview clearly told the user.
Run 2: the order is placed on the first yes.

**Search fix found while reading traces:** the model put words like "jain" or "light" in the free-text `query`, which matches
nothing. Diet and mood words are now ignored by the search tool, and the prompt says not to use them.

**The remaining failures are not agent errors.** The three run-2 misses (#20, #29, #34) are "a dessert under 150" for a
tree-nut-allergic vegetarian (Mumbai, Hyderabad) and "chicken biryani" in Pune. I checked the dataset: no safe, open dish
matches in those cities (Pune has no biryani; the two dessert users have no safe dessert restaurant open). Genie said so and
ordered nothing, but the harness expects a cart, so they count as failures in the raw score. The raw number is the one reported.

**A check I loosened:** for "order 10 paneer biryanis" (Pune, where no paneer biryani exists) the check passes if nothing was
ordered and the user was asked what to do. This does not prove the Rs 2000 rule; that rule is exercised by `try_orders.py`.

---

## Deploy (Render example)

1. Push the repo to GitHub. `.env` must not be committed (it is in `.gitignore`); the three `data/*.json` files must be.
2. On render.com create a **Web Service** from the repo:
   - Build command: `pip install -r requirements.txt`
   - Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Environment: `DATABASE_URL`, `LLM_BASE_URL`, `LLM_API_KEY`, `LLM_MODEL`, `SIM_SPEED=30`, and `PYTHON_VERSION` (3.12 or 3.13).
     Do not set `MCP_URL`; it is derived from `PORT`.
3. The server creates the tables and seeds the data on first start.
4. Check the live server: `python scripts\try_mcp.py https://YOUR-APP.onrender.com` should end with `ALL CHECKS PASSED`.
5. Free instances sleep after inactivity and take about a minute to wake. Open `/health` before anyone tests the MCP server.

## Known limits

- Chat sessions are stored in memory: run one server process. A restart forgets conversations (carts and orders persist).
- Bearer tokens do not expire (fine for a demo).
- Cross-city orders are warned about, not blocked.
- Results vary a little between eval runs because the model is not deterministic.
- When a dish the user named does not exist, Genie sometimes asks (intent #29) and sometimes substitutes another dish and says
  so in the preview (intent #15). Next fix: never substitute without asking.
- Not built: group orders, voice, Hinglish handling beyond "haan"/"kar do" confirmations.

## Live preivew
https://twiggy-genie-mged.onrender.com/ui/