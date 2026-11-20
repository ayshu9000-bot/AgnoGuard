"""Controlled target behind a login: every request needs X-Api-Key, else 401.
Behind the login, GET /items/{item_id} crashes for 0 (allowed by the spec)."""

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi import Path as FPath

KEY = "test-secret-key-12345"


def require_key(x_api_key: str | None = Header(default=None)) -> None:
    if x_api_key != KEY:
        raise HTTPException(401, "Missing or wrong API key")


app = FastAPI(title="Auth API", version="1.0.0", dependencies=[Depends(require_key)])


@app.get("/items/{item_id}", responses={401: {"description": "No key"}, 404: {"description": "Not found"}})
def get_item(item_id: int = FPath(ge=0)) -> dict:
    if item_id == 0:
        raise RuntimeError("crash behind the login")
    return {"id": item_id}
