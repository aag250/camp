"""Minimal JSON-over-HTTP client that paces its requests and backs off when the server asks."""
import json
import sys
import time
import urllib.error
import urllib.parse
import urllib.request

USER_AGENT = "campinfo/0.1 (personal campsite research script; low request rate)"
RETRY_STATUSES = {429, 500, 502, 503, 504}


class HttpError(Exception):
    def __init__(self, status, url, body=""):
        super().__init__(f"HTTP {status} for {url}: {body[:200]}")
        self.status = status


class Client:
    def __init__(self, delay=0.0, retries=3, timeout=60, sleep=time.sleep, clock=time.monotonic, log=None):
        self.delay = delay
        self.retries = retries
        self.timeout = timeout
        self.sleep = sleep
        self.clock = clock
        self.log = log or (lambda msg: print(msg, file=sys.stderr))
        self.request_count = 0
        self._last = None

    def _pace(self):
        if self._last is not None and self.delay > 0:
            wait = self.delay - (self.clock() - self._last)
            if wait > 0:
                self.sleep(wait)
        self._last = self.clock()

    def get_json(self, url, params=None, headers=None):
        return self._json("GET", url, params, headers)

    def post_json(self, url, body, headers=None):
        return self._json("POST", url, None, {"Content-Type": "application/json", **(headers or {})},
                          json.dumps(body).encode("utf-8"))

    def _json(self, method, url, params, headers, data=None):
        if params:
            url = f"{url}?{urllib.parse.urlencode(params)}"
        hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
        for attempt in range(self.retries + 1):
            self._pace()
            self.request_count += 1
            req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
            try:
                with urllib.request.urlopen(req, timeout=self.timeout) as r:
                    return json.loads(r.read().decode("utf-8"))
            except urllib.error.HTTPError as e:
                body = e.read().decode("utf-8", "replace")
                e.close()
                if e.code not in RETRY_STATUSES or attempt == self.retries:
                    raise HttpError(e.code, url, body) from None
                backoff = _retry_after(e.headers.get("Retry-After"), default=max(self.delay, 1.0) * 2 ** (attempt + 1))
                self.log(f"  HTTP {e.code}, backing off {backoff:.0f}s (attempt {attempt + 1}/{self.retries})")
                self.sleep(backoff)
            except urllib.error.URLError as e:
                if attempt == self.retries:
                    raise
                backoff = max(self.delay, 1.0) * 2 ** (attempt + 1)
                self.log(f"  network error ({e.reason}), retrying in {backoff:.0f}s")
                self.sleep(backoff)

    def download(self, url, dest):
        self._pace()
        self.request_count += 1
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=self.timeout) as r, open(dest, "wb") as f:
            while chunk := r.read(1 << 20):
                f.write(chunk)


def _retry_after(value, default):
    try:
        return min(float(value), 600.0)
    except (TypeError, ValueError):
        return default
