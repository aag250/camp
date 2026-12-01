"""Preview the web app locally: serves web/ at / and an export-web directory at /data/.

  python3 -m campinfo export-web --local --out /tmp/webdata     # or a real export
  python3 tools/serve_web.py /tmp/webdata                       # then open http://127.0.0.1:8000
"""
import functools
import json
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
WEB = ROOT / "web"
# The deployed site's headers for every path (CSP and friends), so the preview breaks the same way production does.
SITE_HEADERS = [h for rule in json.loads((ROOT / "vercel.json").read_text()).get("headers", [])
                 if rule["source"] == "/(.*)" for h in rule["headers"]]


class Handler(SimpleHTTPRequestHandler):
    data_dir = None

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/data/"):
            return str(Path(self.data_dir) / clean[len("/data/"):])
        return super().translate_path(path)

    def end_headers(self):
        for h in SITE_HEADERS:
            self.send_header(h["key"], h["value"])
        super().end_headers()


def main():
    if len(sys.argv) < 2:
        sys.exit(__doc__)
    Handler.data_dir = Path(sys.argv[1]).resolve()
    port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
    server = ThreadingHTTPServer(("127.0.0.1", port), functools.partial(Handler, directory=str(WEB)))
    print(f"serving {WEB} with data from {Handler.data_dir} at http://127.0.0.1:{port}")
    server.serve_forever()


if __name__ == "__main__":
    main()
