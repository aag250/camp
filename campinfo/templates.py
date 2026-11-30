"""Build templates/attributes.txt and templates/campgrounds.txt from the RIDB bulk CSV export.

The export (RIDBFullExport_V1_CSV.zip, ~250 MB, refreshed daily, no API key) is the only place that lists
every campground and every attribute name in one go, so it is used for templates rather than the APIs.
"""
import collections
import csv
import io
import zipfile
from pathlib import Path

from .model import EQUIPMENT_PREFIX, norm

EXPORT_URL_PATH = "/downloads/RIDBFullExport_V1_CSV.zip"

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
        campgrounds = {r["FacilityID"]: r["FacilityName"].strip() for r in _rows(z, "Facilities")
                       if r["FacilityTypeDescription"] == "Campground"}
        states = {r["FacilityID"]: r["AddressStateCode"].strip().upper() for r in _rows(z, "FacilityAddresses")
                  if r["FacilityID"] in campgrounds and r["AddressStateCode"].strip()}
        site_counts = collections.Counter(r["FacilityID"] for r in _rows(z, "Campsites")
                                          if r["FacilityID"] in campgrounds)

    _write_attributes(out_dir / "attributes.txt", attrs, equip)
    _write_campgrounds(out_dir / "campgrounds.txt", campgrounds, states, site_counts)
    return {"attributes": len(attrs), "equipment": len(equip), "campgrounds": len(campgrounds)}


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


def _write_campgrounds(path, campgrounds, states, site_counts):
    lines = [
        "# Campground template: every campground on recreation.gov (RIDB), sorted by state then name.",
        "# Uncomment a line by removing the leading '# '; the rest of the line stays a comment.",
        "# Site counts are from the bulk export; '0 sites' usually means first-come or not on recreation.gov.",
        "",
    ]
    order = sorted(campgrounds, key=lambda i: (states.get(i, "~"), campgrounds[i].casefold(), i))
    width = max((len(i) for i in campgrounds), default=0)
    for fid in order:
        state = states.get(fid, "??")
        lines.append(f"# {fid:<{width}}  # {state}  {campgrounds[fid]}  ({site_counts.get(fid, 0)} sites)")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
