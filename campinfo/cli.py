"""Command line entry point.  Run:  python3 -m campinfo --help"""
import argparse
import collections
import contextlib
import os
import re
import sys
from pathlib import Path

from . import geo, output, sitepos, templates
from .http import Client, HttpError
from .mock_server import MockServer
from .model import read_campground_ids, read_list_file
from .availability import CooldownError
from .providers import ProviderError, registry

ROOT = Path(__file__).resolve().parent.parent
KEY_FILE = ROOT / ".ridb_api_key"
MIN_REMOTE_DELAY = 1.0
COOLDOWN_FILE = ROOT / ".cache" / "cooldown.json"
ALL_PROVIDERS = ",".join(registry())


def _api_key(arg):
    if arg:
        return arg
    if os.environ.get("RIDB_API_KEY"):
        return os.environ["RIDB_API_KEY"]
    if KEY_FILE.exists():
        return KEY_FILE.read_text().strip()
    return None


def _provider_list(text):
    names = [p.strip().casefold() for p in text.split(",") if p.strip()]
    unknown = set(names) - set(registry())
    if unknown:
        raise argparse.ArgumentTypeError(f"unknown provider(s) {', '.join(sorted(unknown))}; use {ALL_PROVIDERS}")
    return names


def _parser():
    p = argparse.ArgumentParser(
        prog="campinfo", description="Pull campsite attributes from recreation.gov (us:) and ReserveCalifornia (ca:) into CSV.")
    sub = p.add_subparsers(dest="command", required=True)

    f = sub.add_parser("fetch", help="query campgrounds and write CSVs")
    f.add_argument("campgrounds", help="text file, one campground per line: us:232805, ca:797 (bare number = us)")
    f.add_argument("attributes", help="text file, one attribute name per line (see templates/attributes.txt)")
    f.add_argument("--source", type=str.lower, choices=["json", "ridb"], default="json",
                   help="recreation.gov backend: json = web JSON API (no key); ridb = official RIDB API (needs key)")
    f.add_argument("--local", action="store_true", help="use the built-in mock server instead of the real sites")
    f.add_argument("--delay", type=float, default=2.0,
                   help=f"seconds between requests to the real sites (min {MIN_REMOTE_DELAY}; ignored with --local)")
    f.add_argument("--out", default="output", help="output directory (default: ./output)")
    f.add_argument("--raw", action="store_true", help="keep each site's original value spellings")
    f.add_argument("--include-management", action="store_true",
                   help="keep sites the public can't book (camp host / staff / admin; e.g. RIDB MANAGEMENT)")
    f.add_argument("--api-key", help="RIDB key (else $RIDB_API_KEY, else .ridb_api_key)")
    f.add_argument("--arrive", metavar="YYYY-MM-DD", help="check availability for a stay (with --depart)")
    f.add_argument("--depart", metavar="YYYY-MM-DD", help="departure day (not a night stayed)")
    f.add_argument("--available-only", action="store_true", help="with a stay: only sites free every night")
    f.add_argument("--ignore-cooldown", action="store_true",
                   help="skip the growing wait between back-to-back real runs (see README)")

    t = sub.add_parser("templates", help="regenerate templates/ (campground and attribute lists)")
    t.add_argument("--providers", type=_provider_list, help=f"only refresh these (default: {ALL_PROVIDERS}); "
                                                            "the others' saved rows are kept")
    t.add_argument("--local", action="store_true", help="use the mock server's fixture data")
    t.add_argument("--zip", help="recreation.gov: use an already-downloaded RIDBFullExport_V1_CSV.zip")
    t.add_argument("--out", default=str(ROOT / "templates"), help="output directory (default: templates/)")
    t.add_argument("--count-sites", action="store_true",
                   help="ReserveCalifornia: count each campground's bookable sites (one request per campground, "
                        "about 514) so --min-sites can judge state parks too")

    w = sub.add_parser("export-web", help="write the web app's static JSON (the data branch's contents)")
    w.add_argument("--out", required=True, help="output directory (usually a checkout of the data branch)")
    w.add_argument("--providers", type=_provider_list, help=f"only refresh these (default: {ALL_PROVIDERS})")
    w.add_argument("--zip", help="recreation.gov: use an already-downloaded RIDBFullExport_V1_CSV.zip")
    w.add_argument("--local", action="store_true", help="use the mock server's fixture data")
    w.add_argument("--delay", type=float, default=2.0, help="seconds between requests (min 1)")
    w.add_argument("--ignore-cooldown", action="store_true", help="skip the back-to-back run cooldown")

    c = sub.add_parser("campgrounds", help="write a filtered / distance-sorted campground list from the saved "
                                           "catalog (no downloads)")
    c.add_argument("--min-sites", type=int, default=0,
                   help="drop campgrounds with fewer bookable sites in total (fitting --min-length or not)")
    c.add_argument("--min-length", type=float, default=0, metavar="FEET",
                   help="keep campgrounds with at least one bookable site that fits FEET (permissive: any of max "
                        "vehicle / driveway / site / permitted-equipment length counts). Independent of --min-sites, "
                        "which counts all bookable sites")
    c.add_argument("--providers", type=_provider_list, help=f"only these providers ({ALL_PROVIDERS})")
    c.add_argument("--states", type=lambda t: [x.strip().upper() for x in t.split(",") if x.strip()],
                   help="only these states, e.g. CA,OR")
    c.add_argument("--near", metavar="ZIP|LAT,LON", help="sort by distance from here")
    c.add_argument("--max-miles", type=float, help="with --near: only campgrounds within this distance")
    c.add_argument("--drive", action="store_true",
                   help="with --near and --max-miles: use driving distance (OSRM, OpenStreetMap roads) "
                        "instead of straight line; --max-miles is then road miles")
    c.add_argument("--router-url", default=None, help="OSRM server (default: the public demo server)")
    c.add_argument("--local", action="store_true", help="route with the mock server instead of OSRM")
    c.add_argument("--delay", type=float, default=2.0, help="seconds between routing requests (min 1)")
    c.add_argument("--catalog", default=str(ROOT / "templates"), help="directory with campgrounds.csv")
    c.add_argument("--out", help="output file (default: templates/campgrounds_<filters>.txt)")
    return p


@contextlib.contextmanager
def _base_url(local):
    """Yield the base URL every provider should use: the mock's with --local, else None (real sites)."""
    if local:
        with MockServer() as m:
            yield m.url
    else:
        yield None


def _make_provider(prefix, client, base_url, args):
    cls = registry()[prefix]
    opts = {"raw": getattr(args, "raw", False)}
    if prefix == "us":
        opts["backend"] = getattr(args, "source", "json")
        opts["export_zip"] = getattr(args, "zip", None)
        if opts["backend"] == "ridb":
            opts["api_key"] = _api_key(args.api_key) or ("local-test-key" if base_url else None)
    if prefix == "ca":
        opts["count_sites"] = getattr(args, "count_sites", False)
    return cls(client, base_url, **opts)


def cmd_fetch(args, log):
    from .availability import Cooldown, parse_stay, summarize

    if bool(args.arrive) != bool(args.depart):
        raise ValueError("--arrive and --depart go together")
    if args.available_only and not args.arrive:
        raise ValueError("--available-only needs --arrive and --depart")
    stay = parse_stay(args.arrive, args.depart) if args.arrive else None
    attributes = read_list_file(args.attributes)
    refs = read_campground_ids(args.campgrounds)
    if not refs:
        raise SystemExit(f"{args.campgrounds}: no campground ids (are they all commented out?)")
    if not attributes:
        log(f"warning: {args.attributes} has no uncommented attributes; CSVs will only have site columns")
    delay = 0.0 if args.local else max(args.delay, MIN_REMOTE_DELAY)
    if not args.local and args.delay < MIN_REMOTE_DELAY:
        log(f"note: --delay raised to {MIN_REMOTE_DELAY}s to stay polite")

    if not args.local and not args.ignore_cooldown:
        Cooldown(COOLDOWN_FILE).check_and_record()
    client = Client(delay=delay, log=log)
    with _base_url(args.local) as base:
        providers = {p: _make_provider(p, client, base, args) for p in dict.fromkeys(p for p, _ in refs)}
        results, failures = [], 0
        for n, (prefix, cg) in enumerate(refs, 1):
            tag = f"[{n}/{len(refs)}] {prefix}:{cg}"
            try:
                sites = providers[prefix].campsites(cg, attributes, stay)
            except (HttpError, OSError, ValueError, KeyError) as e:
                failures += 1
                log(f"{tag}: FAILED: {e}")
                continue
            if not args.include_management:
                sites = [s for s in sites if s.bookable]
            label = sites[0].campground_name if sites else "no campsites found (bad id?)"
            note = ""
            if stay:
                free = sum(summarize(stay, s.availability or {})[0] == "Yes" for s in sites)
                note = f", {free} free all {len(stay.nights)} night(s)"
                if args.available_only:
                    sites = [s for s in sites if summarize(stay, s.availability or {})[0] == "Yes"]
            results.append(((prefix, cg), sites))
            log(f"{tag}: {label}: {len(sites)} sites{note}")

    for path in output.write_all(args.out, results, attributes, stay):
        log(f"wrote {path}")
    used = ", ".join(registry()[p].label for p in providers)
    log(f"{client.request_count} requests ({used}{'; local mock' if args.local else ''})")
    return 1 if failures else 0


def cmd_templates(args, log):
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    catalog_path, names_path = out / templates.CATALOG_NAME, out / templates.ATTR_NAMES
    catalog, attr_rows = templates.read_catalog(catalog_path), templates.read_attr_names(names_path)
    new_catalog, new_attrs = {}, {}
    with _base_url(args.local) as base:
        client = Client(delay=0.0 if args.local else 2.0, log=log)
        for prefix in args.providers or list(registry()):
            data = _make_provider(prefix, client, base, args).catalog(log)
            new_catalog[prefix] = [{**c, "provider": prefix} for c in data.campgrounds]
            new_attrs[prefix] = (
                [{"provider": prefix, "kind": "attribute", "name": n, "count": c} for n, c in data.attributes.items()]
                + [{"provider": prefix, "kind": "equipment", "name": n, "count": c} for n, c in data.equipment.items()])
            log(f"{prefix}: {len(data.campgrounds)} campgrounds, {len(data.attributes)} attribute names")
    catalog = templates.merge(catalog, new_catalog)
    attr_rows = templates.merge(attr_rows, new_attrs)
    templates.write_catalog(catalog_path, catalog)
    templates.write_attr_names(names_path, attr_rows)
    templates.write_campgrounds(out / "campgrounds.txt", catalog)
    shared = {p: cls.shared_attributes for p, cls in registry().items()}
    n_attrs, n_equip = templates.write_attributes(out / "attributes.txt", attr_rows, shared)
    log(f"wrote {out}/attributes.txt ({n_attrs} attributes, {n_equip} equipment types)")
    log(f"wrote {out}/campgrounds.txt and {templates.CATALOG_NAME} ({len(catalog)} campgrounds)")
    return 0


def cmd_export_web(args, log):
    import tempfile

    from . import webexport
    from .availability import Cooldown
    from .geo import ZIP_FILE
    from .providers import recgov, reservecal

    providers = args.providers or list(registry())
    touches_network = "ca" in providers or ("us" in providers and not args.zip)
    if touches_network and not args.local and not args.ignore_cooldown:
        Cooldown(COOLDOWN_FILE).check_and_record()
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    client = Client(delay=0.0 if args.local else max(args.delay, MIN_REMOTE_DELAY), log=log)
    with _base_url(args.local) as base, tempfile.TemporaryDirectory() as tmp:
        for prefix in providers:
            if prefix == "us":
                zip_path = args.zip
                if not zip_path:
                    zip_path = Path(tmp) / "export.zip"
                    url = (base or recgov.RIDB_BASE) + recgov.EXPORT_PATH
                    log(f"downloading {url} (about 250 MB unless --local)...")
                    client.download(url, zip_path)
                data = recgov.catalog_from_export(zip_path)
                sites = recgov.sites_from_export(zip_path, webexport.SITE_ATTRIBUTES)
                # hand-placed and estimated positions where recreation.gov has none (or has wrong ones: ignoreOfficial)
                filled = sitepos.fill(sites, log=log)
                log("site positions filled: {} hand-placed, {} estimated, {} still missing".format(
                    *(sum(r[k] for r in filled.values()) for k in ("manual", "est", "left"))))
                counts = webexport.export_provider(out, "us", recgov.RecGov.label, data.campgrounds, sites,
                                                   recgov.fit_length, "RIDB bulk export", recgov.PHOTO_BASE)
            else:
                rc = _make_provider("ca", client, base, args)
                sites = rc.all_sites(log)
                campgrounds = rc.catalog(log).campgrounds
                for c in campgrounds:  # counts and lengths from the same pass, no second round of requests
                    bookable = [s for s in sites.get(c["id"], []) if s.bookable]
                    c["sites"] = len(bookable)
                    hist = collections.Counter(int(v) for s in bookable
                                               if (v := s.get("Max Vehicle Length")).isdigit() and int(v) > 0)
                    c["lengths"] = dict(hist)
                fit = lambda s: int(v) if (v := s.get("Max Vehicle Length")).isdigit() else 0  # noqa: E731
                counts = webexport.export_provider(out, "ca", rc.label, campgrounds, sites, fit,
                                                   "ReserveCalifornia site lists (no per-site details)",
                                                   reservecal.IMAGE_BASE, rc.map_images)
            log(f"{prefix}: {counts['campgrounds']} campgrounds, {counts['sites']} sites, {counts['files']} files")
    log(f"zips: {webexport.export_zips(out, ZIP_FILE)} files")
    log(f"wrote {out} ({client.request_count} requests{'; local mock' if args.local else ''})")
    return 0


def _list_name(args):
    parts = ["campgrounds"]
    if args.near:
        parts.append("near_" + re.sub(r"[^0-9A-Za-z.-]+", "_", args.near.strip()))
    if args.drive:
        parts.append("drive")
    if args.max_miles is not None:
        parts.append(f"{args.max_miles:g}mi")
    if args.min_sites:
        parts.append(f"min{args.min_sites}")
    if args.min_length:
        parts.append(f"{args.min_length:g}ft")
    if args.providers:
        parts.append("-".join(args.providers))
    if args.states:
        parts.append("-".join(args.states).lower())
    return "_".join(parts) + ".txt"


MAX_ROUTED = 2000  # ~20 requests to the demo server; more than that is not "light use"


def cmd_campgrounds(args, log):
    from . import routing

    if (args.max_miles is not None or args.drive) and not args.near:
        raise ValueError("--max-miles and --drive need --near")
    if args.drive and args.max_miles is None:
        raise ValueError("--drive needs --max-miles (it limits how many campgrounds get routed)")
    catalog_path = Path(args.catalog) / templates.CATALOG_NAME
    catalog = templates.read_catalog(catalog_path)
    if not catalog:
        raise FileNotFoundError(f"{catalog_path} not found; run 'templates' once to build it")
    origin, label = geo.parse_origin(args.near) if args.near else (None, "")
    out = Path(args.out) if args.out else Path(args.catalog) / _list_name(args)

    router, base_cm = None, contextlib.nullcontext(None)
    if args.drive:
        candidates = [c for c in templates.select(catalog, args.min_sites, args.providers, args.states,
                                                  args.min_length)
                      if c["lat"] is not None and geo.miles(origin, (c["lat"], c["lon"])) <= args.max_miles]
        if len(candidates) > MAX_ROUTED:
            raise ValueError(f"{len(candidates)} campgrounds within {args.max_miles:g} straight-line miles; "
                             f"--drive routes at most {MAX_ROUTED}. Use a smaller --max-miles or more filters.")
        base_cm = _base_url(args.local)
    with base_cm as base:
        if args.drive:
            url = base or args.router_url or routing.OSRM_DEMO
            client = Client(delay=0.0 if base else max(args.delay, MIN_REMOTE_DELAY), log=log)
            cache = None if base else ROOT / ".cache" / "drive_cache.json"
            router = routing.OsrmRouter(client, url, cache, log)
        stats = templates.write_list(out, catalog, min_sites=args.min_sites, providers=args.providers,
                                     states=args.states, min_length=args.min_length, origin=origin, label=label, max_miles=args.max_miles,
                                     router=router)
    extra = [f"{stats['no_route']} with no road route" if stats["no_route"] else "",
             f"{stats['no_coords']} with unknown location" if stats["no_coords"] else ""]
    extra = ", ".join(e for e in extra if e)
    log(f"wrote {out} ({stats['listed']} campgrounds{'; ' + extra if extra else ''})")
    return 0


def main(argv=None, log=None):
    log = log or (lambda msg: print(msg, file=sys.stderr))
    args = _parser().parse_args(argv)
    try:
        commands = {"fetch": cmd_fetch, "templates": cmd_templates, "campgrounds": cmd_campgrounds,
                    "export-web": cmd_export_web}
        return commands[args.command](args, log)
    except (ProviderError, ValueError, FileNotFoundError, CooldownError) as e:
        log(f"error: {e}")
        return 2
