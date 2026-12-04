"""A small single-page app for real-browser tests: an email sign-in screen (the password form hides behind
"Use password instead"), a Google-only screen, and a signed-in dashboard whose screens open through buttons
(no ordinary links), with traps that must never be touched: Log out, Delete account, a form submit and an
external link. Every request to /destructive is recorded."""

import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs

SIGNIN = """<!doctype html><title>Enhance</title><div id=root></div><script>
root.innerHTML = '<h1>Welcome back</h1><p>Sign in</p><form id=f><input type=email name=email placeholder="Enter your email"><button id=send type=button>Send code</button> <button id=pw type=button>Use password instead</button><div id=pwbox style="display:none"><input type=password name=password><button type=submit>Sign in</button></div></form><button type=button>Continue with Google</button>';
document.getElementById('pw').onclick = () => { document.getElementById('pwbox').style.display = 'block'; };
document.getElementById('f').onsubmit = async (e) => { e.preventDefault(); const r = await fetch('/login', {method: 'POST', headers: {'Content-Type': 'application/x-www-form-urlencoded'}, body: new URLSearchParams(new FormData(e.target))}); if (r.ok) location.reload(); else root.insertAdjacentHTML('beforeend', '<p>Wrong email or password</p>'); };
</script>"""
DASHBOARD = """<!doctype html><title>Enhance</title><div id=root><h1>Dashboard</h1>
<button onclick="show('Orders','<p>Order list</p><button id=o1>Order 1</button>')">Orders</button>
<button onclick="show('Reports','<p>Reports: none</p>')">Reports</button>
<div style="cursor:pointer" onclick="show('Settings','<p>Settings screen</p>')">Settings</div>
<button onclick="fetch('/destructive?what=logout')">Log out</button>
<button onclick="fetch('/destructive?what=delete')">Delete account</button>
<form onsubmit="return false"><input name=note><button type=submit onclick="fetch('/destructive?what=form')">Save note</button></form>
<a href="https://example.org/">Partner site</a>
<div id=view></div></div><script>
function show(t, h) { document.getElementById('view').innerHTML = '<h2>' + t + '</h2>' + h; }
document.addEventListener('click', (e) => { if (e.target.id === 'o1') show('Order 1', '<p>Order 1 details</p>'); });
</script>"""
GOOGLE_ONLY = """<!doctype html><title>Enhance</title><div id=root><h1>Sign in</h1><button type=button>Continue with Google</button><button type=button>Continue with Apple</button></div>"""
EMAIL = "tester@example.com"
PASSWORD = "Right-Pass-1"


def serve() -> tuple[ThreadingHTTPServer, int, list[str]]:
    """Starts the site on all interfaces (the browser runs in Docker). Returns (server, port, destructive hits)."""
    hits: list[str] = []

    class Site(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, body, code=200, headers=None):
            data = body.encode()
            self.send_response(code)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path.startswith("/destructive"):
                hits.append(self.path)
                return self._send("done")
            if self.path == "/social":
                return self._send(GOOGLE_ONLY)
            if self.path == "/":
                return self._send(DASHBOARD if "auth=1" in self.headers.get("Cookie", "") else SIGNIN)
            return self._send("<h1>Not found</h1>", 404)

        def do_POST(self):
            form = parse_qs(self.rfile.read(int(self.headers.get("Content-Length", 0))).decode())
            if self.path == "/login" and form.get("email", [""])[0] == EMAIL and form.get("password", [""])[0] == PASSWORD:
                return self._send("ok", 200, {"Set-Cookie": "auth=1; Path=/"})
            return self._send("no", 401)

    server = ThreadingHTTPServer(("0.0.0.0", 0), Site)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, server.server_address[1], hits
