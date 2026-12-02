"""Place recreation.gov sites that have no position, by hand, from the campground's own map (developer tool).

  python3 tools/place_sites.py --zip research/ridb_export/export.zip            # then open http://127.0.0.1:8770
  python3 tools/place_sites.py --zip research/ridb_export/export.zip --report   # what the fallbacks fill, per campground
  python3 tools/place_sites.py --zip research/ridb_export/export.zip --ignore-official 232263 \
      --reason "remodelled 2025; recreation.gov positions are pre-remodel"            # then place its sites by hand

The page lists campgrounds with missing positions (ones with a map image and some positioned sites first).
Pick one: its sites with positions are drawn on the map, the campground's map image is beside it, and the
missing sites are listed. Click a missing site, then click where it is on the map (drag to adjust). Each
placement is saved at once to campinfo/data/site_positions.json, which `export-web` merges in (sitepos.py);
commit that file and republish the data to put them on the site.

Local only: listens on 127.0.0.1. Your browser loads map tiles from OpenStreetMap and the map images from
recreation.gov's image server (cdn.recreation.gov). Nothing here runs on the public site.
Optional aerial imagery: --imagery 'https://.../{z}/{y}/{x}' --imagery-attribution '...' (check its terms).
"""
import argparse
import copy
import csv
import datetime
import http.server
import io
import json
import re
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from campinfo import sitepos  # noqa: E402
from campinfo.providers import recgov  # noqa: E402
from campinfo.rv import rv_allowed  # noqa: E402

STATIC = ROOT / "tools" / "placer"
VENDOR = ROOT / "web" / "vendor"
MAP_TITLE = re.compile(r"\bmaps?\b|site ?plan|layout", re.I)
TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript", ".css": "text/css", ".png": "image/png",
         ".svg": "image/svg+xml"}


def load(zip_path):
    print(f"reading {zip_path} (a minute or so)...", file=sys.stderr)
    catalog = {c["id"]: c for c in recgov.catalog_from_export(zip_path).campgrounds}
    sites = recgov.sites_from_export(zip_path, [])
    # campgrounds whose official positions are wrong: every site is placed by hand there
    for message in sitepos.drop_official(sites, sitepos.load_ignored()).values():
        print(f"note: {message}", file=sys.stderr)
    gaps = {fid: lst for fid, lst in sites.items() if any(s.bookable and s.lat is None for s in lst)}
    images = {}
    with zipfile.ZipFile(zip_path) as z:
        for m in csv.DictReader(io.TextIOWrapper(z.open("Media_API_v1.csv"), "utf-8-sig")):
            if m["EntityType"] == "Asset" and m["EntityID"] in gaps and m["MediaType"] == "Image" and m["URL"].strip():
                title = m["Title"].strip() or "Image"
                is_map = bool(MAP_TITLE.search(f'{title} {m["Description"]}'))
                images.setdefault(m["EntityID"], []).append({"title": title, "url": m["URL"].strip(), "map": is_map})
    for lst in images.values():
        lst.sort(key=lambda i: not i["map"])
    print(f"{len(gaps)} campgrounds have bookable sites without a position", file=sys.stderr)
    return catalog, gaps, images


def filled(lst, manual):
    """A copy of one campground's sites with the fallbacks applied (the originals stay official-only)."""
    out = copy.deepcopy(lst)
    sitepos.fill({"x": out}, manual=manual)
    return out


def summary(fid, lst, catalog, images, manual):
    sites = filled(lst, manual)
    book = [s for s in sites if s.bookable]
    official = sum(1 for s in lst if s.bookable and s.lat is not None)
    c = catalog.get(fid, {})
    return {
        "id": fid, "name": c.get("name", fid), "state": c.get("state", ""), "sites": len(book), "official": official,
        "manual": sum(1 for s in book if s.pos == "manual"), "est": sum(1 for s in book if s.pos == "est"),
        "left": sum(1 for s in book if s.lat is None),
        "rvLeft": sum(1 for s in book if s.lat is None and rv_allowed(s.type, s.equipment) != "No"),
        "maps": sum(1 for i in images.get(fid, []) if i["map"]), "images": len(images.get(fid, [])),
    }


def report(catalog, gaps, images):
    manual = sitepos.load_manual()
    rows = [summary(fid, lst, catalog, images, manual) for fid, lst in gaps.items()]
    rows = [r for r in rows if r["manual"] + r["est"]]
    rows.sort(key=lambda r: (r["left"] > 0, r["state"] or "~", r["name"]))
    print("state,campground,id,missing,hand-placed,estimated,still missing")
    for r in rows:
        print(",".join(str(v) for v in (r["state"], f'"{r["name"]}"', r["id"], r["sites"] - r["official"],
                                         r["manual"], r["est"], r["left"])))
    full = sum(1 for r in rows if not r["left"])
    print(f"# {len(rows)} campgrounds gained positions; {full} now have every bookable site placed", file=sys.stderr)


def ignore_official(zip_path, fid, reason):
    """Add an ignoreOfficial entry (with a fingerprint of today's official positions) to the fallback file."""
    if not reason.strip():
        sys.exit("--reason is required: say why recreation.gov's positions are wrong")
    catalog = {c["id"]: c for c in recgov.catalog_from_export(zip_path).campgrounds}
    sites = recgov.sites_from_export(zip_path, []).get(fid)
    if not sites:
        sys.exit(f"campground {fid} has no sites in this export")
    ignored = sitepos.load_ignored()
    ignored[fid] = {"name": catalog.get(fid, {}).get("name", fid), "reason": reason.strip(),
                    "since": datetime.date.today().isoformat(), "fingerprint": sitepos.fingerprint(sites)}
    sitepos.save_manual(sitepos.load_manual(), ignored=ignored)
    placed = sum(1 for e in sitepos.load_manual().values() if e.get("campground") == fid)
    print(f"{ignored[fid]['name']}: its {sum(1 for s in sites if s.lat is not None)} official positions are now ignored "
          f"({placed} sites already placed by hand). Place the rest with this tool.", file=sys.stderr)


def make_handler(catalog, gaps, images, imagery):
    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):  # quiet
            pass

        def send(self, code, body, ctype="application/json"):
            data = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            path = self.path.split("?")[0]
            if path == "/api/campgrounds":
                manual = sitepos.load_manual()
                return self.send(200, {"campgrounds": [summary(f, lst, catalog, images, manual) for f, lst in gaps.items()],
                                       "imagery": imagery})
            if m := re.fullmatch(r"/api/campground/(\d+)", path):
                fid = m.group(1)
                if fid not in gaps:
                    return self.send(404, {"error": "no such campground with gaps"})
                manual = sitepos.load_manual()
                official = {s.campsite_id for s in gaps[fid] if s.lat is not None}
                c = catalog.get(fid, {})
                return self.send(200, {
                    **summary(fid, gaps[fid], catalog, images, manual),
                    "lat": c.get("lat"), "lon": c.get("lon"), "images": images.get(fid, []),
                    "url": f"https://www.recreation.gov/camping/campgrounds/{fid}",
                    "siteList": [{"id": s.campsite_id, "site": s.site, "loop": s.loop, "type": s.type,
                                  "bookable": s.bookable, "lat": s.lat, "lon": s.lon,
                                  "pos": "official" if s.campsite_id in official else (s.pos or "missing")}
                                 for s in filled(gaps[fid], manual)],
                })
            file = (STATIC / ("index.html" if path == "/" else path.lstrip("/"))).resolve()
            if path.startswith("/vendor/"):
                file = (VENDOR / path[len("/vendor/"):]).resolve()
            if (file.is_relative_to(STATIC) or file.is_relative_to(VENDOR)) and file.is_file():
                return self.send(200, file.read_bytes(), TYPES.get(file.suffix, "application/octet-stream"))
            self.send(404, {"error": "not found"})

        def do_POST(self):
            if self.path != "/api/place":
                return self.send(404, {"error": "not found"})
            try:
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
                fid, sid = str(body["campground"]), str(body["id"])
                site = next(s for s in gaps.get(fid, []) if s.campsite_id == sid)
            except (ValueError, KeyError, StopIteration):
                return self.send(400, {"error": "unknown campground or site"})
            if site.lat is not None:
                return self.send(400, {"error": "that site has an official position"})
            manual = sitepos.load_manual()
            if body.get("remove"):
                manual.pop(sid, None)
            else:
                lat, lon = float(body["lat"]), float(body["lon"])
                if not (-90 <= lat <= 90 and -180 <= lon <= 180):
                    return self.send(400, {"error": "position out of range"})
                manual[sid] = {"campground": fid, "site": site.site.strip(), "lat": round(lat, 6),
                               "lon": round(lon, 6), "placed": datetime.date.today().isoformat()}
            sitepos.save_manual(manual)
            self.send(200, {"ok": True})

    return Handler


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--zip", required=True, help="RIDB bulk export (export.zip)")
    ap.add_argument("--port", type=int, default=8770)
    ap.add_argument("--report", action="store_true", help="print the campgrounds the fallbacks fill (CSV) and exit")
    ap.add_argument("--imagery", help="optional aerial tile URL template, {z}/{x}/{y}")
    ap.add_argument("--imagery-attribution", default="")
    ap.add_argument("--ignore-official", metavar="FACILITY_ID",
                    help="set aside a campground's recreation.gov positions (known wrong) and exit; then place its sites")
    ap.add_argument("--reason", default="", help="why, for --ignore-official (kept in the file)")
    args = ap.parse_args()
    if args.ignore_official:
        return ignore_official(args.zip, args.ignore_official, args.reason)
    catalog, gaps, images = load(args.zip)
    if args.report:
        return report(catalog, gaps, images)
    imagery = {"url": args.imagery, "attribution": args.imagery_attribution} if args.imagery else None
    server = http.server.ThreadingHTTPServer(("127.0.0.1", args.port), make_handler(catalog, gaps, images, imagery))
    print(f"open http://127.0.0.1:{args.port}  (Ctrl+C to stop)", file=sys.stderr)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
