"""Command line entry point.  Run:  python3 -m campinfo --help"""
import argparse
import contextlib
import os
import re
import sys
import tempfile
from pathlib import Path

from . import geo, output, sources, templates
from .http import Client, HttpError
from .mock_server import MockServer
from .model import read_campground_ids, read_list_file

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / ".ridb_api_key"
MIN_REMOTE_DELAY = 1.0


def _api_key(arg):
    if arg:
        return arg
    if os.environ.get("RIDB_API_KEY"):
        return os.environ["RIDB_API_KEY"]
    if KEY_FILE.exists():
        return KEY_FILE.read_text().strip()
    return None


def _parser():
    p = argparse.ArgumentParser(prog="campinfo", description="Pull campsite attributes from recreation.gov into CSV.")
    sub = p.add_subparsers(dest="command", required=True)

    f = sub.add_parser("fetch", help="query campgrounds and write CSVs")
    f.add_argument("campgrounds", help="text file, one campground (facility) id per line")
    f.add_argument("attributes", help="text file, one attribute name per line (see templates/attributes.txt)")
    f.add_argument("--source", type=str.lower, choices=["json", "ridb"], default="json",
                   help="json = recreation.gov web JSON API (no key); ridb = official RIDB API (needs key)")
    f.add_argument("--local", action="store_true", help="use the built-in mock server instead of the real sites")
    f.add_argument("--delay", type=float, default=2.0,
                   help=f"seconds between requests to the real sites (min {MIN_REMOTE_DELAY}; ignored with --local)")
    f.add_argument("--out", default="output", help="output directory (default: ./output)")
    f.add_argument("--include-management", action="store_true",
                   help="keep MANAGEMENT sites (camp host / staff; RIDB lists them, the JSON API does not)")
    f.add_argument("--api-key", help="RIDB key (else $RIDB_API_KEY, else .ridb_api_key)")

    t = sub.add_parser("templates", help="regenerate templates/attributes.txt and templates/campgrounds.txt")
    t.add_argument("--local", action="store_true", help="use the mock server's small export")
    t.add_argument("--zip", help="use an already-downloaded RIDBFullExport_V1_CSV.zip")
    t.add_argument("--out", default=str(ROOT / "templates"), help="output directory (default: templates/)")
    t.add_argument("--near", metavar="ZIP|LAT,LON",
                   help="also write campgrounds_near_<ZIP>.txt sorted by straight-line distance. Uses the saved "
                        "campgrounds.csv in --out (no download) unless --zip or --local is given")
    t.add_argument("--max-miles", type=float, help="with --near: only list campgrounds within this distance")
    t.add_argument("--min-sites", type=int, default=0,
                   help="with --near: skip campgrounds with fewer sites on recreation.gov (1 hides first-come-only)")
    return p


@contextlib.contextmanager
def _endpoints(local):
    """Yield (json_base, ridb_base, mock_state_or_None)."""
    if local:
        with MockServer() as m:
            yield m.url, m.url, m.state
    else:
        yield sources.JSON_API_BASE, sources.RIDB_BASE, None


def cmd_fetch(args, log):
    attributes = read_list_file(args.attributes)
    ids = read_campground_ids(args.campgrounds)
    if not ids:
        raise SystemExit(f"{args.campgrounds}: no campground ids (are they all commented out?)")
    if not attributes:
        log(f"warning: {args.attributes} has no uncommented attributes; CSVs will only have site columns")
    delay = 0.0 if args.local else max(args.delay, MIN_REMOTE_DELAY)
    if not args.local and args.delay < MIN_REMOTE_DELAY:
        log(f"note: --delay raised to {MIN_REMOTE_DELAY}s to stay polite")

    with _endpoints(args.local) as (json_base, ridb_base, _):
        client = Client(delay=delay, log=log)
        if args.source == "json":
            src = sources.JsonApiSource(client, json_base)
        else:
            key = _api_key(args.api_key) or ("local-test-key" if args.local else None)
            src = sources.RidbSource(client, key, ridb_base)

        results, failures = [], 0
        for n, cg in enumerate(ids, 1):
            try:
                sites = src.campsites(cg)
            except (HttpError, OSError) as e:
                failures += 1
                log(f"[{n}/{len(ids)}] {cg}: FAILED: {e}")
                continue
            if not args.include_management:
                sites = [s for s in sites if s.type.upper() != "MANAGEMENT"]
            results.append((cg, sites))
            label = sites[0].campground_name if sites else "no campsites found (bad id?)"
            log(f"[{n}/{len(ids)}] {cg}: {label}: {len(sites)} sites")

    written = output.write_all(args.out, results, attributes)
    for path in written:
        log(f"wrote {path}")
    log(f"{client.request_count} requests, source={src.name}{' (local mock)' if args.local else ''}")
    return 1 if failures else 0


def cmd_templates(args, log):
    out = Path(args.out)
    origin = geo.parse_origin(args.near) if args.near else None
    if (args.max_miles is not None or args.min_sites) and not origin:
        raise ValueError("--max-miles and --min-sites need --near")

    if origin and not (args.zip or args.local):
        catalog_path = out / templates.CATALOG_NAME
        if not catalog_path.exists():
            raise FileNotFoundError(f"{catalog_path} not found; run 'templates' once without --near to build it")
        catalog = templates.read_catalog(catalog_path)
    else:
        if args.zip:
            counts = templates.build(args.zip, out)
        else:
            with _endpoints(args.local) as (_, ridb_base, _), tempfile.TemporaryDirectory() as tmp:
                dest = Path(tmp) / "export.zip"
                log(f"downloading {ridb_base}{templates.EXPORT_URL_PATH} (about 250 MB unless --local)...")
                Client(log=log).download(ridb_base + templates.EXPORT_URL_PATH, dest)
                counts = templates.build(dest, out)
        catalog = counts["catalog"]
        log(f"wrote {out}/attributes.txt ({counts['attributes']} attributes, {counts['equipment']} equipment types)")
        log(f"wrote {out}/campgrounds.txt and {templates.CATALOG_NAME} ({counts['campgrounds']} campgrounds)")

    if origin:
        point, label = origin
        name = re.sub(r"[^0-9A-Za-z.-]+", "_", args.near.strip())
        path = out / f"campgrounds_near_{name}.txt"
        listed, unknown = templates.write_near(path, catalog, point, label, args.max_miles, args.min_sites)
        log(f"wrote {path} ({listed} campgrounds by distance, {unknown} with unknown location at the end)")
    return 0


def main(argv=None, log=None):
    log = log or (lambda msg: print(msg, file=sys.stderr))
    args = _parser().parse_args(argv)
    try:
        return {"fetch": cmd_fetch, "templates": cmd_templates}[args.command](args, log)
    except (sources.SourceError, ValueError, FileNotFoundError) as e:
        log(f"error: {e}")
        return 2
