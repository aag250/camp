"""Local stand-in for every provider's API, served from tests/fixtures/<provider>/ (real captured responses).

Used by --local and by the test suite so development never touches the real servers. Each provider
supplies its own route handler (Provider.mock); this module only does HTTP plumbing and bookkeeping.
Run standalone to poke at it:  python3 -m campinfo.mock_server [port]
"""
import json
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .providers import registry
from .routing import MockRoutes

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"


class MockState:
    def __init__(self, valid_keys=None):
        self.valid_keys = valid_keys  # RIDB keys accepted; None = any non-empty key
        self.requests = []            # "METHOD path?query", for test assertions
        self.fail_next = []           # queue of HTTP statuses to return before serving normally
        self.url = ""
        self.lock = threading.Lock()


class Handler(BaseHTTPRequestHandler):
    state: MockState
    routes: list

    def log_message(self, *args):
        pass

    def _send(self, status, payload, ctype="application/json", headers=None):
        body = payload if isinstance(payload, bytes) else json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _serve(self, method):
        st = self.state
        length = int(self.headers.get("Content-Length") or 0)
        raw = self.rfile.read(length) if length else b""
        with st.lock:
            st.requests.append(f"{method} {self.path}")
            fail = st.fail_next.pop(0) if st.fail_next else None
        if fail:
            return self._send(fail, {"error": "simulated"}, headers={"Retry-After": "0"})
        url = urllib.parse.urlsplit(self.path)
        query = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        try:
            body = json.loads(raw) if raw else None
        except ValueError:
            return self._send(400, {"error": "bad json"})
        for route in self.routes:
            result = route.handle(method, url.path, query, body, self.headers)
            if result is not None:
                return self._send(*result)
        self._send(404, {"error": "not found"})

    def do_GET(self):
        self._serve("GET")

    def do_POST(self):
        self._serve("POST")


class MockServer:
    """Context manager: starts the mock on an ephemeral localhost port in a background thread."""

    def __init__(self, port=0, fixtures=FIXTURES, **state_kwargs):
        self.state = MockState(**state_kwargs)
        routes = [p.mock(fixtures, self.state) for p in registry().values()] + [MockRoutes(fixtures, self.state)]
        handler = type("BoundHandler", (Handler,), {"state": self.state, "routes": routes})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.url = self.state.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

    def __enter__(self):
        threading.Thread(target=self.httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.httpd.shutdown()
        self.httpd.server_close()


if __name__ == "__main__":
    with MockServer(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765) as m:
        print(f"mock serving {FIXTURES} at {m.url}  (Ctrl-C to stop)")
        threading.Event().wait()
