"""Egress allowlist proxy for scanner containers. Runs in its own container (standard library only).

A scanner that needs the internet (rules, vulnerability data) sits on an internal Docker network whose
only other member is this proxy. It lets through HTTPS tunnels (CONNECT) to port 443 of allowlisted
host names, and nothing else: no plain HTTP, no other ports, and never a private, loopback or
link-local address (cloud metadata, the host, other containers), even when an allowed name resolves to one.
Every request is logged to stdout as one JSON line.

Usage: python egress_proxy.py config.json   where config is {"hosts": ["semgrep.dev", "*.ghcr.io"]}
"""

import asyncio
import ipaddress
import json
import sys
import time

PORT = 3128
ALLOWED_PORTS = {443}
MAX_HEAD = 16 * 1024
IDLE_S = 120


def host_allowed(host: str, patterns: list[str]) -> bool:
    """Exact names, or `*.example.com` for subdomains (not the bare domain)."""
    host = host.lower().rstrip(".")
    for pattern in patterns:
        pattern = pattern.lower()
        if pattern.startswith("*."):
            if host.endswith(pattern[1:]) and len(host) > len(pattern) - 1:
                return True
        elif host == pattern:
            return True
    return False


def address_public(ip: str) -> bool:
    addr = ipaddress.ip_address(ip)
    return addr.is_global and not addr.is_multicast


def log(**entry) -> None:
    print(json.dumps({"ts": round(time.time(), 3), **entry}), flush=True)


async def pump(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
    try:
        while chunk := await asyncio.wait_for(reader.read(65536), IDLE_S):
            writer.write(chunk)
            await writer.drain()
    except (OSError, asyncio.TimeoutError):
        pass
    finally:
        writer.close()


async def refuse(writer: asyncio.StreamWriter, status: int, text: str) -> None:
    writer.write(f"HTTP/1.1 {status} {text}\r\nContent-Length: 0\r\nConnection: close\r\n\r\n".encode())
    try:
        await writer.drain()
    finally:
        writer.close()


async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter, patterns: list[str]) -> None:
    try:
        raw = await asyncio.wait_for(reader.readuntil(b"\r\n\r\n"), 30)
        parts = raw.split(b"\r\n", 1)[0].decode("latin-1").split()
        if len(parts) != 3 or parts[0] != "CONNECT":
            log(kind="egress", blocked="method", line=" ".join(parts)[:200])
            return await refuse(writer, 403, "Forbidden")
        host, _, port_text = parts[1].rpartition(":")
        host = host.strip("[]")
        if not port_text.isdigit() or int(port_text) not in ALLOWED_PORTS:
            log(kind="egress", blocked="port", host=host[:200])
            return await refuse(writer, 403, "Forbidden")
        if not host_allowed(host, patterns):
            log(kind="egress", blocked="host", host=host[:200])
            return await refuse(writer, 403, "Forbidden")
        loop = asyncio.get_running_loop()
        infos = await loop.getaddrinfo(host, int(port_text), type=0)
        ips = [i[4][0] for i in infos]
        if not ips or not all(address_public(ip) for ip in ips):
            log(kind="egress", blocked="address", host=host[:200])
            return await refuse(writer, 403, "Forbidden")
        up_reader, up_writer = await asyncio.wait_for(asyncio.open_connection(ips[0], int(port_text)), 15)
        writer.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        await writer.drain()
        log(kind="egress", allowed=True, host=host)
        await asyncio.gather(pump(reader, up_writer), pump(up_reader, writer))
    except Exception as exc:  # never let one connection stop the proxy
        log(kind="error", error=type(exc).__name__)
        writer.close()


async def main() -> None:
    with open(sys.argv[1], encoding="utf-8") as f:
        patterns = [str(h) for h in json.load(f)["hosts"]]
    server = await asyncio.start_server(lambda r, w: handle(r, w, patterns), "0.0.0.0", PORT, limit=MAX_HEAD)
    log(kind="ready", hosts=patterns)
    async with server:
        await server.serve_forever()


if __name__ == "__main__":
    asyncio.run(main())
