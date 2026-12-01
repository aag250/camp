"""Write templates/ from the providers' catalogs. Provider-neutral.

Files (all under templates/):
  campgrounds.csv       provider, id, name, state, lat, lon, sites   (data; lets --near work offline)
  attribute_names.csv   provider, kind, name, count                  (data; lets one provider refresh alone)
  campgrounds.txt       commented-out campground list, prefixed ids, by state then name
  attributes.txt        commented-out attribute list, each tagged with the providers that have it
"""
import collections
import csv
from pathlib import Path

from . import geo
from .model import EQUIPMENT_PREFIX, norm

CATALOG_NAME = "campgrounds.csv"
CATALOG_FIELDS = ["provider", "id", "name", "state", "lat", "lon", "sites", "lengths"]
ATTR_NAMES = "attribute_names.csv"
ATTR_FIELDS = ["provider", "kind", "name", "count"]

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
    ("Site Access", "Drive-In / Walk-In / Hike-In ..."),
    ("Capacity/Size Rating", "Single / Double / Group"),
    ("Is Equipment Mandatory", ""),
]
HOOKUPS = [("Electricity Hookup", "amps, e.g. 30/50"), ("Water Hookup", ""), ("Sewer Hookup", ""),
           ("Full Hookup", "amps")]


# ---------------------------------------------------------------- data files

def _num(value, cast=float):
    try:
        return cast(value)
    except (TypeError, ValueError):
        return None


def _fmt_lengths(hist):
    """{40: 31, 36: 2} -> '40x31;36x2' (bookable sites by Max Vehicle Length). None -> '' (not known)."""
    if hist is None:
        return ""
    return ";".join(f"{ft}x{n}" for ft, n in sorted(hist.items(), reverse=True)) or "-"


def _parse_lengths(text):
    if not text:
        return None          # never measured (e.g. ReserveCalifornia without --count-sites)
    if text == "-":
        return {}            # measured: no site reports a length
    return {int(ft): int(n) for ft, n in (part.split("x") for part in text.split(";"))}


def fitting(c, min_length):
    """Bookable sites rated for at least min_length feet; None if the campground was never measured."""
    hist = c.get("lengths")
    return None if hist is None else sum(n for ft, n in hist.items() if ft >= min_length)


def write_catalog(path, catalog):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=CATALOG_FIELDS)
        w.writeheader()
        for c in sorted(catalog, key=lambda c: (c["provider"], int(c["id"]))):
            w.writerow({**c, "lat": "" if c["lat"] is None else f"{c['lat']:.5f}",
                        "lon": "" if c["lon"] is None else f"{c['lon']:.5f}",
                        "sites": "" if c["sites"] is None else c["sites"],
                        "lengths": _fmt_lengths(c.get("lengths"))})


def read_catalog(path):
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        # files written before providers existed have no provider column: those rows are all recreation.gov
        return [{**r, "provider": r.get("provider") or "us", "lat": _num(r["lat"]) or None,
                 "lon": _num(r["lon"]) or None, "sites": _num(r["sites"], int),
                 "lengths": _parse_lengths(r.get("lengths"))} for r in csv.DictReader(f)]


def write_attr_names(path, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=ATTR_FIELDS)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: (r["provider"], r["kind"], r["name"].casefold())))


def read_attr_names(path):
    if not Path(path).exists():
        return []
    with open(path, newline="", encoding="utf-8") as f:
        return [{**r, "count": int(r["count"])} for r in csv.DictReader(f)]


def merge(old_rows, provider_rows):
    """Replace rows of the refreshed providers, keep the others. provider_rows: {prefix: [rows]}."""
    return [r for r in old_rows if r["provider"] not in provider_rows] + \
           [r for rows in provider_rows.values() for r in rows]


# ---------------------------------------------------------------- text templates

def _spellings(rows):
    """Case-insensitive dedupe across providers; most common spelling, mixed case beats ALL CAPS.
    -> {norm(name): (spelling, {providers})}"""
    counts = collections.defaultdict(collections.Counter)
    providers = collections.defaultdict(set)
    for r in rows:
        name = " ".join(r["name"].split())
        if name:
            counts[norm(name)][name] += r["count"]
            providers[norm(name)].add(r["provider"])
    return {k: (max(c, key=lambda n: (not n.isupper(), c[n])), providers[k]) for k, c in counts.items()}


def _tag(providers):
    return "[" + " ".join(sorted(providers, key=lambda p: (p != "us", p))) + "]"


def write_attributes(path, attr_rows, shared):
    """shared: {prefix: set of shared attribute names the provider maps its own fields onto}."""
    attrs = _spellings(r for r in attr_rows if r["kind"] == "attribute")
    equip = _spellings(r for r in attr_rows if r["kind"] == "equipment")
    for prefix, names in shared.items():
        for name in names:
            key = norm(name)
            spelling, provs = attrs.get(key, (name, set()))
            attrs[key] = (spelling, provs | {prefix})

    lines = [
        "# Attribute template: uncomment (remove the leading '# ') the attributes you want as CSV columns.",
        "# Matching is case-insensitive. Text after a second '#' is a comment and is ignored.",
        "# [us] = recreation.gov, [ca] = ReserveCalifornia: the providers that report the attribute.",
        "# 'Equipment: <name>' is the site's permitted max length for that equipment (recreation.gov only).",
        "# Values are standardized across providers (e.g. Back-In, 30/50, Yes/No); `fetch --raw` keeps originals.",
        "# Generated by: python3 -m campinfo templates",
        "",
    ]
    used = set()

    def section(title, entries):
        lines.append(f"# ---- {title} ----")
        for name, note in entries:
            key = norm(name)
            if key.startswith(EQUIPMENT_PREFIX):
                ekey = norm(key[len(EQUIPMENT_PREFIX):])
                if ekey not in equip:
                    continue
                spelling, provs = equip[ekey]
                name = f"Equipment: {spelling}"
            elif key in attrs:
                name, provs = attrs[key]
            else:
                continue
            used.add(norm(name))
            lines.append(f"# {name}  # {_tag(provs)}" + (f" {note}" if note else ""))
        lines.append("")

    section("Fitting a trailer / RV", TRAILER_FIT)
    section("Hookups", HOOKUPS)
    section("Permitted equipment max length (feet)",
            [(f"Equipment: {equip[k][0]}", "") for k in sorted(equip)])
    section("Everything else", [(attrs[k][0], "") for k in sorted(attrs) if k not in used])
    path.write_text("\n".join(lines).rstrip() + "\n", encoding="utf-8")
    return len(attrs), len(equip)


def _ref(c):
    return f"{c['provider']}:{c['id']}"


def _line(c, width, prefix="", min_length=0):
    sites = "" if c["sites"] is None else f"{c['sites']} sites"
    if min_length and c.get("lengths") is not None:
        sites += f", {fitting(c, min_length)} fit {min_length:g} ft"
        if c["lengths"]:
            sites += f", max {max(c['lengths'])} ft"
    sites = f"  ({sites})" if sites else ""
    return f"# {_ref(c):<{width}}  # {prefix}{c['state'] or '??'}  {c['name']}{sites}"


def _by_state(c):
    return (c["state"] or "~", c["name"].casefold(), c["provider"], c["id"])


def write_campgrounds(path, catalog):
    lines = [
        "# Campground template: every campground from every provider, sorted by state then name.",
        "# us: = recreation.gov, ca: = ReserveCalifornia (California State Parks).",
        "# Uncomment a line by removing the leading '# '; the rest of the line stays a comment.",
        "# Site counts are bookable sites; '0 sites' usually means first-come or not bookable online.",
        "# Filtered / nearby lists: python3 -m campinfo campgrounds --help",
        "",
    ]
    width = max((len(_ref(c)) for c in catalog), default=0)
    lines += [_line(c, width) for c in sorted(catalog, key=_by_state)]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def select(catalog, min_sites=0, providers=None, states=None, min_length=0):
    """Filter catalog rows. Unknown counts / lengths (None) are kept: they can't be judged.

    The two size filters are independent: min_sites counts all bookable sites; min_length needs at least one
    site whose fit length (the largest length the site reports; see providers) is min_length feet or more.
    So 100 sites with 1 long one passes --min-sites 2 --min-length 40; a 1-site campground does not.
    """
    def ok(c):
        if providers and c["provider"] not in providers or states and c["state"] not in states:
            return False
        if min_sites and c["sites"] is not None and c["sites"] < min_sites:
            return False
        if min_length:
            fit = fitting(c, min_length)
            if fit is not None and fit < 1:
                return False
        return True
    return [c for c in catalog if ok(c)]


def write_list(path, catalog, *, min_sites=0, providers=None, states=None, min_length=0,
               origin=None, label="", max_miles=None, router=None):
    """A filtered campground list, optionally sorted by distance from origin (lat, lon).

    router: a routing.OsrmRouter for driving distance; then max_miles is driving miles. Straight-line
    distance never exceeds driving distance, so campgrounds beyond max_miles in a straight line are
    dropped before any routing request. Returns a dict of counts for logging.
    """
    from . import routing

    picked = select(catalog, min_sites, providers, states, min_length)
    line = lambda c, prefix="": _line(c, width, prefix, min_length)
    width = max((len(_ref(c)) for c in catalog), default=0)
    filters = [f"at least {min_sites} bookable site(s)" if min_sites else "",
               f"at least one site fitting {min_length:g} ft (any of max vehicle, driveway, site or "
               "permitted-equipment length)" if min_length else "",
               f"providers {', '.join(providers)}" if providers else "",
               f"states {', '.join(states)}" if states else ""]
    filters = [f for f in filters if f]
    unknown = any((c.get("lengths") if min_length else c["sites"]) is None for c in picked)
    head = ["# Campground list" + (f": {'; '.join(filters)}" if filters else "") + "."]
    if (min_sites or min_length) and unknown:
        what = "site lengths" if min_length else "site counts"
        head.append(f"# Campgrounds without {what} (ReserveCalifornia before `templates --count-sites`) "
                    "are kept unfiltered.")
    head.append("# Uncomment a line by removing the leading '# '; the rest of the line stays a comment.")
    stats = {"listed": 0, "no_coords": 0, "no_route": 0}

    if origin is None:
        lines = [line(c) for c in sorted(picked, key=_by_state)]
        stats["listed"] = len(lines)
        Path(path).write_text("\n".join(head + [""] + lines) + "\n", encoding="utf-8")
        return stats

    located = [(geo.miles(origin, (c["lat"], c["lon"])), c) for c in picked if c["lat"] is not None]
    if max_miles is not None:
        located = [(d, c) for d, c in located if d <= max_miles]
    no_route = []
    if router:
        drives = router.drives(origin, [(c["lat"], c["lon"]) for _, c in located])
        routed = [(dr, c) for dr, (_, c) in zip(drives, located) if dr]
        no_route = sorted((c for dr, (_, c) in zip(drives, located) if not dr), key=_by_state)
        if max_miles is not None:
            routed = [(dr, c) for dr, c in routed if dr.miles <= max_miles]
        routed.sort(key=lambda dc: (dc[0].miles, dc[1]["provider"], dc[1]["id"]))
        mw = len(f"{routed[-1][0].miles:.0f}") + 1 if routed else 2
        tw = max((len(routing.fmt_duration(dr.minutes)) for dr, _ in routed), default=1)
        body = [line(c, f"{('~' if dr.approximate else '') + format(dr.miles, '.0f'):>{mw}} mi "
                        f"{routing.fmt_duration(dr.minutes):>{tw}}  ") for dr, c in routed]
        kind = "driving distance (road miles, drive time)"
        in_range = [c for _, c in routed]
    else:
        located.sort(key=lambda dc: (dc[0], dc[1]["provider"], dc[1]["id"]))
        dw = len(f"{located[-1][0]:.0f}") if located else 1
        body = [line(c, f"{d:{dw}.0f} mi  ") for d, c in located]
        kind = "straight-line distance"
        in_range = [c for _, c in located]

    head[0] = (f"# Campgrounds by {kind} from {label}"
               + (f", within {max_miles:g} miles" if max_miles is not None else "")
               + (f"; {'; '.join(filters)}" if filters else "") + ".")
    if router:
        head.insert(1, "# Routes from OpenStreetMap via OSRM. '~' = the campground's coordinates are over "
                       f"{routing.FAR_FROM_ROAD_MILES:g} mi from a road,")
        head.insert(2, "# so that distance is approximate (common for ReserveCalifornia, which has one point per park).")
    else:
        head.insert(1, "# Driving distance is often much longer, especially in the mountains (try --drive).")

    lines = head + [""] + body
    if no_route:
        lines += ["", f"# ---- {len(no_route)} campgrounds with no road route found ----"]
        lines += [line(c) for c in no_route]
    states_in = {c["state"] for c in in_range if c["state"]} if max_miles is not None else None
    no_coords = [c for c in picked if c["lat"] is None]
    unknown = sorted((c for c in no_coords if states_in is None or c["state"] in states_in), key=_by_state)
    if unknown:
        where = f" in {', '.join(sorted(states_in))}" if states_in is not None else ""
        lines += ["", f"# ---- {len(unknown)} campgrounds{where} with no coordinates (distance unknown) ----"]
        lines += [line(c) for c in unknown]
    if len(unknown) < len(no_coords):
        lines += ["", f"# ({len(no_coords) - len(unknown)} more campgrounds without coordinates are elsewhere or have"
                      " no state; see campgrounds.txt)"]
    Path(path).write_text("\n".join(lines) + "\n", encoding="utf-8")
    stats.update(listed=len(body), no_coords=len(unknown), no_route=len(no_route))
    return stats
