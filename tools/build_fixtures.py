"""Regenerate the mock-server fixtures in tests/fixtures/ from captured real data.

Inputs (not committed, see README "Refreshing fixtures"):
  research/sites_<id>.json   raw responses from
                             https://www.recreation.gov/api/search/campsites?fq=asset_id:<id>&size=1000
  research/ridb_cs_<id>.json  https://ridb.recreation.gov/api/v1/facilities/<id>/campsites?limit=500
  research/ridb_fac_<id>.json https://ridb.recreation.gov/api/v1/facilities/<id>
  research/ridb_export/      unzipped RIDBFullExport_V1_CSV.zip

Outputs:
  tests/fixtures/recgov/json_api/<id>.json   JSON API campsite list (rate tables stripped to save space)
  tests/fixtures/recgov/ridb/<id>.json       {"facility": {...}, "campsites": [...]} from the real RIDB API
  tests/fixtures/recgov/ridb_export.zip      small bulk export containing only the fixture campgrounds

Usage: python3 tools/build_fixtures.py [ID ...]
"""
import csv
import io
import json
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
RESEARCH = ROOT / "research"
EXPORT = RESEARCH / "ridb_export"
FIX = ROOT / "tests" / "fixtures" / "recgov"
DEFAULT_IDS = ["232805", "10124502", "234039"]
STRIP_JSON_KEYS = {"rates", "fee_templates", "price_range"}
STRIP_FAC_KEYS = {"FacilityDescription", "FacilityDirections", "FacilityUseFeeDescription", "Keywords"}


def read_csv(name, keep):
    path = EXPORT / f"{name}_API_v1.csv"
    with open(path, encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        return reader.fieldnames, [r for r in reader if keep(r)]


def main(ids):
    ids = set(ids)
    # JSON API fixtures
    for fid in ids:
        data = json.loads((RESEARCH / f"sites_{fid}.json").read_text())
        for s in data["campsites"]:
            for k in STRIP_JSON_KEYS:
                s.pop(k, None)
        (FIX / "json_api" / f"{fid}.json").write_text(json.dumps(data, indent=1, sort_keys=True))

    # RIDB fixtures: real API responses with media and long text stripped
    for fid in ids:
        cs = json.loads((RESEARCH / f"ridb_cs_{fid}.json").read_text())
        for s in cs["RECDATA"]:
            s["ENTITYMEDIA"] = []
        fac = json.loads((RESEARCH / f"ridb_fac_{fid}.json").read_text())
        facility = {k: v for k, v in fac.items() if not isinstance(v, (list, dict)) and k not in STRIP_FAC_KEYS}
        (FIX / "ridb" / f"{fid}.json").write_text(
            json.dumps({"facility": facility, "campsites": cs["RECDATA"]}, indent=1, sort_keys=True))

    # Bulk-export tables for the mini export zip
    fac_cols, facs = read_csv("Facilities", lambda r: r["FacilityID"] in ids)
    site_cols, sites = read_csv("Campsites", lambda r: r["FacilityID"] in ids)
    site_ids = {s["CampsiteID"] for s in sites}
    attr_cols, attrs = read_csv("CampsiteAttributes", lambda r: r["EntityID"] in site_ids)
    eq_cols, equip = read_csv("PermittedEquipment", lambda r: r["CampsiteID"] in site_ids)
    addr_cols, addrs = read_csv("FacilityAddresses", lambda r: r["FacilityID"] in ids)
    media_cols, media = read_csv("Media", lambda r: r["EntityType"] == "Campsite" and r["EntityID"] in site_ids)
    media = [{**m, "Description": "", "Credits": ""} for m in media]  # keep the fixture small

    # Mini bulk export. Add two non-campground facilities so the template generator's filter is exercised.
    _, extra = read_csv("Facilities", lambda r: r["FacilityTypeDescription"] == "Visitor Center")
    tables = {
        "Facilities": (fac_cols, facs + extra[:2]),
        "Campsites": (site_cols, sites),
        "CampsiteAttributes": (attr_cols, attrs),
        "PermittedEquipment": (eq_cols, equip),
        "FacilityAddresses": (addr_cols, addrs),
        "Media": (media_cols, media),
    }
    with zipfile.ZipFile(FIX / "ridb_export.zip", "w", zipfile.ZIP_DEFLATED) as z:
        for name, (cols, rows) in tables.items():
            buf = io.StringIO()
            w = csv.DictWriter(buf, fieldnames=cols)
            w.writeheader()
            w.writerows(rows)
            z.writestr(f"{name}_API_v1.csv", buf.getvalue())
    print(f"fixtures written for {sorted(ids)}")


if __name__ == "__main__":
    main(sys.argv[1:] or DEFAULT_IDS)
