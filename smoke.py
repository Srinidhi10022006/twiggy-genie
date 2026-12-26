"""Run the server first, then: python smoke.py"""
import asyncio, httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamablehttp_client
BASE = "http://127.0.0.1:8000"

async def main():
    token = httpx.post(f"{BASE}/api/eval/token", json={"diet": "veg", "allergens": ["peanut"], "city": "Bengaluru"}).json()["token"]
    assert httpx.post(f"{BASE}/mcp", json={}).status_code == 401
    async with streamablehttp_client(f"{BASE}/mcp", headers={"Authorization": f"Bearer {token}"}) as (r, w, _):
        async with ClientSession(r, w) as s:
            await s.initialize()
            call = s.call_tool
            print("tools:", [t.name for t in (await s.list_tools()).tools])
            found = (await call("search_restaurants", {"max_price": 300})).structuredContent["dishes"]
            await call("add_to_cart", {"dish_id": found[0]["dish_id"]})
            assert (await call("place_order", {"confirmation_id": "fake"})).isError
            old = (await call("preview_order", {})).structuredContent["confirmation_id"]
            await call("add_to_cart", {"dish_id": found[0]["dish_id"], "quantity": 2})
            assert (await call("place_order", {"confirmation_id": old})).isError, "stale id accepted"
            cid = (await call("preview_order", {})).structuredContent["confirmation_id"]
            order = (await call("place_order", {"confirmation_id": cid})).structuredContent
            assert (await call("place_order", {"confirmation_id": cid})).isError, "id reused"
            print("order:", order)
    print("ALL CHECKS PASSED")

asyncio.run(main())
