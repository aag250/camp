"""CSV writing: one file per campground plus a combined file."""
import csv
import re
from pathlib import Path

from .availability import summarize

LEAD_COLUMNS = ["provider", "campground_id", "campground", "site", "loop", "type"]
TRAIL_COLUMNS = ["campsite_id", "url"]
STAY_COLUMNS = ["available", "nights_free", "nights"]


def _natural(s):
    return [int(t) if t.isdigit() else t.casefold() for t in re.split(r"(\d+)", s)]


def slug(name):
    return re.sub(r"[^a-z0-9]+", "_", name.casefold()).strip("_") or "campground"


def _rows(sites, attributes, stay):
    for s in sorted(sites, key=lambda s: (_natural(s.loop), _natural(s.site))):
        nights = list(summarize(stay, s.availability or {})) if stay else []
        yield [s.provider, s.ref, s.campground_name, s.site, s.loop, s.type,
               *(s.get(a) for a in attributes), *nights, s.campsite_id, s.url]


def write_csv(path, sites, attributes, stay=None):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(LEAD_COLUMNS + list(attributes) + (STAY_COLUMNS if stay else []) + TRAIL_COLUMNS)
        w.writerows(_rows(sites, attributes, stay))


def write_all(out_dir, results, attributes, stay=None):
    """results: list of ((provider, campground_id), [Campsite]). Returns the paths written."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    written = []
    for (provider, cg_id), sites in results:
        if not sites:
            continue
        path = out_dir / f"{provider}_{cg_id}_{slug(sites[0].campground_name)}.csv"
        write_csv(path, sites, attributes, stay)
        written.append(path)
    combined = out_dir / "all_campsites.csv"
    write_csv(combined, [s for _, sites in results for s in sites], attributes, stay)
    written.append(combined)
    return written
