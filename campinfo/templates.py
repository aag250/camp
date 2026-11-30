"""Build templates/attributes.txt and templates/campgrounds.txt from the RIDB bulk CSV export.

The export (RIDBFullExport_V1_CSV.zip, ~250 MB, refreshed daily, no API key) is the only place that lists
every campground and every attribute name in one go, so it is used for templates rather than the APIs.
"""
import collections
import csv
import io
import zipfile
from pathlib import Path

from . import geo
from .model import EQUIPMENT_PREFIX, norm

EXPORT_URL_PATH = "/downloads/RIDBFullExport_V1_CSV.zip"
CATALOG_NAME = "campgrounds.csv"  # id, name, state, lat, lon, sites: lets --near work without the export
CATALOG_FIELDS = ["id", "name", "state", "lat", "lon", "sites"]

TRAILER_FIT = [
    ("Driveway Length", "feet; length of the parking pad"),
    ("Max Vehicle Length", "feet; longest equipment the site is rated for"),
    ("Equipment: Trailer", "feet; permitted-equipment max length for trailers"),
    ("Equipment: Fifth Wheel", "feet"),
    ("Equipment: RV", "feet"),
    ("Driveway Entry", "Back-In / Pull-Through / Parallel"),
    ("Driveway Surface", "Paved / Gravel / ..."),
    ("Driveway Grade", "Slight / Moderate / Severe"),
    ("Double Driveway", ""),
    ("Site Length", "feet"),
    ("Site Width", "feet"),
    ("Site Height/Overhead Clearance", "feet"),
    ("Max Num of Vehicles", "tow vehicle counts too"),
    ("Site Access", "Drive In / Walk In / Hike In ..."),
    ("Capacity/Size Rating", "Single / Double / Group"),
    ("Is Equipment Mandatory", ""),
]
STATE_CODES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA", "COLORADO": "CO",
    "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC", "FLORIDA": "FL", "GEORGIA": "GA",
    "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL", "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS",
    "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA",
    "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT",
    "NEBRASKA": "NE", "NEVADA": "NV", "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM",
    "NEW YORK": "NY", "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK",
    "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA",
    "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY", "PUERTO RICO": "PR", "GUAM": "GU",
    "VIRGIN ISLANDS": "VI", "AMERICAN SAMOA": "AS",
}


def state_code(value):
    value = " ".join(value.split()).upper()
    return STATE_CODES.get(value, value)


HOOKUPS = ["Electricity Hookup", "Water Hookup", "Sewer Hookup", "Full Hookup"]
# Returned by the recreation.gov JSON API but absent from RIDB (seen Nov 2026).
JSON_API_ONLY = ["Map X Coordinate", "Map Y Coordinate"]


def _rows(z, table):
    with z.open(f"{table}_API_v1.csv") as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def _spellings(names):
    """Case-insensitive dedupe; keep the most common spelling, preferring mixed case over ALL CAPS."""
    by_key = collections.defaultdict(collections.Counter)
    for name, count in names.items():
        name = " ".join(name.split())
        if name:
            by_key[norm(name)][name] += count
    return {k: max(c, key=lambda n: (not n.isupper(), c[n])) for k, c in by_key.items()}


def build(zip_path, out_dir):
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path) as z:
        names = collections.Counter(r["AttributeName"] for r in _rows(z, "CampsiteAttributes"))
        names.update(JSON_API_ONLY)
        attrs = _spellings(names)
        equip = _spellings(collections.Counter(r["EquipmentName"] for r in _rows(z, "PermittedEquipment")))
        facilities = {r["FacilityID"]: r for r in _rows(z, "Facilities")
                      if r["FacilityTypeDescription"] == "Campground"}
        states = {r["FacilityID"]: state_code(r["AddressStateCode"]) for r in _rows(z, "FacilityAddresses")
                  if r["FacilityID"] in facilities and r["AddressStateCode"].strip()}
        site_counts = collections.Counter(r["FacilityID"] for r in _rows(z, "Campsites")
                                          if r["FacilityID"] in facilities)

    catalog = [{"id": fid, "name": f["FacilityName"].strip(), "state": states.get(fid, ""),
                "lat": _coord(f["FacilityLatitude"]), "lon": _coord(f["FacilityLongitude"]),
                "sites": site_counts.get(fid, 0)} for fid, f in facilities.items()]
    _write_attributes(out_dir / "attributes.txt", attrs, equip)
    write_catalog(out_dir / CATALOG_NAME, catalog)
    _write_campgrounds(out_dir / "campgrounds.txt", catalog)
    return {"attributes": len(attrs), "equipment": len(equip), "campgrounds": len(catalog), "catalog": catalog}


def _coord(value):
    """RIDB uses 0 (or blank) for unknown coordinates."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f != 0 else None


def write_catalog(path, catalog):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CATALOG_FIELDS)
        w.writeheader()
        for c in sorted(catalog, key=lambda c: int(c["id"]) if c["id"].isdigit() else 0):
            w.writerow({**c, "lat": "" if c["lat"] is None else f"{c['lat']:.5f}",
                        "lon": "" if c["lon"] is None else f"{c['lon']:.5f}"})


def read_catalog(path):
    with open(path, newline="", encoding="utf-8") as f:
        return [{**r, "lat": _coord(r["lat"]), "lon": _coord(r["lon"]), "sites": int(r["sites"] or 0)}
                for r in csv.DictReader(f)]


def _write_attributes(path, attrs, equip):
    lines = [
        "# Attribute template: uncomment (remove the leading '# ') the attributes you want as CSV columns.",
        "# Matching is case-insensitive. Text after a second '#' is a comment and is ignored.",
        "# 'Equipment: <name>' is not an attribute; it is the site's permitted max length for that equipment.",
        "# Generated from the RIDB bulk export by: python3 -m campinfo templates",
        "",
        "# ---- Fitting a trailer / RV ----",
    ]
    used = set()
    for name, note in TRAILER_FIT:
        key = norm(name)
        if key.startswith(EQUIPMENT_PREFIX):
            eq = norm(key[len(EQUIPMENT_PREFIX):])
            if eq not in equip:
                continue
            name = f"Equipment: {equip[eq]}"
        elif key in attrs:
            name = attrs[key]
        used.add(norm(name))
        lines.append(f"# {name}" + (f"  # {note}" if note else ""))

    lines += ["", "# ---- Hookups ----"]
    for name in HOOKUPS:
        used.add(norm(name))
        lines.append(f"# {attrs.get(norm(name), name)}")

    lines += ["", "# ---- Permitted equipment max length (feet) ----"]
    for key in sorted(equip):
        name = f"Equipment: {equip[key]}"
        if norm(name) not in used:
            lines.append(f"# {name}")

    lines += ["", "# ---- Everything else ----"]
    for key in sorted(attrs):
        if key not in used:
            lines.append(f"# {attrs[key]}")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def _line(c, width, prefix=""):
    return f"# {c['id']:<{width}}  # {prefix}{c['state'] or '??'}  {c['name']}  ({c['sites']} sites)"


def _write_campgrounds(path, catalog):
    lines = [
        "# Campground template: every campground on recreation.gov (RIDB), sorted by state then name.",
        "# Uncomment a line by removing the leading '# '; the rest of the line stays a comment.",
        "# Site counts are from the bulk export; '0 sites' usually means first-come or not on recreation.gov.",
        "# For a list sorted by distance: python3 -m campinfo templates --near <ZIP>",
        "",
    ]
    width = max((len(c["id"]) for c in catalog), default=0)
    for c in sorted(catalog, key=lambda c: (c["state"] or "~", c["name"].casefold(), c["id"])):
        lines.append(_line(c, width))
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_near(path, catalog, origin, label, max_miles=None, min_sites=0):
    """Campgrounds sorted by straight-line distance from origin (lat, lon). Returns (listed, unknown).

    With max_miles, the no-coordinates section only lists states that have a campground in range.
    """
    catalog = [c for c in catalog if c["sites"] >= min_sites]
    located = sorted(((geo.miles(origin, (c["lat"], c["lon"])), c) for c in catalog if c["lat"] is not None),
                     key=lambda dc: (dc[0], dc[1]["id"]))
    if max_miles is not None:
        located = [(d, c) for d, c in located if d <= max_miles]
    states = {c["state"] for _, c in located if c["state"]} if max_miles is not None else None
    no_coords = [c for c in catalog if c["lat"] is None]
    unknown = sorted((c for c in no_coords if states is None or c["state"] in states),
                     key=lambda c: (c["state"] or "~", c["name"].casefold(), c["id"]))
    width = max((len(c["id"]) for c in catalog), default=0)
    dwidth = len(f"{located[-1][0]:.0f}") if located else 1
    lines = [
        f"# Campgrounds by straight-line distance from {label}"
        + (f", within {max_miles:g} miles" if max_miles is not None else "")
        + (f", with at least {min_sites} reservable site(s)" if min_sites else "") + ".",
        "# Driving distance is often much longer, especially in the mountains.",
        "# Uncomment a line by removing the leading '# '; the rest of the line stays a comment.",
        "",
    ]
    lines += [_line(c, width, f"{d:{dwidth}.0f} mi  ") for d, c in located]
    if unknown:
        where = f" in {', '.join(sorted(states))}" if states is not None else ""
        lines += ["", f"# ---- {len(unknown)} campgrounds{where} with no coordinates in RIDB (distance unknown) ----"]
        lines += [_line(c, width) for c in unknown]
    if len(unknown) < len(no_coords):
        lines += ["", f"# ({len(no_coords) - len(unknown)} more campgrounds without coordinates are elsewhere or have"
                      " no state; see campgrounds.txt)"]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    return len(located), len(unknown)
