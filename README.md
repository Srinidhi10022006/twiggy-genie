# 🍽️ Twiggy Genie

Order food by chatting with an AI. Diet, allergy and confirmation rules are enforced in code.

**Live app:** https://twiggy-genie-one-iota.vercel.app

## Features
- Sign up with diet, allergies, city and budget
- Chat ordering with visible tool steps and a cart panel
- MCP server: `search_restaurants`, `get_menu`, `add_to_cart`, `view_cart`, `preview_order`, `place_order`, `track_order`, `cancel_order`
- Orders need a single-use confirmation id; above ₹2,000 needs a second confirmation

## Tech stack
Python, FastAPI, MCP Python SDK, SQLAlchemy, Neon Postgres, Groq, Vercel

## Get a test token
```bash
curl -X POST https://twiggy-genie-one-iota.vercel.app/api/eval/token \
  -H "Content-Type: application/json" \
  -d '{"diet":"veg","allergens":["peanut"],"city":"Bengaluru","budget":500}'
```
Use it as `Authorization: Bearer <token>` on the MCP endpoint (Streamable HTTP).

## Run locally
```bash
pip install -r requirements.txt
uvicorn main:app --port 8000
```
Set `GROQ_API_KEY` for the chat agent. Set `DATABASE_URL` for Postgres, or SQLite is used.

## Evals
`python eval.py` runs 25 sample intents against the live app.

**Results:** not yet run.

## Limitations
- Set allergies in your profile; ones typed in chat are not enforced.
- External MCP clients must ask their user before placing an order.
- Opening hours and live order tracking are not implemented.

