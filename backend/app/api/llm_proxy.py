"""POST /llm-proxy/v1/chat/completions: the model relay for agents in containers (see app/llm_proxy.py).
No session cookie: a one-time run token (Authorization: Bearer agr_...) is the only way in."""

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from .. import llm_proxy

router = APIRouter(tags=["llm-proxy"])
MAX_BODY = 4 * 1024 * 1024


@router.post("/llm-proxy/v1/chat/completions", include_in_schema=False)
async def chat_completions(request: Request) -> JSONResponse:
    auth = request.headers.get("authorization", "")
    token = auth.removeprefix("Bearer ").strip() if auth.startswith("Bearer ") else ""
    if not token.startswith("agr_"):
        return JSONResponse({"error": {"message": "Run token required"}}, status_code=401)
    raw = bytearray()
    async for chunk in request.stream():  # stop reading at the limit instead of buffering it all
        raw += chunk
        if len(raw) > MAX_BODY:
            return JSONResponse({"error": {"message": "Request too large"}}, status_code=413)
    try:
        body = json.loads(raw)
        if not isinstance(body, dict):
            raise ValueError
    except ValueError:
        return JSONResponse({"error": {"message": "Body must be a JSON object"}}, status_code=400)
    from starlette.concurrency import run_in_threadpool

    try:
        status, data = await run_in_threadpool(llm_proxy.complete, token, body)
    except llm_proxy.ProxyError as exc:
        return JSONResponse({"error": {"message": str(exc)}}, status_code=exc.status)
    return JSONResponse(data, status_code=status)
