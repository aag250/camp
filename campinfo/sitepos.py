"""Fill gaps in recreation.gov's site positions (for step 3's site map), without any requests.

recreation.gov leaves about 16% of bookable sites without a latitude / longitude. Two fallbacks, in order:

1. Hand-placed positions kept in this repo (campinfo/data/site_positions.json), made with
   tools/place_sites.py by looking at the campground's own map. Campsite.pos = "manual".
2. An estimate: a numbered site whose two numbered neighbours (14 -> 13 and 15, same prefix) both have
   positions close together goes halfway between them. Tested by hiding known sites: typically about 19 m
   off, roughly one site-width, so it's shown as approximate. Campsite.pos = "est".

Official positions are replaced only for campgrounds listed under "ignoreOfficial" in the same file: ones whose
recreation.gov positions are known to be wrong (e.g. Silver Lake East after its remodel). There every official
position is dropped and only hand-placed ones (and estimates between them) are used, at every export, so a data
refresh can't bring the wrong ones back. Each entry keeps a fingerprint of the positions it overrides; when
recreation.gov's positions change, the export says so, so the entry can be reviewed (they may have fixed them).
Estimates are made only from official or hand-placed positions (never from other estimates), so errors don't chain.
"""
import hashlib
import json
import math
import re
from pathlib import Path

FALLBACK = Path(__file__).parent / "data" / "site_positions.json"
MAX_NEIGHBOUR_GAP_M = 150  # neighbours further apart than this are probably on different rows or loops

_NUMBERED = re.compile(r"^(?:SITE\s*:?\s*)?([A-Z]*)\s*-?\s*0*(\d+)$")


def site_key(name):
    """'014' -> ('', 14), 'A-12' -> ('A', 12), 'T101' -> ('T', 101); None for '14A', 'GROUP', etc."""
    m = _NUMBERED.match((name or "").strip().upper())
    return (m.group(1), int(m.group(2))) if m else None


def metres(a, b):
    """Distance in metres between two (lat, lon) points close together (flat-earth, fine at campground scale)."""
    dx = (a[1] - b[1]) * 111320 * math.cos(math.radians((a[0] + b[0]) / 2))
    dy = (a[0] - b[0]) * 110540
    return math.hypot(dx, dy)


def _read(path):
    path = Path(path)
    return json.loads(path.read_text()) if path.exists() else {}


def load_manual(path=FALLBACK):
    """{campsite_id: {"campground", "site", "lat", "lon", ...}} from the repo's fallback file ({} if absent)."""
    return _read(path).get("sites", {})


def load_ignored(path=FALLBACK):
    """{facility id: {"name", "reason", "since", "fingerprint"}}: campgrounds whose official positions are wrong."""
    return _read(path).get("ignoreOfficial", {})


def fingerprint(sites):
    """A short hash of a campground's official positions (to notice when recreation.gov changes them)."""
    pts = sorted((s.campsite_id, round(s.lat, 6), round(s.lon, 6)) for s in sites if s.lat is not None)
    return hashlib.sha256(json.dumps(pts).encode()).hexdigest()[:16]


def drop_official(by_facility, ignored):
    """Remove official positions in the ignored campgrounds, in place. Returns {facility id: message} for those
    whose official positions changed since the entry was made (worth a look: recreation.gov may have fixed them)."""
    changed = {}
    for fid, entry in ignored.items():
        sites = by_facility.get(fid)
        if not sites:
            continue
        if entry.get("fingerprint") and fingerprint(sites) != entry["fingerprint"]:
            changed[fid] = (f"{entry.get('name', fid)}: recreation.gov's site positions changed since they were set "
                            f"aside on {entry.get('since', '?')} ({entry.get('reason', 'no reason given')}); check "
                            "whether the ignoreOfficial entry in campinfo/data/site_positions.json is still needed")
        for s in sites:
            s.lat = s.lon = None
            s.pos = ""
    return changed


def fill(by_facility, manual=None, ignored=None, log=None):
    """Fill missing positions in place. by_facility: {facility id: [Campsite]}. Non-bookable (host / staff) sites
    are filled too, so the site map can show them greyed out; the counts are of bookable sites only.
    Returns {facility id: {"missing": n before, "manual": n, "est": n, "left": n after}} for campgrounds that had gaps."""
    manual = load_manual() if manual is None else manual
    ignored = load_ignored() if ignored is None else ignored
    for message in drop_official(by_facility, ignored).values():
        if log:
            log(f"note: {message}")
    report = {}
    for fid, sites in by_facility.items():
        todo = [s for s in sites if s.lat is None]
        if not todo:
            continue
        missing = [s for s in todo if s.bookable]
        for s in todo:
            m = manual.get(str(s.campsite_id))
            # the site name must still match: guards against recreation.gov reusing or renumbering an id
            if m and m.get("site", "").strip() == s.site.strip():
                s.lat, s.lon, s.pos = float(m["lat"]), float(m["lon"]), "manual"
        known = {}
        for s in sites:
            if s.lat is not None and (k := site_key(s.site)):
                known.setdefault(k, (s.lat, s.lon))
        for s in todo:
            if s.lat is not None or not (k := site_key(s.site)):
                continue
            a, b = known.get((k[0], k[1] - 1)), known.get((k[0], k[1] + 1))
            if a and b and metres(a, b) <= MAX_NEIGHBOUR_GAP_M:
                s.lat, s.lon, s.pos = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2, "est"
        if missing:
            report[fid] = {"missing": len(missing), "manual": sum(1 for s in missing if s.pos == "manual"),
                           "est": sum(1 for s in missing if s.pos == "est"),
                           "left": sum(1 for s in missing if s.lat is None)}
    return report


def save_manual(entries, path=FALLBACK, ignored=None):
    """Write the fallback file: sorted, one site per line-ish (readable diffs). ignored=None keeps the file's own."""
    ignored = load_ignored(path) if ignored is None else ignored
    doc = {
        "about": "Hand-placed site positions for recreation.gov sites, made with tools/place_sites.py from each "
                 "campground's map. 'sites' fill positions recreation.gov doesn't have, keyed by campsite id ('site' "
                 "must still match the site's name). 'ignoreOfficial' lists campgrounds whose recreation.gov "
                 "positions are wrong: all of them are dropped there, so only the hand-placed ones are used.",
        "ignoreOfficial": {k: ignored[k] for k in sorted(ignored)},
        "sites": {k: entries[k] for k in sorted(entries, key=lambda x: (entries[x]["campground"], x))},
    }
    Path(path).write_text(json.dumps(doc, indent=1, sort_keys=False) + "\n")
