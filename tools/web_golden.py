"""Expected results for the web app's parity test: run the CLI's own filtering and distance code over an
export-web data directory, so web/test/logic.test.mjs can check the browser gets the same answers.

Usage: python3 tools/web_golden.py DATA_DIR > golden.json
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from campinfo import geo, templates  # noqa: E402

CASES = [
    {},
    {"minSites": 2},
    {"minLength": 30},
    {"minLength": 38, "minSites": 5},
    {"minLength": 45, "minSites": 2},
    {"providers": ["ca"], "minSites": 1},
    {"providers": ["us"], "minLength": 40},
    {"states": ["CA"], "minSites": 10},
    {"states": ["NY"]},
]


def load_catalog(data_dir):
    meta = json.loads((data_dir / "meta.json").read_text())
    out = []
    for p in meta["providers"]:
        cat = json.loads((data_dir / p / "catalog.json").read_text())
        ix = {c: i for i, c in enumerate(cat["columns"])}
        for r in cat["rows"]:
            lengths = r[ix["lengths"]]
            out.append({"provider": p, "id": str(r[ix["id"]]), "name": r[ix["name"]], "state": r[ix["state"]] or "",
                        "lat": r[ix["lat"]], "lon": r[ix["lon"]], "sites": r[ix["sites"]],
                        "lengths": None if lengths is None else {int(ft): int(n) for ft, n in lengths}})
    return out


def main():
    data_dir = Path(sys.argv[1])
    catalog = load_catalog(data_dir)
    cases = []
    for c in CASES:
        picked = templates.select(catalog, c.get("minSites", 0), c.get("providers"), c.get("states"),
                                  c.get("minLength", 0))
        cases.append({"criteria": c, "refs": sorted(f"{x['provider']}:{x['id']}" for x in picked)})
    origin, _ = geo.parse_origin("93720")
    distances = {f"{c['provider']}:{c['id']}": geo.miles(origin, (c["lat"], c["lon"]))
                 for c in catalog if c["lat"] is not None}
    # RV verdict from the site type alone, for every type in the exported site tables (parity with logic.js)
    from campinfo.rv import rv_allowed
    types = set()
    for f in data_dir.glob("*/sites/*.json"):
        d = json.loads(f.read_text())
        t = d["columns"].index("type")
        types |= {r[t] or "" for rows in d["campgrounds"].values() for r in rows}
    # plus every type seen in the real data (Dec 2026), so CI covers more than the mock's few
    types |= set(json.loads((Path(__file__).resolve().parent.parent / "tests" / "fixtures" / "site_types.json")
                            .read_text()))
    rv_types = {t: rv_allowed(t) for t in sorted(types)}
    print(json.dumps({"cases": cases, "origin": list(origin), "zip": "93720", "distances": distances,
                      "rvTypes": rv_types}))


if __name__ == "__main__":
    main()
