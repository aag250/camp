"""Capture raw ReserveCalifornia responses into research/reservecal/ (gitignored) for building fixtures.

Uses the project's polite HTTP client. Roughly 3 + N(facilities) * (1 + sites) requests.
Usage: python3 tools/capture_reservecal.py [--delay 2] FACILITY_ID ...
"""
import argparse
import datetime
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from campinfo.http import Client  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "research" / "reservecal"
SITE = "https://www.reservecalifornia.com"


def grid_body(fid, start, in_season=True):
    end = start + datetime.timedelta(days=1)
    return {"FacilityId": int(fid), "UnitSort": "", "StartDate": start.isoformat(), "EndDate": end.isoformat(),
            "InSeasonOnly": in_season, "WebOnly": True, "IsADA": False, "RestrictADA": False,
            "UnitCategoryId": 0, "SleepingUnitId": 0, "MinVehicleLength": 0, "UnitTypesGroupIds": [],
            "AmenityIds": [], "CustomerId": 0, "customerClassificationId": 0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("facilities", nargs="+")
    ap.add_argument("--delay", type=float, default=2.0)
    args = ap.parse_args()
    OUT.mkdir(parents=True, exist_ok=True)
    c = Client(delay=args.delay)

    def save(name, data):
        (OUT / name).write_text(json.dumps(data, indent=1))

    config = c.get_json(f"{SITE}/config.json")
    save("config.json", config)
    base = config["rdrApiUrl"].rstrip("/")
    save("places.json", c.get_json(f"{base}/fd/places"))
    save("facilities.json", c.get_json(f"{base}/fd/facilities"))

    today = datetime.date.today()
    summer = datetime.date(today.year + (today.month > 6), 7, 15)
    for fid in args.facilities:
        grid = c.post_json(f"{base}/search/grid", grid_body(fid, summer))
        save(f"grid_{fid}.json", grid)
        units = (grid.get("Facility") or {}).get("Units") or {}
        print(f"{fid}: {len(units)} units", file=sys.stderr)
        for u in units.values():
            uid = u["UnitId"]
            save(f"details_{uid}.json",
                 c.get_json(f"{base}/search/details/{uid}/startdate/{summer.isoformat()}/nights/1/0/0"))
    # one off-season probe so the provider knows how the grid behaves outside the season
    winter = datetime.date(summer.year, 1, 15)
    save(f"grid_{args.facilities[0]}_winter_inseason.json",
         c.post_json(f"{base}/search/grid", grid_body(args.facilities[0], winter, True)))
    save(f"grid_{args.facilities[0]}_winter_allseason.json",
         c.post_json(f"{base}/search/grid", grid_body(args.facilities[0], winter, False)))
    print(f"{c.request_count} requests", file=sys.stderr)


if __name__ == "__main__":
    main()
