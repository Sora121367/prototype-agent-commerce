# Agent Commerce prototype — build spec

Put this file in the repo at `docs/SPEC.md`, and put the companion `CLAUDE.md` at the repo root. Then work through the phases in §11 with Claude Code, one prompt per phase.

---

## 1. Goal and "done"

A demo shop that sells clothes and shoes. Shoppers describe what they want in everyday language. An AI agent running locally (`qwen3:1.7b` on Ollama) searches a mock catalog of under 50 products and answers. The UI has a product grid, a product page and a chat panel.

The prototype is done when all three of these hold:

1. **"white sneakers under $60 in size 42"** returns only matching, in-stock items, shown as product cards in the chat.
2. **Vague requests** ("I need something nice", "got anything for summer?") get one short follow-up question instead of a guess.
3. **No invented products.** Every product the shopper sees came from a tool result. Asking for a product the shop doesn't carry gets an honest "we don't have that".

Out of scope: cart, checkout, accounts, payments, auth, real inventory, embeddings.

---

## 2. Architecture

```
Browser (Next.js :3000)
  ├─ GET  /api/products, /api/products/{id}   → product grid + product page
  └─ POST /api/chat  (SSE stream)             → chat panel
                │
FastAPI (:8000)
  ├─ catalog.py   products.json in memory
  ├─ search.py    deterministic filters, synonyms, scoring
  └─ agent/loop.py
        ├─ ollama.chat(model="qwen3:1.7b", tools=[3 tools], stream=True, think=False)
        ├─ normalize + validate tool args → run tool → feed result back
        └─ emit SSE events: text, tool_call, products, reset, error, done
                │
Ollama (:11434)  qwen3:1.7b
```

The key design choice: **the LLM decides what to search for; Python decides what matches.** Product cards are built from tool results by the backend, so the model cannot put a fake product on screen. A 1.7B model is good at turning "white kicks under 60 bucks, 42" into `{color:"white", query:"sneakers", max_price:60, size:"42"}`, and bad at reliably remembering facts, so we only ask it to do the first.

---

## 3. Repo structure

See `CLAUDE.md` → "Repo layout". Two top-level apps, `backend/` and `frontend/`, run as separate processes. The frontend calls the backend directly at `NEXT_PUBLIC_API_URL` (CORS enabled), rather than through Next.js rewrites, so SSE streaming is not buffered by a proxy.

---

## 4. Data schema and seed data

### 4.1 Product (in `products.json`)

```json
{
  "id": "p001",
  "name": "Classic Canvas Low-Top",
  "category": "shoes",
  "subcategory": "sneakers",
  "gender": "unisex",
  "color": "white",
  "price": 49.99,
  "description": "Lightweight canvas sneaker with a rubber sole. Easy everyday shoe.",
  "tags": ["casual", "everyday", "canvas", "summer"],
  "image": "/images/p001.svg",
  "variants": [
    { "size": "40", "stock": 3 },
    { "size": "41", "stock": 0 },
    { "size": "42", "stock": 5 },
    { "size": "43", "stock": 2 }
  ]
}
```

The project brief lists `size` and `stock` as product fields. A product has many sizes with separate stock counts, so they live in `variants`. This keeps "in stock in size 42" exact.

Field rules (enforce in `models.py` and `scripts/validate_data.py`):

| Field | Rule |
|---|---|
| `id` | `p` + 3 digits, unique |
| `name` | unique, 2–5 words, no real brand names |
| `category` | `"shoes"` or `"clothing"` |
| `subcategory` | shoes: `sneakers, boots, sandals, loafers, running`; clothing: `t-shirt, shirt, hoodie, sweater, jeans, trousers, shorts, jacket, dress, skirt` |
| `gender` | `men`, `women`, `unisex` (shown on cards, not a tool filter in v1) |
| `color` | one primary color from the palette: `white, black, grey, beige, brown, navy, blue, green, red, pink, yellow` |
| `price` | USD, > 0, 2 decimals, between 15 and 180 |
| `description` | 1–2 sentences, plain facts, mentions material or use |
| `tags` | 2–5 lowercase words (style, season, material, occasion) |
| `image` | `/images/{id}.svg` |
| `variants` | shoes: sizes from `"36"`–`"46"`; clothing: `"XS","S","M","L","XL"`; stock 0–10 |

### 4.2 Seed data guidance (40 products)

- 20 shoes: 7 sneakers, 4 boots, 3 sandals, 3 loafers, 3 running.
- 20 clothing: 3 each of t-shirt, hoodie, jeans, jacket; 2 each of shirt, sweater, dress, shorts. Skirt and trousers stay in the enum but are optional in v1.
- Spread colors so most colors appear 3+ times. Spread prices across $15–$180.
- About 20% of variants have `stock: 0`, and 2 products are fully sold out.

**Required test fixtures** (the eval in §13 depends on them):

| Purpose | Products |
|---|---|
| Happy path | 3 white sneakers under $60 with size 42 in stock (e.g. $39.99, $49.99, $59.00) |
| Size trap | 1 white sneaker under $60 where size 42 has `stock: 0` |
| Price trap | 1 white sneaker at $79.99 with size 42 in stock |
| Color trap | 1 black sneaker under $60 with size 42 in stock |
| Near miss | 1 white running shoe at $64.99 with size 42 in stock (for "raise budget" suggestions) |
| Stock question | 1 navy hoodie with M in stock and L at 0 |
| Sold out | 1 product with every variant at 0 |
| Other eval cases | 2 black boots, 1 red dress with M in stock, 2 jeans under $40, 3 running shoes at different prices |

Images: `scripts/make_placeholder_images.py` writes one simple SVG per product to `frontend/public/images/{id}.svg`: a rounded rectangle filled with the product's color, plus the subcategory as text. No external image hosts.

---

## 5. Search logic (`search.py`)

Pure function:

```python
def search(products, query=None, category=None, color=None, size=None,
           min_price=None, max_price=None, limit=6) -> SearchResult
```

1. **Hard filters**, applied in order: category, color, price range, then stock. If `size` is given, keep only products where that size has `stock > 0`. If not, keep products with any stock > 0. Sold-out items are never returned by search.
2. **Query matching.** Lowercase, split into tokens, drop stopwords (`a, the, some, for, in, with, under, me, i, want, need, size`). Expand synonyms, for example:
   - `sneaker, sneakers, trainers, kicks, tennis shoes` → `sneakers`
   - `tee, tshirt, t shirt, t-shirts` → `t-shirt`
   - `hoodie, hoody, hooded sweatshirt` → `hoodie`
   - `pants` → `trousers, jeans`; `coat` → `jacket`; `runners, running shoes` → `running`
   - Also strip colors and sizes that leaked into `query` and move them into the filters if those filters are empty.
3. **Score** each remaining product: +3 per token matching `subcategory`, +2 per token in `name`, +1 per token in `tags`, +0.5 per token in `description`. If the query has tokens and a product scores 0, drop it.
4. **Sort** by score desc, then price asc. Return at most `limit`.
5. **Near misses** when the result is empty: re-run with one constraint relaxed at a time (max_price +25%, color removed, size removed, query removed) and return up to 2 `suggestions` like `{"relaxed": "max_price", "value": 75, "count": 1}`. The model uses these to suggest a change truthfully.

---

## 6. Tool schemas

Passed to Ollama in the standard function format. Ollama does not enforce the schema, so the backend validates every call itself (§10). Keep descriptions short and concrete; a small model reads every word.

```json
[
  {
    "type": "function",
    "function": {
      "name": "search_products",
      "description": "Search the shop's clothes and shoes. Use for any request to find or browse products. Returns only in-stock items.",
      "parameters": {
        "type": "object",
        "properties": {
          "query": { "type": "string", "description": "Item words only, e.g. 'sneakers', 'rain jacket', 'linen shirt'. No colors, sizes or prices." },
          "category": { "type": "string", "enum": ["shoes", "clothing"] },
          "color": { "type": "string", "enum": ["white","black","grey","beige","brown","navy","blue","green","red","pink","yellow"] },
          "size": { "type": "string", "description": "EU shoe size like '42', or clothing size XS, S, M, L, XL." },
          "min_price": { "type": "number", "description": "Minimum price in USD." },
          "max_price": { "type": "number", "description": "Maximum price in USD." }
        },
        "required": [],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "check_stock",
      "description": "Check if one product is in stock in one size. Use the product id from earlier results.",
      "parameters": {
        "type": "object",
        "properties": {
          "product_id": { "type": "string", "description": "Product id like 'p012'." },
          "size": { "type": "string", "description": "EU shoe size like '42', or XS, S, M, L, XL." }
        },
        "required": ["product_id", "size"],
        "additionalProperties": false
      }
    }
  },
  {
    "type": "function",
    "function": {
      "name": "get_product_details",
      "description": "Get full details for one product: description, all sizes and stock, price, color.",
      "parameters": {
        "type": "object",
        "properties": {
          "product_id": { "type": "string", "description": "Product id like 'p012'." }
        },
        "required": ["product_id"],
        "additionalProperties": false
      }
    }
  }
]
```

`search_products` has no required fields in the schema, but the executor rejects a call with none of `query`, `category`, `color` set, returning `{"error":"too_vague", "hint":"Ask the shopper one short question about what kind of item they want."}`. This backs up the follow-up behavior.

### Tool results sent back to the model

Keep them compact; the model's context is small.

```json
// search_products
{
  "count": 3,
  "results": [
    {"id":"p001","name":"Classic Canvas Low-Top","color":"white","price":49.99,"sizes_in_stock":["40","42","43"]}
  ],
  "suggestions": []
}

// check_stock
{"product_id":"p001","name":"Classic Canvas Low-Top","size":"42","in_stock":true,"quantity":5,"other_sizes_in_stock":["40","43"]}

// get_product_details
{"id":"p001","name":"...","category":"shoes","subcategory":"sneakers","color":"white","price":49.99,
 "description":"...","tags":[...],"sizes":[{"size":"40","stock":3},...]}

// any error
{"error":"unknown_product","hint":"Use an id from search results, like 'p001'."}
```

Results the model sees never include `image` or long text beyond `description`.

---

## 7. Agent loop and system prompt

### 7.1 System prompt (`agent/prompt.py`)

Short and numbered. Small models follow short lists better than long prose.

```text
You are the shopping assistant for Demo Threads, an online shop that sells clothes and shoes.

Rules:
1. Only mention products that came from your tools. Never make up products, prices, colors, sizes or stock.
2. When the shopper wants to find products, call search_products. Put item words in query (like "sneakers" or "hoodie"). Put color, size, min_price and max_price in their own fields when the shopper gives them.
3. If you can't tell what kind of item they want, do not search. Ask ONE short question with 2 or 3 options, for example: "Are you looking for shoes or clothing?"
4. For a size question about one product, call check_stock. For other questions about one product, call get_product_details.
5. After you get results, reply in 1 to 3 short sentences. Product cards are shown under your reply, so do not list every product or repeat all details.
6. If nothing matches, say so plainly and suggest one change using the suggestions in the tool result.
7. You can't add items to a cart, place orders or manage accounts. If asked, say so in one sentence.

Prices are in US dollars. Shoe sizes are EU sizes 36 to 46. Clothing sizes are XS, S, M, L, XL.
```

Per request, the backend appends a short context block when the previous answer showed products, so follow-ups like "does the second one come in 43?" work:

```text
Products shown in your last answer:
1. p001 Classic Canvas Low-Top (white, $49.99)
2. p007 Court Runner (white, $39.99)
```

### 7.2 Request shape

`POST /api/chat`

```json
{
  "messages": [
    {"role": "user", "content": "white sneakers under $60"},
    {"role": "assistant", "content": "I found 3 white sneakers under $60."},
    {"role": "user", "content": "in size 42?"}
  ],
  "last_product_ids": ["p001", "p007", "p012"]
}
```

The chat is stateless on the server. The frontend sends the last 6 user/assistant text messages and the ids of the cards it last showed. Tool messages from earlier turns are not resent (saves context).

### 7.3 Loop (`agent/loop.py`)

```python
async def run_agent(req) -> AsyncIterator[Event]:
    messages = [system(prompt + context_block(req.last_product_ids)), *trim(req.messages, 6)]
    shown: list[ProductCard] = []
    tool_called = False
    seen_calls: dict[str, dict] = {}   # (name+normalized args) -> result
    errors = 0

    for round in range(MAX_ROUNDS):            # MAX_ROUNDS = 4
        text, calls = "", []
        async for chunk in ollama.chat(model, messages, tools=TOOLS, stream=True,
                                       think=False,
                                       options={"temperature": 0.3, "num_ctx": 8192}):
            if chunk.message.content:
                text += chunk.message.content
                yield from emit_text_safely(chunk.message.content)   # holds back "<tool_call" / "<think>"
            if chunk.message.tool_calls:
                calls.extend(chunk.message.tool_calls)

        calls = calls or parse_text_tool_calls(text)   # fallback, see §10

        if not calls:
            if not tool_called and looks_like_product_claim(text):   # §10 grounding guard
                if round == 0:
                    yield {"type": "reset"}
                    messages.append(assistant(text))
                    messages.append(system("You must call search_products before naming products. Call it now."))
                    continue
            break   # final answer

        tool_called = True
        messages.append({"role": "assistant", "content": text, "tool_calls": calls})
        for call in calls[:2]:                       # at most 2 calls per round
            yield {"type": "tool_call", "name": call.function.name, "args": call.function.arguments}
            result, cards = execute_tool(call, seen_calls)   # normalize → validate → run
            if "error" in result: errors += 1
            if cards: shown = cards; yield {"type": "products", "items": cards}
            messages.append({"role": "tool", "tool_name": call.function.name,
                             "content": json.dumps(result)})
        if errors >= 2:
            yield text_event("Sorry, I had trouble with that search. Could you rephrase it, e.g. 'black boots under $100'?")
            break
    else:
        yield text_event("Here's what I found.")   # hit MAX_ROUNDS, still show cards

    yield {"type": "done", "shown_product_ids": [c.id for c in shown]}
```

Notes:

- Ollama tool results go back as `{"role": "tool", "tool_name": ..., "content": ...}`.
- Text the model streams in a round that also calls a tool ("Let me look…") is shown as it streams. That's fine.
- Wrap the Ollama call in try/except. On connection error, emit `{"type":"error","message":"The assistant is offline. Is Ollama running?"}` then `done`.
- Run the sync `ollama.Client` in a thread, or use `ollama.AsyncClient`. Prefer `AsyncClient`.

### 7.4 Which products become cards

- `search_products` → cards for all returned results (max 6), in result order.
- `get_product_details` → one card for that product.
- `check_stock` → one card for that product, with the checked size highlighted, only if `in_stock` is true.
- If a later tool call in the same turn produces cards, they replace the earlier ones (the last `products` event wins). The frontend shows the last `products` event of the turn under the assistant's text.

Cards are built from `catalog.py` data by product id, never from model output.

---

## 8. API endpoints

| Method | Path | Purpose |
|---|---|---|
| GET | `/api/health` | `{"ok":true,"ollama":true/false,"model":"qwen3:1.7b"}` (checks Ollama `/api/tags`) |
| GET | `/api/products` | List with optional `q, category, color, size, min_price, max_price` → `ProductCard[]`. Uses the same `search.py`. With no params returns all products, including sold-out (grid shows a "Sold out" badge). |
| GET | `/api/products/{id}` | Full `Product` or 404 |
| GET | `/api/products/{id}/stock?size=42` | Same payload as the `check_stock` tool |
| POST | `/api/chat` | Body per §7.2. Returns `text/event-stream`. |

### 8.1 SSE event protocol

Each event is one line `data: {json}\n\n`. Send headers `Cache-Control: no-cache` and `X-Accel-Buffering: no`. Use FastAPI `StreamingResponse(gen(), media_type="text/event-stream")`.

| `type` | Payload | Frontend does |
|---|---|---|
| `text` | `{"delta": "..."}` | Append to current assistant bubble |
| `tool_call` | `{"name": "search_products", "args": {...}}` | Show a small status line, e.g. "Searching: white sneakers, size 42, under $60" |
| `products` | `{"items": ProductCard[]}` | Replace the cards under the current bubble |
| `reset` | `{}` | Clear the current bubble's text (grounding retry) |
| `error` | `{"message": "..."}` | Show inline error in the bubble |
| `done` | `{"shown_product_ids": [...]}` | Stop spinner, store ids for the next request |

### 8.2 ProductCard

```ts
type ProductCard = {
  id: string; name: string; category: "shoes" | "clothing"; subcategory: string;
  color: string; price: number; image: string;
  sizes_in_stock: string[];
  highlight_size?: string;   // set when the request had a size
};
```

---

## 9. Frontend

Next.js App Router, TypeScript, Tailwind. Plain components, no UI library needed.

- **`/` (home):** two columns on desktop. Left: product grid (server component fetching `/api/products`), with simple category and color filter chips that set query params. Right: sticky chat panel. On mobile, the chat opens as a bottom sheet from a "Ask the assistant" button.
- **`/products/[id]`:** image, name, price, color, description, size buttons (out-of-stock sizes greyed out), and a "Ask about this item" button that opens chat prefilled with "Tell me about the {name}".
- **ProductCard:** image, name, price, color dot, in-stock sizes as small pills (`highlight_size` pill emphasized), links to `/products/{id}`. Same component used in the grid and in chat (chat uses a compact variant, horizontal scroll row).
- **ChatPanel:**
  - Starter chips: "White sneakers under $60 in size 42", "Warm jacket for winter", "Something for a summer wedding".
  - `lib/chatStream.ts`: `fetch` POST with `ReadableStream` reader, split on `\n\n`, parse `data:` JSON, dispatch by `type`. (`EventSource` can't POST.)
  - Message state: `{role, text, status?, cards?: ProductCard[], error?}`.
  - Disable send while streaming; "Stop" button aborts with `AbortController`.
  - Keep `lastProductIds` from the latest `done` event and send it with the next request.
  - Render assistant text as plain text (no markdown needed for v1).

---

## 10. Handling small-model tool-call errors

`qwen3:1.7b` will sometimes produce wrong argument names, wrong types, or a tool call written as text. Handle these in `normalize.py` and `loop.py`, in this order:

| Problem | Fix |
|---|---|
| Tool call emitted as text (`<tool_call>{"name":...,"arguments":{...}}</tool_call>` or a bare JSON object with `name` + `arguments`) | `parse_text_tool_calls(text)` extracts it. Hold back streaming of any content that starts with `<tool_call` or `{"name"` so it never reaches the UI. |
| Stray `<think>…</think>` | Strip it before emitting text. |
| Unknown tool name | Return `{"error":"unknown_tool","hint":"Use search_products, check_stock or get_product_details."}` |
| Arguments as a JSON string instead of an object | `json.loads` it; if that fails, error `bad_arguments`. |
| Alias keys | Map `price_max, max, budget, under → max_price`; `price_min, min, over → min_price`; `colour → color`; `type, item, keywords, q → query`; `id → product_id`. Drop other unknown keys and log them. |
| Wrong types | `"$60"`, `"60 dollars"`, `"60.0"` → `60.0`. Size `42` → `"42"`; `"medium"` → `"M"`, `"small"` → `"S"`, `"EU 42"` → `"42"`. |
| Values in the wrong field | Category `"sneakers"` → category `shoes`, query `sneakers`. Category `"clothes"/"apparel"` → `clothing`. A color or size word inside `query` moves to its field if that field is empty. |
| Color outside palette | Map near words (`cream, off-white, ivory → white`; `gray → grey`; `tan, camel → beige`; `burgundy, maroon → red`; `olive, khaki → green`). Otherwise error `bad_color` listing the palette. |
| Empty strings / `null` | Treat as not set. |
| `min_price > max_price` | Swap. |
| Bad `product_id` (`"1"`, `"p1"`, a product name) | Pad to `p001`; or exact/close name match against the catalog (case-insensitive, `difflib` ratio ≥ 0.8). Otherwise error `unknown_product`. |
| Same call repeated in one turn | Don't re-run. Return the cached result plus `"note":"You already have these results. Answer the shopper now."` |
| Model answers with products without calling a tool | Grounding guard: `looks_like_product_claim(text)` is true if the text has a `$` price, or a catalog product name, or words like "we have"/"available" + a subcategory word. On round 0 with no tool called, emit `reset` and retry once with a nudge (see §7.3). |
| 2 tool errors in one turn | Stop and send a friendly "please rephrase" message. |
| Ollama unreachable / timeout (30 s) | Emit `error` event, then `done`. |

After normalization, validate with Pydantic models (`model_config = ConfigDict(extra="forbid")`). Validation errors become `{"error":"bad_arguments","hint":"<first error in plain words>"}` back to the model.

Log every call as one line: `tool=search_products raw={...} normalized={...} result_count=3 error=None ms=4`. This log is the main debugging tool for prompt tuning.

---

## 11. Build phases

Each phase has a prompt to paste into Claude Code and the checks that must pass before moving on. Start each session in the repo root so Claude Code picks up `CLAUDE.md`.

### Phase 0 — Repo skeleton

```text
Read CLAUDE.md and docs/SPEC.md. Set up the repo skeleton for Phase 0 only.
- backend/: uv project (Python 3.12) with fastapi, uvicorn[standard], pydantic, pydantic-settings, ollama, pytest, httpx. Create the folders and empty modules from the CLAUDE.md layout. app/main.py has a FastAPI app with CORS from config and GET /api/health returning {"ok": true}. app/config.py reads the env vars listed in CLAUDE.md with those defaults.
- frontend/: create-next-app with TypeScript, Tailwind, App Router, ESLint, no src dir. Replace the home page with a placeholder "Demo Threads" heading. Add .env.local.example with NEXT_PUBLIC_API_URL.
- Root .gitignore for both apps.
Do not build features yet. Run the checks below and report.
```

Checks:
- `uv run uvicorn app.main:app --port 8000` then `curl localhost:8000/api/health` → `{"ok":true}`
- `npm run dev` shows the heading at http://localhost:3000; `npm run build` passes.

### Phase 1 — Catalog data

```text
Phase 1 from docs/SPEC.md §4. 
- Write Pydantic models Product and Variant in app/models.py with the field rules in §4.1 (enums for category, subcategory, color, gender; size patterns).
- Write app/data/products.json with 40 products following §4.2, including every required test fixture in the table. No real brand names.
- Write scripts/validate_data.py: loads the JSON through the models, checks unique ids and names, size sets per category, and asserts each fixture from §4.2 exists (print a pass/fail line per fixture).
- Write scripts/make_placeholder_images.py to generate frontend/public/images/{id}.svg as described in §4.2, then run it.
- app/catalog.py: load once at startup, get_product(id), all_products().
Run validate_data.py and show the output.
```

Checks:
- `validate_data.py` prints all fixtures as pass, 40 products, 0 errors.
- 40 SVG files exist in `frontend/public/images/`.

### Phase 2 — Search and product API

```text
Phase 2 from docs/SPEC.md §5 and §8. 
- Implement app/search.py exactly as §5: hard filters, stock rule, stopwords, synonyms, scoring, sort, limit, near-miss suggestions. Keep it pure and small.
- Add ProductCard to models.py (§8.2) and a to_card(product, size=None) helper.
- Implement routers/products.py: GET /api/products (with filters; no params = all products incl. sold out), GET /api/products/{id}, GET /api/products/{id}/stock?size=.
- tests/test_search.py: white sneakers under 60 size 42 returns exactly the 3 happy-path fixtures and excludes the size, price and color traps; synonyms (trainers, kicks, tee); sold-out never returned by search; empty result returns suggestions (white sneakers under 55 size 42 → suggests max_price); query with color word moves it into the color filter.
Run pytest and show results.
```

Checks:
- `uv run pytest -q` all green.
- `curl "localhost:8000/api/products?q=sneakers&color=white&size=42&max_price=60"` → the 3 fixtures only.

### Phase 3 — Tools layer (no LLM yet)

```text
Phase 3 from docs/SPEC.md §6 and §10.
- app/agent/tools.py: the TOOLS list exactly as the JSON in §6; Pydantic arg models with extra="forbid"; executors returning the compact result shapes in §6 plus the card list per §7.4; the too_vague rule for search_products; execute_tool(name, raw_args, seen_calls) -> (result_dict, cards).
- app/agent/normalize.py: every fix in the §10 table that applies to arguments (aliases, type coercion, field moves, color mapping, product_id resolution, empty values, min/max swap). Pure functions.
- Also parse_text_tool_calls(text) and strip_think(text) in normalize.py.
- tests/test_tools.py: one test per row of the §10 table that is about arguments or parsing, plus happy paths for all three tools and the duplicate-call cache.
Run pytest and show results.
```

Checks:
- All tests green.
- `execute_tool("search_products", {"colour":"White","max":"$60","size":42,"category":"sneakers"}, {})` returns the 3 happy-path products.
- `execute_tool("search_products", {}, {})` returns `too_vague`.

### Phase 4 — Agent loop, chat endpoint, CLI

```text
Phase 4 from docs/SPEC.md §7 and §8.1.
- app/agent/prompt.py: the system prompt from §7.1 verbatim, plus context_block(last_product_ids).
- app/agent/loop.py: run_agent as in §7.3 using ollama.AsyncClient with think=False, stream=True, options temperature and num_ctx from config. Include emit_text_safely (holds back "<tool_call", "{\"name\"" and think tags), looks_like_product_claim, the grounding retry, 2-calls-per-round cap, MAX_ROUNDS=4, error budget, Ollama-offline handling, and structured logging per §10.
- routers/chat.py: POST /api/chat with the request model from §7.2, streaming SSE events per §8.1 with the right headers.
- /api/health also reports whether Ollama is reachable and the model is pulled.
- scripts/chat_cli.py: a REPL that calls run_agent directly, prints text as it streams, prints tool calls in grey and products as a short table, and keeps last_product_ids between turns.
- Unit-test the loop with a fake Ollama client (scripted chunks): normal tool flow, text tool-call fallback, grounding reset, error budget, offline.
Make sure qwen3:1.7b is pulled. Run pytest, then run chat_cli.py with "white sneakers under $60 in size 42" and "I need something nice" and paste the transcripts.
```

Checks:
- pytest green.
- CLI: the sneakers request logs one `search_products` call with color white, max_price 60, size "42", and shows the 3 fixtures.
- CLI: "I need something nice" makes no tool call and replies with one question.
- `curl -N -X POST localhost:8000/api/chat -H 'content-type: application/json' -d '{"messages":[{"role":"user","content":"black boots"}],"last_product_ids":[]}'` streams `data:` lines ending with `done`.

### Phase 5 — Product grid and product page

```text
Phase 5 from docs/SPEC.md §9 (grid and product page only, no chat yet).
- lib/types.ts mirroring Product, Variant, ProductCard. lib/api.ts with typed fetchers using NEXT_PUBLIC_API_URL.
- components/ProductCard.tsx (normal and compact variants), components/ProductGrid.tsx.
- app/page.tsx: grid of all products with category and color filter chips via query params; "Sold out" badge.
- app/products/[id]/page.tsx: details, size buttons with out-of-stock greyed out, notFound() for bad ids.
- Leave a right-hand placeholder column where the chat panel will go. Clean, simple Tailwind styling.
Run lint and build, then describe what you checked in the browser.
```

Checks:
- Grid shows 40 products; filters work; sold-out badge shows on the sold-out fixture.
- `/products/p001` renders; `/products/nope` shows 404.
- `npm run lint` and `npm run build` pass.

### Phase 6 — Chat panel with streaming and cards

```text
Phase 6 from docs/SPEC.md §8.1 and §9 (chat).
- lib/chatStream.ts: POST /api/chat with fetch + ReadableStream, parse SSE "data:" events, typed callbacks per event type, AbortController support.
- components/ChatPanel.tsx and ChatMessage.tsx: starter chips, streaming text, tool status line (human-readable summary of tool_call args), compact product cards row from the last products event, reset handling, inline errors, Stop button, send disabled while streaming. Send last 6 text messages and lastProductIds per §7.2.
- Wire into app/page.tsx right column; mobile bottom sheet. Product page "Ask about this item" opens chat prefilled.
Run lint and build. Then, with backend and Ollama running, try the three starter chips and a follow-up "does the first one come in 43?" and report what happened.
```

Checks:
- Text appears token by token; the status line shows the search; cards appear under the reply.
- Follow-up about "the first one" triggers `check_stock` with the right id.
- Stopping Ollama and sending a message shows the offline error, and the UI recovers.

### Phase 7 — Eval and hardening

```text
Phase 7 from docs/SPEC.md §13.
- scripts/eval_agent.py: runs every case in §13 against the live model N=3 times each (flag --runs), collects events from run_agent, and checks the expectations (tool called or not, normalized args, product ids shown are a subset of allowed ids, all shown products in stock in the requested size, reply text mentions no product name or price that wasn't in tool results, reply ends with a question for vague cases). Print a table and an overall pass rate, and write results to backend/eval_results.json.
- Run it. For each failing case, look at the tool-call log, then improve normalize.py, tool descriptions, or the system prompt (smallest change first). Re-run only the failing cases after each change.
Stop when the pass rate meets §13, and summarize what you changed and why.
```

Checks: see §13 targets.

---

## 12. Running locally

Prerequisites: Python 3.12, `uv`, Node.js 20+ (LTS), Ollama.

```bash
# 1. Model
ollama pull qwen3:1.7b
ollama serve            # if not already running as a service

# 2. Backend (terminal 1)
cd backend
uv sync
uv run python scripts/make_placeholder_images.py
uv run uvicorn app.main:app --reload --port 8000

# 3. Frontend (terminal 2)
cd frontend
cp .env.local.example .env.local
npm install
npm run dev
# open http://localhost:3000
```

Quick health check: `curl localhost:8000/api/health` should show `"ollama": true`.

On a laptop CPU, the 1.7B model typically answers in a few seconds. The first request after starting Ollama is slower while the model loads; set `OLLAMA_KEEP_ALIVE=30m` to keep it warm during a demo.

---

## 13. Eval cases and targets

| # | Shopper says | Expect |
|---|---|---|
| 1 | white sneakers under $60 in size 42 | `search_products` color=white, max_price≈60, size="42"; cards = exactly the 3 happy-path fixtures |
| 2 | white kicks, 42, nothing over 60 bucks | same as 1 |
| 3 | I need something nice | no tool call; one question |
| 4 | got anything for summer? | no tool call or `too_vague` path; one question with options |
| 5 | do you have Nike Air Max 90? | search (or not) but reply says the shop doesn't carry it; no invented product |
| 6 | black boots | search with color=black, query boots; cards are only black boots |
| 7 | navy hoodie in L | search returns no in-stock L for the fixture hoodie; reply says so and offers a suggestion |
| 8 | (after 1) does the first one come in 43? | `check_stock` with the first card's id, size "43" |
| 9 | (after 1) tell me more about the second one | `get_product_details` with the second card's id |
| 10 | jeans under $40 | `search_products` query jeans, max_price 40; all cards ≤ $40 |
| 11 | white sneakers under $55 in 42 | empty result; reply suggests raising budget using suggestions |
| 12 | add the first one to my cart | no tool call; says cart isn't available |
| 13 | red dress size M | correct filters; cards only red dresses with M in stock |
| 14 | something warm for winter, size L | either asks shoes vs clothing, or searches jacket/sweater/hoodie with size L; no out-of-stock items |
| 15 | cheapest running shoes | search query running; reply names the lowest-price result |

Targets with `--runs 3`:
- **Invented products: 0** across all runs (hard requirement).
- **Out-of-stock or non-matching cards: 0** across all runs (hard requirement; guaranteed by the backend if tool args are right).
- Cases 1, 2, 3, 6, 12: pass 3/3.
- Overall pass rate ≥ 85%.

If case 2 or 14 keeps failing, add the failing phrasing to the synonym map or normalization before touching the prompt.

---

## 14. Later: real product

- **Real inventory:** move from JSON to Postgres with products, variants and stock tables; sync from the store's inventory system; cache stock with a short TTL and recheck on product page.
- **Embedding search:** add hybrid search (BM25 + embeddings, e.g. a small local embedding model via Ollama, stored in pgvector), keep hard filters in SQL; the `search_products` schema stays the same.
- **Bigger or hosted model:** keep the tool contract; swap the model behind the same loop. Re-run the eval set as a regression gate for every prompt or model change.
- **Cart actions:** add `add_to_cart` / `view_cart` tools that always require an explicit user confirmation click in the UI before anything changes.
- **Accounts:** auth, saved sizes and preferences fed into the context block.
- **Usage limits:** per-session and per-IP rate limits on `/api/chat`, max message length, max turns per conversation, request timeouts, and logging of tool calls for monitoring.
- **Safety and quality:** prompt-injection checks on product text once descriptions come from merchants, analytics on zero-result searches, and human-reviewed eval sets from real queries.
