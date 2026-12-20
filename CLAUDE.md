# CLAUDE.md — Agent Commerce prototype

Read this first in every session. The full design is in `docs/SPEC.md`. Build one phase at a time, in order.

## What we are building

A demo clothes and shoes shop with an AI shopping agent. Shoppers type what they want in everyday language ("white sneakers under $60 in size 42"). The agent searches a small mock catalog and answers, and the UI shows matching products as cards.

Prototype scope: **search and answer only.** No cart, checkout, accounts, payments or auth. Do not add them, even as stubs.

## Stack

| Part | Choice |
|---|---|
| Frontend | Next.js 16 (App Router), React 19, TypeScript, Tailwind CSS |
| Backend | Python 3.12, FastAPI, Pydantic v2, uvicorn, managed with `uv` |
| Data | `backend/app/data/products.json` (under 50 products), loaded into memory at startup |
| LLM | `qwen3:1.7b` via local Ollama, Python `ollama` package, `think=False`, `stream=True` |
| Tests | pytest (backend), a scripted agent eval against the live model |

## Repo layout

```
agent-commerce/
  CLAUDE.md
  docs/SPEC.md
  backend/
    pyproject.toml
    app/
      main.py            # FastAPI app, CORS, routers
      config.py          # settings from env
      models.py          # Pydantic models (Product, Variant, ProductCard, events)
      catalog.py         # load products.json, get by id, list
      search.py          # filtering, synonyms, scoring, near-miss suggestions
      routers/products.py
      routers/chat.py    # POST /api/chat -> SSE stream
      agent/
        prompt.py        # system prompt
        tools.py         # tool JSON schemas + arg models + executors
        normalize.py     # clean up small-model tool arguments
        loop.py          # agent loop, async generator of events
      data/products.json
    scripts/
      validate_data.py
      make_placeholder_images.py
      chat_cli.py        # talk to the agent in the terminal
      eval_agent.py      # scripted eval against live Ollama
    tests/
  frontend/
    app/layout.tsx, app/page.tsx, app/products/[id]/page.tsx
    components/ProductGrid.tsx, ProductCard.tsx, ChatPanel.tsx, ChatMessage.tsx
    lib/types.ts, lib/api.ts, lib/chatStream.ts
    public/images/       # generated SVG placeholders
```

## Hard rules

1. **The agent never invents products.** Product cards are rendered only from tool results the backend produced, never from model text. The model's text is a short comment on top of those cards.
2. **Search is deterministic Python.** The LLM only picks a tool and its arguments. All filtering, stock checks and sorting happen in `search.py` and `tools.py`.
3. **Exactly three tools:** `search_products`, `check_stock`, `get_product_details`. Schemas are in `docs/SPEC.md` §6. Do not add tools without asking.
4. **Validate every tool call.** Normalize, then validate with Pydantic (`extra="forbid"`). Bad calls return a JSON error with a hint to the model; they never raise to the user.
5. **Thinking off:** always pass `think=False`. Strip any stray `<think>…</think>` text anyway.
6. **Stream everything** to the browser as Server-Sent Events using the event types in `docs/SPEC.md` §8.
7. Keep the agent loop bounded: at most 4 model rounds per user message.
8. No external network calls at runtime other than Ollama on localhost. Images are local SVGs.

## Commands

```bash
# Ollama (once)
ollama pull qwen3:1.7b

# Backend
cd backend
uv sync
uv run uvicorn app.main:app --reload --port 8000
uv run pytest -q
uv run python scripts/validate_data.py
uv run python scripts/chat_cli.py
uv run python scripts/eval_agent.py

# Frontend
cd frontend
npm install
npm run dev          # http://localhost:3000
npm run lint
npm run build
```

## Environment

`backend/.env` (optional, these are defaults):

```
OLLAMA_HOST=http://localhost:11434
OLLAMA_MODEL=qwen3:1.7b
OLLAMA_NUM_CTX=8192
OLLAMA_TEMPERATURE=0.3
CORS_ORIGINS=http://localhost:3000
```

`frontend/.env.local`:

```
NEXT_PUBLIC_API_URL=http://localhost:8000
```

## Conventions

- Python: type hints everywhere, small pure functions in `search.py` and `normalize.py` so they are easy to unit test. Log every tool call (name, raw args, normalized args, result count or error) at INFO.
- TypeScript: strict mode, shared types in `lib/types.ts` that mirror the backend Pydantic models.
- Prices are USD floats with 2 decimals. Shoe sizes are EU strings "36"–"46". Clothing sizes are "XS","S","M","L","XL". Colors are lowercase words from the fixed palette in `docs/SPEC.md` §4.
- Before saying a phase is done, run its acceptance checks from `docs/SPEC.md` §11 and report the results.

## Sub-agents & model assignment

Delegate work to the project sub-agents in `.claude/agents/`. This section counts as an explicit request to use them.

| Work | Agent | Model |
|---|---|---|
| Architecture decisions, phase planning, design and phase reviews | `architect` | Opus |
| Implementation: new features, refactors | `implementer` | Sonnet |
| Simple edits, formatting, renaming, small data edits | `editor` | Haiku |
| Review of security-sensitive changes (always) | `security-reviewer` | Opus |

Flow for each phase:
1. `implementer` builds the phase straight from its SPEC §11 prompt (`architect` plans up front only when the phase raises a real design question) and runs the SPEC §11 checks. Small mechanical follow-ups go to `editor`.
2. If any change touches a security-sensitive area, `security-reviewer` must return PASS before the phase is done, no matter which agent or model made the change. Security-sensitive areas: `agent/normalize.py`, `agent/tools.py`, `agent/prompt.py`, `agent/loop.py`, `routers/chat.py`, `main.py`, `config.py`, frontend code that renders model text, dependency changes, and any network call.
3. `architect` does the final review of the phase.

Escalation: `editor` replies `ESCALATE TO implementer` when a task needs logic changes. `implementer` ends its report with `NEEDS SECURITY REVIEW: <files>` when step 3 applies.

The main session coordinates and relays results. It does not redo work it has delegated.
