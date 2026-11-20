"""A small local API with deliberate bugs, used as a controlled test target.

Known defects (each should be found by API testing):
- GET /items/{item_id}: id 0 (allowed by the spec) crashes the server (500).
- GET /users/{user_id}: response doesn't match its schema (id returned as string).
- POST /orders: accepts invalid bodies (missing validation) — state-changing.
Everything else is correct.
"""

from fastapi import Body, FastAPI, HTTPException, Query
from fastapi import Path as FPath
from fastapi.responses import JSONResponse
from pydantic import BaseModel

app = FastAPI(title="Buggy Shop API", version="1.0.0")


class Item(BaseModel):
    id: int
    name: str


class User(BaseModel):
    id: int
    email: str


ITEMS = {1: Item(id=1, name="Mug"), 2: Item(id=2, name="Lamp")}


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/items", response_model=list[Item])
def list_items(limit: int = Query(10, ge=1, le=50)) -> list[Item]:
    return list(ITEMS.values())[:limit]


@app.get("/items/{item_id}", response_model=Item, responses={404: {"description": "Not found"}})
def get_item(item_id: int = FPath(ge=0)) -> Item:
    # 0 is valid per the spec, and the boundary is always tested, so the crash is found
    # deterministically, not only when random inputs happen to hit it.
    if item_id <= 0:
        raise RuntimeError("bad id")  # BUG: unhandled → 500
    if item_id not in ITEMS:
        raise HTTPException(404, "Not found")
    return ITEMS[item_id]


@app.get("/users/{user_id}", response_model=User, responses={404: {"description": "Not found"}})
def get_user(user_id: int):
    if user_id > 1000:
        raise HTTPException(404, "Not found")
    return JSONResponse({"id": str(user_id), "email": "a@example.com"})  # BUG: id is a string


ORDER_SCHEMA = {
    "type": "object",
    "required": ["itemId", "quantity"],
    "properties": {"itemId": {"type": "integer"}, "quantity": {"type": "integer", "minimum": 1}},
    "additionalProperties": False,
}


@app.post(
    "/orders",
    status_code=201,
    openapi_extra={"requestBody": {"required": True, "content": {"application/json": {"schema": ORDER_SCHEMA}}}},
    responses={201: {"description": "Created"}, 422: {"description": "Invalid"}},
)
def create_order(body: dict = Body(...)) -> dict:  # BUG: body not validated against ORDER_SCHEMA
    return {"ok": True}
