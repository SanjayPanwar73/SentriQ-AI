"""Two isolated synthetic storefronts exposing the same API contract."""
import hashlib
import secrets
from threading import Lock
from typing import Annotated

from fastapi import Depends, FastAPI, HTTPException, Path, Response
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field


class Product(BaseModel):
    sku: str
    name: str
    price_cents: int = Field(ge=0)


class Inventory(BaseModel):
    sku: str
    available: int = Field(ge=0)


class Store(BaseModel):
    name: str
    currency: str


class Customer(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9_]{3,32}$")
    password: str = Field(min_length=10, max_length=128)


class Purchase(BaseModel):
    sku: str
    quantity: int = Field(gt=0, le=20)


class Order(Purchase):
    id: str
    status: str


CATALOG = {
    "P100": Product(sku="P100", name="Field journal", price_cents=1600),
    "P200": Product(sku="P200", name="Desk tray", price_cents=2400),
}
Sku = Annotated[str, Path(examples=["P100"])]


def storefront(faulty: bool) -> FastAPI:
    store = FastAPI(title="Fieldwork Store API", version="1.0.0")
    stock = {"P100": 18, "P200": 12}
    users, sessions, orders = {}, {}, {}
    lock = Lock()
    bearer = HTTPBearer()

    def current_customer(credentials: HTTPAuthorizationCredentials = Depends(bearer)) -> str:
        owner = sessions.get(credentials.credentials)
        if not owner:
            raise HTTPException(401, "Sign in to the synthetic store")
        return owner

    @store.get("/store", response_model=Store, summary="Read store details")
    def metadata():
        return Store(name="Fieldwork", currency="USD")

    @store.get("/products", response_model=list[Product], summary="List products")
    def products():
        return list(CATALOG.values())

    @store.get("/products/{sku}", response_model=Product, summary="Read a product")
    def product(sku: Sku):
        if sku not in CATALOG:
            raise HTTPException(404, "Product does not exist")
        row = CATALOG[sku]
        if faulty:
            return JSONResponse(row.model_dump(), status_code=202)
        return row

    @store.get("/inventory/{sku}", response_model=Inventory, summary="Read available stock")
    def inventory(sku: Sku):
        if sku not in stock:
            raise HTTPException(404, "Product does not exist")
        if faulty:
            return JSONResponse({"sku": sku, "available": str(stock[sku])})
        return Inventory(sku=sku, available=stock[sku])

    @store.post("/customers", status_code=201, summary="Register a demo customer")
    def register(form: Customer):
        salt = secrets.token_bytes(16)
        password_hash = hashlib.scrypt(form.password.encode(), salt=salt, n=16384, r=8, p=1)
        with lock:
            if form.username in users:
                raise HTTPException(409, "Username already in use")
            if len(users) >= 200:
                raise HTTPException(429, "Demo customer capacity reached")
            users[form.username] = salt, password_hash
        return {"username": form.username}

    @store.post("/sessions", summary="Sign in to the demo store")
    def login(form: Customer):
        record = users.get(form.username)
        if not record or not secrets.compare_digest(record[1], hashlib.scrypt(
            form.password.encode(), salt=record[0], n=16384, r=8, p=1
        )):
            raise HTTPException(401, "Invalid credentials")
        with lock:
            for old in [key for key, owner in sessions.items() if owner == form.username]:
                del sessions[old]
            token = secrets.token_urlsafe(32)
            sessions[token] = form.username
        return {"access_token": token}

    @store.get("/profile", summary="Read your demo profile")
    def profile(owner: str = Depends(current_customer)):
        return {"username": owner}

    @store.post("/orders", response_model=Order, status_code=201, summary="Place an order")
    def create_order(form: Purchase, owner: str = Depends(current_customer)):
        with lock:
            if form.sku not in stock or stock[form.sku] < form.quantity:
                raise HTTPException(409, "Insufficient inventory")
            order = Order(**form.model_dump(), id=secrets.token_hex(8), status="confirmed")
            stock[form.sku] -= form.quantity
            orders[order.id] = (owner, order)
            return order

    @store.delete("/orders/{order_id}", status_code=204, summary="Cancel your order")
    def cancel_order(order_id: str, owner: str = Depends(current_customer)):
        with lock:
            record = orders.get(order_id)
            if not record or owner != record[0]:
                raise HTTPException(404, "Order does not exist")
            order = record[1]
            if order.status == "confirmed":
                order.status = "cancelled"
                stock[order.sku] += order.quantity
        return Response(status_code=204)

    return store


app = FastAPI(title="SentriQ demonstration service")
app.mount("/faulty", storefront(True))
app.mount("/corrected", storefront(False))


@app.get("/health")
def health():
    return {"status": "ok"}
