"""Egress allowlist: which hosts a scanner may reach through the proxy."""

import asyncio

import pytest

from app.sandbox import docker, egress_proxy as ep

HOSTS = ["semgrep.dev", "*.ghcr.io"]


@pytest.mark.parametrize(
    "host,ok",
    [
        ("semgrep.dev", True),
        ("SEMGREP.DEV.", True),
        ("x.ghcr.io", True),
        ("ghcr.io", False),  # wildcard is for subdomains only
        ("evilsemgrep.dev", False),
        ("semgrep.dev.evil.com", False),
        ("evil.com", False),
        ("169.254.169.254", False),
    ],
)
def test_host_allowlist(host, ok):
    assert ep.host_allowed(host, HOSTS) is ok


@pytest.mark.parametrize("ip,ok", [("8.8.8.8", True), ("127.0.0.1", False), ("10.0.0.5", False), ("172.17.0.2", False), ("192.168.1.1", False), ("169.254.169.254", False), ("::1", False)])
def test_private_addresses_refused(ip, ok):
    assert ep.address_public(ip) is ok


async def _ask(patterns, request: bytes) -> bytes:
    server = await asyncio.start_server(lambda r, w: ep.handle(r, w, patterns), "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]
    async with server:
        reader, writer = await asyncio.open_connection("127.0.0.1", port)
        writer.write(request)
        await writer.drain()
        data = await asyncio.wait_for(reader.read(200), 5)
        writer.close()
        return data


@pytest.mark.parametrize(
    "request_bytes",
    [
        b"GET http://semgrep.dev/ HTTP/1.1\r\n\r\n",  # plain HTTP
        b"CONNECT evil.com:443 HTTP/1.1\r\n\r\n",  # host not allowed
        b"CONNECT semgrep.dev:22 HTTP/1.1\r\n\r\n",  # port not allowed
        b"CONNECT 169.254.169.254:443 HTTP/1.1\r\n\r\n",  # metadata address
    ],
)
def test_proxy_refuses(request_bytes):
    assert b" 403 " in asyncio.run(_ask(HOSTS, request_bytes))


def test_proxy_refuses_allowed_name_that_resolves_private(monkeypatch):
    async def fake(self, host, port, **kw):
        return [(2, 1, 6, "", ("10.0.0.9", port))]

    monkeypatch.setattr(asyncio.BaseEventLoop, "getaddrinfo", fake)
    assert b" 403 " in asyncio.run(_ask(HOSTS, b"CONNECT semgrep.dev:443 HTTP/1.1\r\n\r\n"))


def test_proxy_container_is_locked_down():
    joined = " ".join(docker.egress_proxy_args("p", "prd_x"))
    for flag in ("--user 65534:65534", "--cap-drop ALL", "--security-opt no-new-privileges", "--memory ", "--pids-limit "):
        assert flag in joined
    assert set(docker.SCANNER_EGRESS) <= set(docker.SCANNER_IMAGES)
    assert "gitleaks" not in docker.SCANNER_EGRESS  # stays offline
