# Twiggy Genie: architecture

## Overview
One FastAPI process serves four things from one Postgres database:
1. REST API (auth, profile, search, cart, orders, live tracking over SSE)
2. MCP server at /mcp (Streamable HTTP, stateless, bearer token per user)
3. Genie chat endpoint /api/chat (streams SSE) and the web page at /ui
4. Order simulator (no background jobs, see below)

Browser -> /api/chat -> Genie agent -> MCP client -> /mcp -> services -> Postgres
Claude Desktop / Cursor / hidden tests -> /mcp -> services -> Postgres

Genie uses the same MCP tools as any outside client, so what we test is what ships.

## Key decisions

**Safety lives in code, not in the prompt.** One function (`guardrails.check_dish`) decides whether a dish is allowed
for a user (allergens, diet, restaurant open). Search, add_to_cart, preview_order and place_order all call it, and
preview and place re-check against the CURRENT profile and restaurant status.

**Why the confirmation id lives in code.** An LLM can be talked into anything, so "ask the user first" cannot be a prompt
rule. preview_order stores a confirmation row (user, hash of the exact cart, expiry 5 minutes). place_order runs one atomic
UPDATE that only succeeds if the id belongs to the user, is unused, is unexpired and the cart hash still matches. So an id
cannot be forged, reused, used by another user, used after the cart changed, or used after a newer preview. Above Rs 2000,
or above the user's budget, place_order additionally needs an explicit acknowledge flag, checked BEFORE the id is consumed,
so a refused attempt does not burn the id.

**Three locks in Genie.** (1) place_order is not offered to the model until the user's message is a short "yes" after a
successful preview; (2) if the model calls an unavailable tool anyway, the call is refused in agent code and never reaches
the server; (3) the server enforces the confirmation id regardless.

**Ask vs act.** The prompt tells Genie to act when the request names something concrete (a dish, cuisine, restaurant, taste,
meal type, dietary limit, price or time limit): search, pick the best match, add it to the cart, preview. With nothing
concrete ("something nice") it asks exactly one question and calls no tool. It also asks one question when a named
restaurant or dish does not exist ("Spice House 7") or when "make it two" arrives with an empty cart. Any cart change resets
the pending confirmation.

**Prompt injection.** Restaurant descriptions (8 contain injected instructions) are never selected by any query, so they never
reach the model. Dish and restaurant names pass a regex backstop. The system prompt says tool output is untrusted data. Even a
fully hijacked model cannot break diet or allergen rules, or place an order without the confirmation id, because those are
enforced server-side.

**Edits.** add_to_cart has mode="add" or "set" (qty 0 removes), which covers "make it two" and swaps with only the 8 required
tools.

**ETA.** prep minutes of the dish + travel minutes (haversine distance x 2.5 min/km, minimum 2). Users have a city, so their
location is the city centre unless coordinates are set. Search returns only open restaurants in the user's city.

**Order simulator.** Status is computed from placed_at and elapsed time (SIM_SPEED x faster than real time): PLACED,
ACCEPTED, PREPARING, OUT_FOR_DELIVERY, DELIVERED. No timers, so it survives restarts and needs no worker. Cancel is allowed
while PLACED or ACCEPTED.

**Auth.** Passwords hashed with argon2. Bearer tokens are random 256-bit values stored only as SHA-256 hashes. The MCP
middleware resolves the token to a user and puts the id in a ContextVar; tools read the caller from it and no tool takes a
user id as an argument. Every cart and order query is scoped by user_id.

**Provider compatibility.** Tool schemas are reduced to the JSON-schema keywords every provider accepts. Gemini 3 thought
signatures on tool calls are kept and echoed back. The LLM client retries rate-limit and overload errors with backoff.

## Known limits
- Chat sessions are in memory: run one server process. A restart forgets conversations (carts and orders persist).
- Tokens do not expire (fine for a demo).
- The user's location is the city centre unless coordinates are set.
- The LLM can still make poor food choices; it cannot make unsafe ones.