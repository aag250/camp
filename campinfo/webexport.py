"""Static JSON for the web app (served from the `data` branch). Provider-neutral.

Layout of the output directory (= root of the data branch):
  meta.json                          {"schema": 1, "providers": {"us": {...}, "ca": {...}}}
  <provider>/catalog.json            {"columns": [...], "rows": [[...], ...]}      one row per campground
  <provider>/sites/<STATE>.json      {"columns": [...], "campgrounds": {"<id>": [[...], ...]}}
  zips/<first two digits>.json       {"93720": [lat, lon], ...}

Refreshing one provider rewrites only its folder and its meta.json entry.
"""
import collections
import csv
import datetime
import gzip
import json
import math
import shutil
from pathlib import Path

from .rv import rv_allowed


SCHEMA = 1
# Columns shown in the site table. Values are already standardized by the providers.
SITE_ATTRIBUTES = [
    "Capacity/Size Rating", "Max Vehicle Length", "Driveway Length", "Site Length", "Site Width", "Driveway Entry", "Driveway Surface",
    "Driveway Grade", "Site Height/Overhead Clearance", "Max Num of Vehicles", "Electricity Hookup",
    "Water Hookup", "Sewer Hookup", "Full Hookup", "Shade", "Site Access", "Pets Allowed",
    "Equipment: Trailer", "Equipment: RV", "Equipment: Fifth Wheel",
]
# rvSites / rvLengths: the same counts over sites that may take RVs (rv_allowed != "No"); None if the campground
# has no site details in this export (the web app then falls back to sites / lengths).
CATALOG_COLUMNS = ["id", "name", "state", "lat", "lon", "sites", "lengths", "rvSites", "rvLengths"]
# lat / lon: the site's own position (5 decimals, about 1 m), for step 3's site map; None if unknown
# pos: null when lat / lon are official, "manual" (hand-placed from the campground map) or "est" (estimated): sitepos.py
# mapX / mapY: the site's centre in pixels on the campground's map image (sites file "maps"), ReserveCalifornia only
SITE_COLUMNS = ["site", "loop", "type", "fit", "rv"] + SITE_ATTRIBUTES + ["campsite_id", "url", "photo", "lat", "lon", "pos",
                                                                          "mapX", "mapY"]
NO_STATE = "XX"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    # allow_nan=False: browsers reject NaN/Infinity in JSON, so fail the export instead of shipping a broken file
    path.write_text(json.dumps(data, separators=(",", ":"), ensure_ascii=False, allow_nan=False), encoding="utf-8")


def _num(v):
    """'40' -> 40, '27.5' -> 27.5, other text unchanged; non-finite ('NaN', 'inf') -> None (no value)."""
    try:
        f = float(v)
    except (TypeError, ValueError):
        return v
    if not math.isfinite(f):
        return None
    return int(f) if f.is_integer() else f


def export_provider(out_dir, prefix, label, campgrounds, sites, fit_length, source, photo_base="", maps=None):
    """campgrounds: catalog rows (dicts as in templates.read_catalog); sites: {id: [Campsite]} (bookable only);
    maps: {id: campground map image URL under photo_base} (sites' mapX / mapY are pixels on it).
    Replaces out_dir/<prefix>/ entirely and updates meta.json. Returns counts."""
    out_dir = Path(out_dir)
    pdir = out_dir / prefix
    if pdir.exists():
        shutil.rmtree(pdir)
    states = {c["id"]: (c["state"] or NO_STATE) for c in campgrounds}
    rv = _rv_counts(sites, fit_length)
    rows = []
    for c in sorted(campgrounds, key=lambda c: int(c["id"])):
        rv_sites, rv_hist = rv.get(str(c["id"]), (None, None))
        rows.append([c["id"], c["name"], c["state"], c["lat"], c["lon"], c["sites"], _hist(c.get("lengths")),
                     rv_sites, _hist(rv_hist)])
    _write(pdir / "catalog.json", {"columns": CATALOG_COLUMNS, "rows": rows})

    stats = _stats(rows, sites, maps or {}, photo_base, fit_length)
    by_state = collections.defaultdict(dict)
    # state -> {campground: [[site, lat, lon], ...]} (map only; [site, lat, lon, mapX, mapY] when on a map image;
    # [site, lat, lon, null, null, pos] when the position is estimated or hand-placed: sitepos.py)
    unbookable = collections.defaultdict(dict)
    map_paths = collections.defaultdict(dict)  # state -> {campground: map image path under photo_base}
    n_sites = 0
    for cid, lst in sites.items():
        map_path = _photo_path((maps or {}).get(cid, ""), photo_base)
        others = [[s.site, _deg(s.lat), _deg(s.lon)] + ([s.map_x, s.map_y] if map_path and s.map_x is not None
                                                         else [None, None, s.pos] if s.pos else [])
                  for s in lst if not s.bookable and (s.lat is not None or (map_path and s.map_x is not None))]
        lst = [s for s in lst if s.bookable]
        if not lst:
            continue
        if others:
            unbookable[states.get(cid, NO_STATE)][cid] = others
        if map_path:
            map_paths[states.get(cid, NO_STATE)][cid] = map_path
        table = [[s.site, s.loop, s.type, fit_length(s) or None, rv_allowed(s.type, s.equipment) or None]
                 + [_num(s.get(a)) if s.get(a) != "" else None for a in SITE_ATTRIBUTES]
                 + [s.campsite_id, s.url, _photo_path(s.photo, photo_base), _deg(s.lat), _deg(s.lon), s.pos or None]
                 + ([s.map_x, s.map_y] if map_path else [None, None]) for s in lst]
        by_state[states.get(cid, NO_STATE)][cid] = table
        n_sites += len(table)
    for state, cgs in by_state.items():
        doc = {"columns": SITE_COLUMNS, "campgrounds": cgs}
        if unbookable.get(state):
            doc["unbookable"] = unbookable[state]  # staff / host sites: [site, lat, lon], for the site map
        if map_paths.get(state):
            doc["maps"] = map_paths[state]  # campground map images: paths under photoBase
        _write(pdir / "sites" / f"{state}.json", doc)

    meta_path = out_dir / "meta.json"
    meta = json.loads(meta_path.read_text()) if meta_path.exists() else {"schema": SCHEMA, "providers": {}}
    meta["schema"] = SCHEMA
    meta["providers"][prefix] = {
        "label": label, "source": source, "campgrounds": len(rows), "sites": n_sites,
        "generated": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "states": sorted(by_state),
        # photo column and "maps" hold paths under this base (links only; browsers fetch the images from the CDN)
        "photoBase": photo_base or None,
        "stats": stats,  # data coverage, shown on demand in the page's Settings panel
    }
    _write(meta_path, meta)
    return {"campgrounds": len(rows), "sites": n_sites, "files": len(by_state) + 1}


# Attributes counted in the coverage stats (sites without a value), in the order the page lists them.
STAT_ATTRIBUTES = ["type", "loop"] + SITE_ATTRIBUTES


def _stats(catalog_rows, sites, maps, photo_base, fit_length):
    """Coverage of one provider's data, over bookable sites (the ones the page lists). Counts only."""
    book = [s for lst in sites.values() for s in lst if s.bookable]
    with_sites = {cid for cid, lst in sites.items() if any(s.bookable for s in lst)}
    pos = collections.Counter()
    for s in book:
        if s.lat is not None:
            pos[s.pos or "official"] += 1
        elif s.map_x is not None and maps.get(s.campground_id):
            pos["mapImage"] += 1
        else:
            pos["none"] += 1

    def mapped(cid):
        return any(s.bookable and (s.lat is not None or (s.map_x is not None and maps.get(cid))) for s in sites[cid])

    rv = collections.Counter(rv_allowed(s.type, s.equipment) or "unknown" for s in book)
    missing = {}
    for a in STAT_ATTRIBUTES:
        get = (lambda s, a=a: getattr(s, a)) if a in ("type", "loop") else (lambda s, a=a: s.get(a))
        missing[a] = sum(1 for s in book if str(get(s) or "").strip() == "")
    return {
        "campgroundsWithSites": len(with_sites),
        "campgroundsNoSites": len(catalog_rows) - len(with_sites),
        "campgroundsNoCoords": sum(1 for r in catalog_rows if r[3] is None or r[4] is None),
        "campgroundsWithSiteMap": sum(1 for cid in with_sites if mapped(cid)),
        "campgroundsMapImage": sum(1 for cid in with_sites if maps.get(cid)),
        "unbookableSites": sum(1 for lst in sites.values() for s in lst if not s.bookable),
        "positions": {k: pos.get(k, 0) for k in ("official", "manual", "est", "mapImage", "none")},
        "photos": sum(1 for s in book if _photo_path(s.photo, photo_base)),
        "noLength": sum(1 for s in book if not fit_length(s)),
        "rv": {k: rv.get(k, 0) for k in ("Yes", "No", "unknown")},
        "missing": missing,
    }


def _deg(v):
    return None if v is None else round(v, 5)


def _hist(hist):
    """{feet: sites} -> [[feet, sites], ...] longest first; None stays None (never measured)."""
    return None if hist is None else sorted(([ft, n] for ft, n in hist.items()), reverse=True)


def _rv_counts(sites, fit_length):
    """{campground id: (bookable sites that may take RVs, {fit feet: those sites})} for campgrounds with site details.
    "May take RVs" = rv_allowed isn't "No": unknown types count, as in the web app's site filter."""
    out = {}
    for cid, lst in sites.items():
        ok = [s for s in lst if s.bookable and rv_allowed(s.type, s.equipment) != "No"]
        if not any(s.bookable for s in lst):
            continue
        hist = collections.Counter(int(f) for s in ok if (f := fit_length(s)))
        out[str(cid)] = (len(ok), dict(hist))
    return out


def _photo_path(url, base):
    """Store only the part after the provider's photo base (shorter files); None if no photo / other host."""
    return url[len(base):] if base and url and url.startswith(base) else None


def export_zips(out_dir, zip_file):
    """Split the ZIP-code centroids into small files by first two digits."""
    groups = collections.defaultdict(dict)
    with gzip.open(zip_file, "rt", encoding="utf-8", newline="") as f:
        for r in csv.DictReader(f):
            groups[r["zip"][:2]][r["zip"]] = [float(r["lat"]), float(r["lon"])]
    zdir = Path(out_dir) / "zips"
    if zdir.exists():
        shutil.rmtree(zdir)
    for prefix, entries in groups.items():
        _write(zdir / f"{prefix}.json", entries)
    return len(groups)

