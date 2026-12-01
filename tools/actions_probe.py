"""De-risking probe: do the booking sites answer requests from GitHub Actions runners?

Six polite requests (3 s apart), one per endpoint the refresh job will use. Prints a JSON report.
Run by .github/workflows/probe.yml; locally: python3 tools/actions_probe.py
"""
import datetime
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from campinfo.http import USER_AGENT  # noqa: E402
from campinfo.providers import reservecal  # noqa: E402

DELAY = 3.0


def request(name, url, data=None, headers=None, method=None, limit=200_000):
    hdrs = {"User-Agent": USER_AGENT, "Accept": "application/json", **(headers or {})}
    req = urllib.request.Request(url, data=data, headers=hdrs, method=method)
    started = time.monotonic()
    result = {"name": name, "url": url.split("?")[0]}
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            body = r.read(limit)
            result.update(status=r.status, bytes=len(body), content_type=r.headers.get("Content-Type", ""),
                          length_header=r.headers.get("Content-Length"))
            result["body"] = body
    except urllib.error.HTTPError as e:
        result.update(status=e.code, error=e.read(300).decode("utf-8", "replace"))
    except Exception as e:  # network-level failures are exactly what we're probing for
        result.update(status=None, error=f"{type(e).__name__}: {e}")
    result["ms"] = round((time.monotonic() - started) * 1000)
    time.sleep(DELAY)
    return result


def main():
    month = (datetime.date.today().replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    out = []
    r = request("recgov campsite search", "https://www.recreation.gov/api/search/campsites?fq=asset_id%3A232805&size=5")
    if r.get("body"):
        r["sites"] = len(json.loads(r["body"]).get("campsites", []))
    out.append(r)
    r = request("recgov availability month",
                f"https://www.recreation.gov/api/camps/availability/campground/234039/month"
                f"?start_date={month.isoformat()}T00%3A00%3A00.000Z")
    if r.get("body"):
        r["sites"] = len(json.loads(r["body"]).get("campsites", {}))
    out.append(r)
    out.append(request("ridb bulk export (first 1 KB)", "https://ridb.recreation.gov/downloads/RIDBFullExport_V1_CSV.zip",
                       headers={"Range": "bytes=0-1023", "Accept": "*/*"}, limit=1024))
    r = request("reservecal config", "https://www.reservecalifornia.com/config.json")
    out.append(r)
    rdr = json.loads(r["body"])["rdrApiUrl"].rstrip("/") if r.get("body") else None
    if rdr:
        out.append(request("reservecal places", f"{rdr}/fd/places", limit=1_000_000))
        body = json.dumps(reservecal.grid_body(797, reservecal.query_date())).encode()
        r = request("reservecal grid", f"{rdr}/search/grid", data=body,
                    headers={"Content-Type": "application/json"}, method="POST")
        if r.get("body"):
            r["sites"] = len(((json.loads(r["body"]).get("Facility") or {}).get("Units") or {}))
        out.append(r)
    for r in out:
        r.pop("body", None)
    report = {"when": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
              "ok": all(r.get("status") in (200, 206) for r in out), "results": out}
    print(json.dumps(report, indent=1))


if __name__ == "__main__":
    main()
