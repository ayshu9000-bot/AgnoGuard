"""The gateway between the Browser Use agent and everything else. Runs in its own container.

The agent's container sits on an internal network whose only other member is this gateway, so
everything the agent (or code its model writes) sends goes through here:

  :3128  web proxy. Only the app under test, over plain HTTP. GET / HEAD / OPTIONS always;
         other methods only when the owner approved form submits. HTTPS tunnels (CONNECT) and
         every other site are refused. Test-login headers are added here: they never enter the
         agent's container.
  :3129  model relay. POST /v1/chat/completions goes to AgnoGuard's backend, which checks the run
         token and adds the real AI key. POST /mark/<n> marks the start of journey n in the log.

Every request is logged to stdout as one JSON line. That log, not the agent's own report, is
what AgnoGuard judges journeys by. Standard library only.
"""

import asyncio
import json
import sys
import time
from urllib.parse import urlsplit

SAFE = {"GET", "HEAD", "OPTIONS"}
HOP = {"connection", "proxy-connection", "keep-alive", "proxy-authorization", "proxy-authenticate", "te", "trailer", "upgrade", "transfer-encoding"}
MAX_HEAD = 64 * 1024
MAX_BODY = 4 * 1024 * 1024
CFG: dict = {}
STATE = {"journey": 0}


def log(**entry) -> None:
    print(json.dumps({"ts": round(time.time(), 3), "j": STATE["journey"], **entry}), flush=True)


async def read_head(reader: asyncio.StreamReader) -> tuple[str, list[tuple[str, str]]] | None:
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError, asyncio.TimeoutError, ConnectionError):
        return None
    if len(raw) > MAX_HEAD:
        return None
    lines = raw.decode("latin-1").split("\r\n")
    headers = []
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers.append((k.strip(), v.strip()))
    return lines[0], headers


async def read_body(reader: asyncio.StreamReader, headers: list[tuple[str, str]]) -> bytes | None:
    """The request body by Content-Length. Chunked request bodies are refused (None)."""
    h = {k.lower(): v for k, v in headers}
    if "chunked" in h.get("transfer-encoding", "").lower():
        return None
    n = int(h.get("content-length", "0") or 0)
    if n > MAX_BODY:
        return None
    return await reader.readexactly(n) if n else b""


async def reply(writer: asyncio.StreamWriter, status: int, text: str) -> None:
    body = text.encode()
    writer.write(f"HTTP/1.1 {status} {text}\r\nContent-Type: text/plain\r\nContent-Length: {len(body)}\r\nConnection: close\r\n\r\n".encode() + body)
    try:
        await writer.drain()
    finally:
        writer.close()


async def pipe_response(upstream: asyncio.StreamReader, writer: asyncio.StreamWriter, timeout: float) -> int:
    """Copy the upstream response to the client as it comes; returns its status code."""
    first = await asyncio.wait_for(upstream.readline(), timeout)
    try:
        status = int(first.split()[1])
    except (IndexError, ValueError):
        status = 0
    writer.write(first)
    while chunk := await asyncio.wait_for(upstream.read(65536), timeout):
        writer.write(chunk)
        await writer.drain()
    return status


async def forward(host: str, port: int, request_line: str, headers: list[tuple[str, str]], body: bytes, writer: asyncio.StreamWriter, timeout: float) -> int:
    reader_up, writer_up = await asyncio.wait_for(asyncio.open_connection(host, port), 10)
    try:
        out = [request_line] + [f"{k}: {v}" for k, v in headers if k.lower() not in HOP and k.lower() != "content-length"]
        out += [f"Content-Length: {len(body)}"] if body or request_line.split()[0] not in SAFE else []
        out += ["Connection: close", "", ""]
        writer_up.write("\r\n".join(out).encode("latin-1") + body)
        await writer_up.drain()
        return await pipe_response(reader_up, writer, timeout)
    finally:
        writer_up.close()


async def web(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await read_head(reader)
        if head is None:
            writer.close()
            return
        line, headers = head
        parts = line.split()
        if len(parts) != 3:
            return await reply(writer, 400, "Bad Request")
        method, target, version = parts
        if method == "CONNECT":
            log(kind="web", m=method, url=target, s=None, blocked="outside", why="HTTPS to other sites isn't allowed")
            return await reply(writer, 403, "Forbidden")
        u = urlsplit(target)
        t = CFG["target"]
        port = u.port or (443 if u.scheme == "https" else 80)
        if u.scheme != t["scheme"] or (u.hostname or "").lower() != t["host"] or port != t["port"]:
            log(kind="web", m=method, url=target[:300], s=None, blocked="outside", why="Not the app under test")
            return await reply(writer, 403, "Forbidden")
        path = (u.path or "/") + (f"?{u.query}" if u.query else "")
        if method not in SAFE and not CFG.get("allowWrites"):
            log(kind="web", m=method, url=path[:300], s=None, blocked="approval", why="Changes data: needs approval")
            return await reply(writer, 403, "Forbidden")
        body = await read_body(reader, headers)
        if body is None:
            log(kind="web", m=method, url=path[:300], s=None, blocked="body", why="Request body not allowed")
            return await reply(writer, 413, "Payload Too Large")
        headers = [(k, v) for k, v in headers if k.lower() not in {h.lower() for h in CFG.get("headers", {})}]
        headers += list(CFG.get("headers", {}).items())  # test login, for the app only
        up = CFG["upstream"]
        started = time.monotonic()
        try:
            status = await forward(up["host"], up["port"], f"{method} {path} {version}", headers, body, writer, 60)
        except (OSError, asyncio.TimeoutError) as exc:
            log(kind="web", m=method, url=path[:300], s=None, error=type(exc).__name__)
            return await reply(writer, 502, "Bad Gateway")
        log(kind="web", m=method, url=path[:300], s=status, ms=int((time.monotonic() - started) * 1000))
        writer.close()
    except Exception as exc:  # never let one connection stop the gateway
        log(kind="error", error=f"{type(exc).__name__}")
        writer.close()


async def llm(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        head = await read_head(reader)
        if head is None:
            writer.close()
            return
        line, headers = head
        parts = line.split()
        if len(parts) != 3 or parts[0] != "POST":
            return await reply(writer, 404, "Not Found")
        path = parts[1]
        if path.startswith("/mark/"):
            try:
                STATE["journey"] = int(path.removeprefix("/mark/"))
            except ValueError:
                return await reply(writer, 400, "Bad Request")
            log(kind="mark")
            return await reply(writer, 200, "OK")
        if path.rstrip("/") != "/v1/chat/completions":
            return await reply(writer, 404, "Not Found")
        body = await read_body(reader, headers)
        if body is None:
            return await reply(writer, 413, "Payload Too Large")
        relay = CFG["llm"]
        keep = [(k, v) for k, v in headers if k.lower() in ("authorization", "content-type", "accept")]
        keep.append(("Host", f"{relay['host']}:{relay['port']}"))
        try:
            status = await forward(relay["host"], relay["port"], f"POST {relay['path']} HTTP/1.1", keep, body, writer, 200)
        except (OSError, asyncio.TimeoutError) as exc:
            log(kind="llm", s=None, error=type(exc).__name__)
            return await reply(writer, 502, "Bad Gateway")
        log(kind="llm", s=status)
        writer.close()
    except Exception as exc:
        log(kind="error", error=f"{type(exc).__name__}")
        writer.close()


async def main() -> None:
    CFG.update(json.loads(open(sys.argv[1], encoding="utf-8").read()))
    CFG["target"]["host"] = CFG["target"]["host"].lower()
    a = await asyncio.start_server(web, "0.0.0.0", 3128, limit=MAX_HEAD)
    b = await asyncio.start_server(llm, "0.0.0.0", 3129, limit=MAX_HEAD)
    log(kind="ready")
    async with a, b:
        await asyncio.gather(a.serve_forever(), b.serve_forever())


if __name__ == "__main__":
    asyncio.run(main())
