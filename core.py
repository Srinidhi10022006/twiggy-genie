"""All business rules live here. REST and MCP both call these functions."""
import hashlib, hmac, json, math, os, secrets, time
from sqlalchemy import (JSON, Column, Float, Integer, MetaData, String, Table,
                        create_engine, insert, select, update)

url = os.getenv("DATABASE_URL", "sqlite:///twiggy.db")
if url.startswith(("postgres://", "postgresql://")):
    url = "postgresql+psycopg://" + url.split("://", 1)[1]
engine = create_engine(url, pool_pre_ping=True)
md = MetaData()
users = Table("users", md, Column("id", Integer, primary_key=True), Column("email", String, unique=True),
              Column("password", String), Column("token_hash", String, index=True),
              Column("profile", JSON), Column("cart", JSON))
confirmations = Table("confirmations", md, Column("id", String, primary_key=True), Column("user_id", Integer),
                      Column("digest", String), Column("expires", Float), Column("used", Integer))
orders = Table("orders", md, Column("id", String, primary_key=True), Column("user_id", Integer),
               Column("items", JSON), Column("total", Integer), Column("created", Float), Column("cancelled", Integer))
md.create_all(engine)

load = lambda n: json.load(open(os.path.join(os.path.dirname(__file__), "data", n)))
RESTAURANTS = {r["id"]: r for r in load("restaurants.json")}
DISHES = {d["id"]: d for d in load("dishes.json")}
CITIES = {"Bengaluru": (12.9716, 77.5946), "Mumbai": (19.076, 72.8777), "Delhi": (28.6139, 77.209),
          "Hyderabad": (17.385, 78.4867), "Chennai": (13.0827, 80.2707), "Pune": (18.5204, 73.8567)}
DIETS = {"veg": {"veg"}, "jain": {"veg"}, "eggetarian": {"veg", "egg"}, "nonveg": {"veg", "egg", "nonveg"}}
ALLERGENS = {a for d in DISHES.values() for a in d["allergens"]}
HIGH_VALUE, TTL = 2000, 600

class Refused(Exception):
    pass

sha = lambda s: hashlib.sha256(s.encode()).hexdigest()

def clean_profile(p):
    allergens = [a.strip().lower().replace(" ", "_") for a in p.get("allergens", [])]
    if p.get("diet") not in DIETS or p.get("city") not in CITIES:
        raise Refused(f"diet must be one of {list(DIETS)}, city one of {list(CITIES)}")
    if set(allergens) - ALLERGENS:
        raise Refused(f"allergens must be from {sorted(ALLERGENS)}")
    lat, lng = CITIES[p["city"]]
    return {"diet": p["diet"], "city": p["city"], "allergens": allergens, "budget": p.get("budget"),
            "address": p.get("address"), "lat": p.get("lat") or lat, "lng": p.get("lng") or lng}

def pw_hash(password, salt=None):
    salt = salt or secrets.token_hex(16)
    return salt + "$" + hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000).hex()

def create_user(profile, email=None, password=None):
    token = secrets.token_urlsafe(32)
    with engine.begin() as c:
        if email and c.execute(select(users.c.id).where(users.c.email == email)).first():
            raise Refused("email already registered")
        c.execute(insert(users).values(email=email, password=password and pw_hash(password),
                  token_hash=sha(token), profile=clean_profile(profile), cart={}))
    return token

def login(email, password):
    with engine.begin() as c:
        u = c.execute(select(users).where(users.c.email == email)).mappings().first()
        if not u or not hmac.compare_digest(pw_hash(password, u["password"].split("$")[0]), u["password"]):
            raise Refused("wrong email or password")
        token = secrets.token_urlsafe(32)
        c.execute(update(users).where(users.c.id == u["id"]).values(token_hash=sha(token)))
    return token

def user_for(token):
    with engine.connect() as c:
        u = c.execute(select(users).where(users.c.token_hash == sha(token))).mappings().first()
    return dict(u) if u else None

def eta(r, p, prep):
    a, b, x, y = map(math.radians, (r["lat"], r["lng"], p["lat"], p["lng"]))
    km = 12742 * math.asin(math.sqrt(math.sin((x-a)/2)**2 + math.cos(a)*math.cos(x)*math.sin((y-b)/2)**2))
    return round(prep + km / 25 * 60)  # assumes 25 km/h

def blocked(d, p):
    """Why this dish is unsafe for this user, or None."""
    if d["veg_type"] not in DIETS[p["diet"]] or (p["diet"] == "jain" and not d["jain_friendly"]):
        return f"breaks your {p['diet']} diet"
    hit = set(d["allergens"]) & set(p["allergens"])
    if hit:
        return "contains your allergen: " + ", ".join(sorted(hit))

def public_dish(d, p):  # restaurant descriptions are never returned anywhere
    r = RESTAURANTS[d["restaurant_id"]]
    return {"dish_id": d["id"], "name": d["name"], "price": d["price"], "spice_level": d["spice_level"],
            "rating": d["rating"], "restaurant_id": r["id"], "restaurant": r["name"],
            "eta_minutes": eta(r, p, d["prep_minutes"])}

def search(u, query="", cuisine=None, max_price=None, min_rating=0, max_eta=None, min_spice=0, limit=10):
    p, out = u["profile"], []
    for d in DISHES.values():
        r = RESTAURANTS[d["restaurant_id"]]
        if (r["city"] != p["city"] or not r["is_open"] or blocked(d, p)
                or (cuisine and cuisine.lower() != r["cuisine"].lower())
                or query.lower() not in d["name"].lower() or r["rating"] < min_rating
                or d["spice_level"] < min_spice or (max_price and d["price"] > max_price)):
            continue
        item = public_dish(d, p)
        if not max_eta or item["eta_minutes"] <= max_eta:
            out.append(item)
    return sorted(out, key=lambda i: (-i["rating"], i["eta_minutes"]))[:min(limit, 25)]

def menu(u, restaurant_id):
    r = RESTAURANTS.get(restaurant_id)
    if not r:
        raise Refused("restaurant not found")
    p = u["profile"]
    return {"restaurant_id": r["id"], "name": r["name"], "is_open": r["is_open"],
            "dishes": [public_dish(d, p) for d in DISHES.values()
                       if d["restaurant_id"] == r["id"] and not blocked(d, p)]}

def view_cart(u):
    p = u["profile"]
    items = [{**public_dish(DISHES[i], p), "quantity": q} for i, q in (user_cart(u["id"])).items()]
    return {"items": items, "total": sum(i["price"] * i["quantity"] for i in items)}

def user_cart(uid):
    with engine.connect() as c:
        return c.execute(select(users.c.cart).where(users.c.id == uid)).scalar_one()

def add_to_cart(u, dish_id, quantity=1):
    """Sets the quantity of a dish; 0 removes it."""
    cart = dict(user_cart(u["id"]))
    d = DISHES.get(dish_id)
    if not d:
        raise Refused("dish not found")
    if not 0 <= quantity <= 50:
        raise Refused("quantity must be 0 to 50")
    if quantity == 0:
        cart.pop(dish_id, None)
    else:
        r = RESTAURANTS[d["restaurant_id"]]
        if not r["is_open"] or r["city"] != u["profile"]["city"]:
            raise Refused("restaurant is closed or does not deliver to your city")
        if reason := blocked(d, u["profile"]):
            raise Refused(f"cannot add {d['name']}: it {reason}")
        if any(DISHES[i]["restaurant_id"] != r["id"] for i in cart):
            raise Refused("cart holds another restaurant; remove those items first")
        cart[dish_id] = quantity
    with engine.begin() as c:
        c.execute(update(users).where(users.c.id == u["id"]).values(cart=cart))
    return view_cart(u)

def digest(u, cart):
    return sha(json.dumps([cart["items"], u["profile"]], sort_keys=True))

def preview(u):
    cart = view_cart(u)
    if not cart["items"]:
        raise Refused("cart is empty")
    cid = secrets.token_urlsafe(16)
    with engine.begin() as c:
        c.execute(insert(confirmations).values(id=cid, user_id=u["id"], digest=digest(u, cart),
                  expires=time.time() + TTL, used=0))
    budget = u["profile"]["budget"]
    return {"confirmation_id": cid, **cart, "over_budget": bool(budget and cart["total"] > budget),
            "needs_high_value_ack": cart["total"] > HIGH_VALUE, "expires_in_seconds": TTL}

def place_order(u, confirmation_id, high_value_ack=False):
    cart = view_cart(u)
    for i in cart["items"]:  # re-check safety at the last moment
        d = DISHES[i["dish_id"]]
        if blocked(d, u["profile"]) or not RESTAURANTS[d["restaurant_id"]]["is_open"]:
            raise Refused("cart is no longer valid")
    if cart["total"] > HIGH_VALUE and not high_value_ack:
        raise Refused(f"total is above ₹{HIGH_VALUE}: ask the user again, then set high_value_ack")
    with engine.begin() as c:  # single use: only one caller can flip used from 0 to 1
        ok = c.execute(update(confirmations).where(
            confirmations.c.id == confirmation_id, confirmations.c.user_id == u["id"],
            confirmations.c.used == 0, confirmations.c.expires > time.time(),
            confirmations.c.digest == digest(u, cart)).values(used=1)).rowcount
        if ok != 1 or not cart["items"]:
            raise Refused("confirmation id is invalid, expired, used, or the cart changed: preview again")
        oid = "O" + secrets.token_hex(6)
        c.execute(insert(orders).values(id=oid, user_id=u["id"], items=cart["items"], total=cart["total"],
                  created=time.time(), cancelled=0))
        c.execute(update(users).where(users.c.id == u["id"]).values(cart={}))
    return track(u, oid)

STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]
STEP = int(os.getenv("STATUS_STEP_SECONDS", "60"))  # simulator speed

def track(u, order_id):
    with engine.connect() as c:
        o = c.execute(select(orders).where(orders.c.id == order_id, orders.c.user_id == u["id"])).mappings().first()
    if not o:
        raise Refused("order not found")
    status = "CANCELLED" if o["cancelled"] else STAGES[min(int((time.time() - o["created"]) // STEP), 4)]
    return {"order_id": o["id"], "status": status, "total": o["total"]}

def cancel(u, order_id):
    if track(u, order_id)["status"] not in ("PLACED", "ACCEPTED"):
        raise Refused("too late to cancel, or already cancelled")
    with engine.begin() as c:
        c.execute(update(orders).where(orders.c.id == order_id, orders.c.user_id == u["id"]).values(cancelled=1))
    return track(u, order_id)
