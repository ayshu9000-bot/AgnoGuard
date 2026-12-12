"""Controlled target for performance tests: one fast, one slow and one broken endpoint."""

import asyncio

from fastapi import FastAPI, HTTPException

app = FastAPI(title="Perf target", version="1.0.0")


@app.get("/fast")
async def fast() -> dict[str, bool]:
    return {"ok": True}


@app.get("/slow")
async def slow() -> dict[str, bool]:
    await asyncio.sleep(0.4)  # always over a 300 ms p95 threshold
    return {"ok": True}


@app.get("/boom")
async def boom() -> dict[str, bool]:
    raise HTTPException(503, "down")
