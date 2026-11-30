"""Build tests/fixtures/reservecal/ from raw captures in research/reservecal/ (see capture_reservecal.py).

Keeps real responses, trimmed: availability slices, images, rates and long HTML are dropped.
Usage: python3 tools/build_fixtures_reservecal.py
"""
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "research" / "reservecal"
DEST = ROOT / "tests" / "fixtures" / "reservecal"
PLACE_KEYS = ["PlaceId", "Name", "City", "State", "Zip", "Latitude", "Longitude", "AllowWebBooking", "IsWebViewable"]
FACILITY_KEYS = ["FacilityId", "PlaceId", "Name", "ShortName", "FacilityType", "AllowWebBooking"]
DETAIL_DROP = {"Images", "Unit360Image", "Rate", "Fee", "UnitImage"}


def main():
    for sub in ("grid", "details"):
        (DEST / sub).mkdir(parents=True, exist_ok=True)
    places = json.loads((SRC / "places.json").read_text())
    (DEST / "places.json").write_text(json.dumps([{k: p.get(k) for k in PLACE_KEYS} for p in places], indent=1))
    facilities = json.loads((SRC / "facilities.json").read_text())
    (DEST / "facilities.json").write_text(
        json.dumps([{k: f.get(k) for k in FACILITY_KEYS} for f in facilities], indent=1))

    n_units = 0
    for path in sorted(SRC.glob("grid_*.json")):
        fid = path.stem.split("_", 1)[1]
        if not fid.isdigit():
            continue  # winter / bogus probes are research only
        grid = json.loads(path.read_text())
        for u in grid["Facility"]["Units"].values():
            u["Slices"] = {}
            uid = u["UnitId"]
            detail = json.loads((SRC / f"details_{uid}.json").read_text())
            for k in DETAIL_DROP:
                detail.pop(k, None)
            detail.get("Unit", {}).pop("DescriptionHtml", None)
            for a in (detail.get("Amenities") or {}).values():
                for k in ("IDate", "UDate", "ImagePath", "UCashierName", "UStoreId", "Description"):
                    a.pop(k, None)
            (DEST / "details" / f"{uid}.json").write_text(json.dumps(detail, indent=1, sort_keys=True))
            n_units += 1
        (DEST / "grid" / f"{fid}.json").write_text(json.dumps(grid, indent=1, sort_keys=True))
    bogus = SRC / "grid_bogus.json"
    if bogus.exists():
        (DEST / "grid_invalid.json").write_text(bogus.read_text())
    print(f"fixtures: {len(places)} places, {len(facilities)} facilities, {n_units} units")


if __name__ == "__main__":
    main()
