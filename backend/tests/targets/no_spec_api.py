"""A running app that exposes no API spec (docs disabled)."""

from fastapi import FastAPI

app = FastAPI(openapi_url=None, docs_url=None, redoc_url=None)


@app.get("/")
def home() -> dict[str, str]:
    return {"hello": "world"}
