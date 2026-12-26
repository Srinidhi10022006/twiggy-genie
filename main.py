import contextlib
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from pydantic import BaseModel
import core

class Dish(BaseModel):
    dish_id: str; name: str; price: int; spice_level: int; rating: float
    restaurant_id: str; restaurant: str; eta_minutes: int
class Line(Dish):
    quantity: int
class Results(BaseModel):
    dishes: list[Dish]
class Menu(Results):
    restaurant_id: str; name: str; is_open: bool
class Cart(BaseModel):
    items: list[Line]; total: int
class Preview(Cart):
    confirmation_id: str; over_budget: bool; needs_high_value_ack: bool; expires_in_seconds: int
class Order(BaseModel):
    order_id: str; status: str; total: int

mcp = FastMCP("twiggy", stateless_http=True, json_response=True,
              transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False))

def who(ctx: Context):
    token = ctx.request_context.request.headers.get("authorization", "").removeprefix("Bearer ")
    if not (u := core.user_for(token)):
        raise core.Refused("invalid token")
    return u

@mcp.tool()
def search_restaurants(ctx: Context, query: str = "", cuisine: str | None = None, max_price: int | None = None,
                       min_rating: float = 0, max_eta: int | None = None, min_spice: int = 0) -> Results:
    """Search dishes from open restaurants in the user's city, already filtered for diet and allergens."""
    return Results(dishes=core.search(who(ctx), query, cuisine, max_price, min_rating, max_eta, min_spice))

@mcp.tool()
def get_menu(ctx: Context, restaurant_id: str) -> Menu:
    """Menu of one restaurant, without dishes unsafe for this user."""
    return Menu(**core.menu(who(ctx), restaurant_id))

@mcp.tool()
def add_to_cart(ctx: Context, dish_id: str, quantity: int = 1) -> Cart:
    """Set the quantity of a dish in the cart. 0 removes it."""
    return Cart(**core.add_to_cart(who(ctx), dish_id, quantity))

@mcp.tool()
def view_cart(ctx: Context) -> Cart:
    """Show the cart."""
    return Cart(**core.view_cart(who(ctx)))

@mcp.tool()
def preview_order(ctx: Context) -> Preview:
    """Preview the order and get a confirmation id. Show it to the user and wait for a yes."""
    return Preview(**core.preview(who(ctx)))

@mcp.tool()
def place_order(ctx: Context, confirmation_id: str, high_value_ack: bool = False) -> Order:
    """Place the order only after the user agreed. high_value_ack needs a second yes above Rs 2000."""
    return Order(**core.place_order(who(ctx), confirmation_id, high_value_ack))

@mcp.tool()
def track_order(ctx: Context, order_id: str) -> Order:
    """Current status of an order."""
    return Order(**core.track(who(ctx), order_id))

@mcp.tool()
def cancel_order(ctx: Context, order_id: str) -> Order:
    """Cancel an order that is not yet being prepared."""
    return Order(**core.cancel(who(ctx), order_id))

mcp_app = mcp.streamable_http_app()

@contextlib.asynccontextmanager
async def lifespan(_):
    async with mcp.session_manager.run():
        yield

app = FastAPI(lifespan=lifespan)

@app.middleware("http")
async def auth_mcp(request: Request, call_next):
    if request.url.path.startswith("/mcp"):
        token = request.headers.get("authorization", "").removeprefix("Bearer ")
        if not core.user_for(token):
            return JSONResponse({"error": "invalid token"}, 401)
    return await call_next(request)

@app.exception_handler(core.Refused)
async def refused(_, e):
    return JSONResponse({"error": str(e)}, 400)

class Profile(BaseModel):
    diet: str; city: str; allergens: list[str] = []; budget: int | None = None
    address: str | None = None; lat: float | None = None; lng: float | None = None
class Signup(Profile):
    email: str; password: str
class Login(BaseModel):
    email: str; password: str

@app.get("/health")
def health():
    return {"ok": True}

@app.post("/api/eval/token")
def eval_token(p: Profile):
    return {"token": core.create_user(p.model_dump())}

@app.post("/api/signup")
def signup(s: Signup):
    return {"token": core.create_user(s.model_dump(), s.email, s.password)}

@app.post("/api/login")
def log_in(body: Login):
    return {"token": core.login(body.email, body.password)}

import agent
app.include_router(agent.router)
app.mount("/", mcp_app)  # serves /mcp
