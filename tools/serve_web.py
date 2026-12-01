"""Preview the web app locally: serves web/ at / and an export-web directory at /data/.

  python3 -m campinfo export-web --local --out /tmp/webdata     # or a real export
  python3 tools/serve_web.py /tmp/webdata                       # then open http://127.0.0.1:8000
"""
import functools
import sys
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


class Handler(SimpleHTTPRequestHandler):
    data_dir = None

    def translate_path(self, path):
        clean = path.split("?", 1)[0].split("#", 1)[0]
        if clean.startswith("/data/"):
            return str(Path(self.data_dir) / clean[len("/data/"):])
        return super().translate_path(path)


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
