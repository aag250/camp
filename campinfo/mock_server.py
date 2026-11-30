"""Local stand-in for recreation.gov and RIDB, served from tests/fixtures/ (real captured responses).

Used by --local and by the test suite so development never touches the real servers.
Run standalone to poke at it:  python3 -m campinfo.mock_server [port]
"""
import json
import sys
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

FIXTURES = Path(__file__).resolve().parent.parent / "tests" / "fixtures"
EXPORT_PATH = "/downloads/RIDBFullExport_V1_CSV.zip"
EMPTY_FACILITY = {"FacilityID": "", "FacilityName": "", "Enabled": False}


class MockState:
    def __init__(self, fixtures=FIXTURES, valid_keys=None):
        self.fixtures = Path(fixtures)
        self.valid_keys = valid_keys  # None = accept any non-empty key
        self.requests = []            # request paths (with query), for test assertions
        self.fail_next = []           # queue of HTTP statuses to return before serving normally
        self.lock = threading.Lock()

    def load(self, kind, facility_id):
        path = self.fixtures / kind / f"{facility_id}.json"
        return json.loads(path.read_text()) if facility_id.isdigit() and path.exists() else None


class Handler(BaseHTTPRequestHandler):
    state: MockState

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

    def do_GET(self):
        st = self.state
        with st.lock:
            st.requests.append(self.path)
            fail = st.fail_next.pop(0) if st.fail_next else None
        if fail:
            return self._send(fail, {"error": "simulated"}, headers={"Retry-After": "0"})

        url = urllib.parse.urlsplit(self.path)
        q = {k: v[-1] for k, v in urllib.parse.parse_qs(url.query).items()}
        parts = [p for p in url.path.split("/") if p]

        if url.path == "/api/search/campsites":
            return self._json_api_search(q)
        if parts[:3] == ["api", "v1", "facilities"] and len(parts) in (4, 5):
            key = self.headers.get("apikey", "")
            if not key or (st.valid_keys is not None and key not in st.valid_keys):
                return self._send(401, {"error": "Unauthorized Access"})
            if len(parts) == 4:
                return self._ridb_facility(parts[3])
            if parts[4] == "campsites":
                return self._ridb_campsites(parts[3], q)
        if url.path == EXPORT_PATH:
            return self._send(200, (st.fixtures / "ridb_export.zip").read_bytes(), "application/zip")
        self._send(404, {"error": "not found"})

    def _json_api_search(self, q):
        fq = q.get("fq", "")
        fid = fq.split(":", 1)[1] if fq.startswith("asset_id:") else ""
        sites = (self.state.load("json_api", fid) or {}).get("campsites", [])
        start, size = int(q.get("start", 0)), int(q.get("size", 10))
        page = sites[start:start + size]
        self._send(200, {"campsites": page, "fq": [fq], "size": len(page), "spelling_autocorrected": False,
                         "start": str(start), "total": len(sites)})

    def _ridb_facility(self, fid):
        data = self.state.load("ridb", fid)
        self._send(200, data["facility"] if data else EMPTY_FACILITY)

    def _ridb_campsites(self, fid, q):
        sites = (self.state.load("ridb", fid) or {}).get("campsites", [])
        offset, limit = int(q.get("offset", 0)), int(q.get("limit", 50))
        page = sites[offset:offset + limit]
        self._send(200, {"METADATA": {"RESULTS": {"CURRENT_COUNT": len(page), "TOTAL_COUNT": len(sites)},
                                      "SEARCH_PARAMETERS": {"LIMIT": limit, "OFFSET": offset, "QUERY": ""}},
                         "RECDATA": page})


class MockServer:
    """Context manager: starts the mock on an ephemeral localhost port in a background thread."""

    def __init__(self, port=0, **state_kwargs):
        self.state = MockState(**state_kwargs)
        handler = type("BoundHandler", (Handler,), {"state": self.state})
        self.httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"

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
