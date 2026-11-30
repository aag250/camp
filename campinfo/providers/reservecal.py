"""ReserveCalifornia ("ca", California State Parks): UseDirect "RDR" API behind reservecalifornia.com.

Observed behaviour (Nov 2026), mirrored by the mock below. No API key.
  GET  https://www.reservecalifornia.com/config.json      {"rdrApiUrl": ".../rdr/", ...}  (the API host moves:
                                                          calirdr.usedirect.com was retired in 2026)
  GET  {rdr}fd/places                                     all parks: PlaceId, Name, State, Latitude, Longitude
  GET  {rdr}fd/facilities                                 all campgrounds: FacilityId, PlaceId, Name
  POST {rdr}search/grid  {FacilityId, StartDate, ...}     Facility.Units: {UnitId, Name, ShortName, VehicleLength}
                                                          unknown id -> 200, Message "Invalid FacilityId...", no units
  GET  {rdr}search/details/<unit>/startdate/<d>/nights/1/0/0
                                                          PullInTypeName, NightlyUnit.MaxVehicles,
                                                          Amenities {name: {Name, Value}} (grade, surface, hookups...)
"""
import datetime
import json
from pathlib import Path

from .. import normalize
from ..model import Campsite, norm
from . import CatalogData, Provider

SITE = "https://www.reservecalifornia.com"
SITE_LENGTH = "Site Length(Camp Space/Unit Max Length)"
SITE_WIDTH = "Site Width (Camp Space/Unit Max Width)"
# Shared name <- where ReserveCalifornia keeps it. Everything else is passed through under its own name.
SHARED = {"Max Vehicle Length": "grid VehicleLength", "Driveway Entry": "details PullInTypeName",
          "Site Length": SITE_LENGTH, "Site Width": SITE_WIDTH, "Max Num of Vehicles": "details MaxVehicles"}
GRID_ATTRIBUTES = {norm("Max Vehicle Length")}  # available without a per-site details request
# Amenity names seen in the captured campgrounds (Nov 2026). Others may exist and still work when requested.
NATIVE_ATTRIBUTES = [
    "Bathroom Type", "BBQ", "Campfire Allowed", "Driveway Grade", "Driveway Surface", "Electricity Hookup",
    "Fire Pit (Fire Ring Only)", "Fire Ring w/ Grill", "Food Locker", "Grills/Fire Ring", "Hook Up Type",
    "Hot Water", "Pad Length", "Pets Allowed", "Picnic Table", "Proximity to Water", "Sewer Hookup", "Shade",
    "Shower Type", "Site Height/Overhead Clearance", "Site Reserve Type", "Standard Campsite", "Tent Pad Length",
    "Tent Pad Width", "Toilet Type", "Water Hookup", SITE_LENGTH, SITE_WIDTH,
]


def grid_body(facility_id, start):
    return {"FacilityId": int(facility_id), "UnitSort": "", "StartDate": start.isoformat(),
            "EndDate": (start + datetime.timedelta(days=1)).isoformat(), "InSeasonOnly": True, "WebOnly": True,
            "IsADA": False, "RestrictADA": False, "UnitCategoryId": 0, "SleepingUnitId": 0, "MinVehicleLength": 0,
            "UnitTypesGroupIds": [], "AmenityIds": [], "CustomerId": 0, "customerClassificationId": 0}


def query_date(today=None):
    """A mid-summer date, so seasonal campgrounds report their sites."""
    today = today or datetime.date.today()
    year = today.year + (today > datetime.date(today.year, 7, 15))
    return datetime.date(year, 7, 15)


class ReserveCal(Provider):
    prefix = "ca"
    label = "ReserveCalifornia"
    shared_attributes = frozenset(SHARED)

    def __init__(self, client, base_url=None, raw=False, count_sites=False, **kw):
        super().__init__(client, base_url, **kw)
        self.count_sites = count_sites
        self.site = (base_url or SITE).rstrip("/")
        self.raw = raw
        self._rdr = None
        self._places = None
        self._facilities = None

    # ---- lookups (one request each per run) ----
    @property
    def rdr(self):
        if self._rdr is None:
            config = self.client.get_json(f"{self.site}/config.json")
            self._rdr = config["rdrApiUrl"].rstrip("/")
        return self._rdr

    def _lookups(self):
        if self._places is None:
            self._places = {p["PlaceId"]: p for p in self.client.get_json(f"{self.rdr}/fd/places")}
            self._facilities = {f["FacilityId"]: f for f in self.client.get_json(f"{self.rdr}/fd/facilities")}
        return self._places, self._facilities

    # ---- sites ----
    def campsites(self, campground_id, wanted=()):
        start = query_date()
        grid = self.client.post_json(f"{self.rdr}/search/grid", grid_body(campground_id, start))
        facility = grid.get("Facility") or {}
        units = sorted((facility.get("Units") or {}).values(), key=lambda u: (u.get("OrderBy", 0), u["UnitId"]))
        if not units:
            return []
        places, facilities = self._lookups()
        fac = facilities.get(int(campground_id), {})
        place = places.get(fac.get("PlaceId"), {})
        name = " - ".join(n for n in (place.get("Name"), facility.get("Name") or fac.get("Name")) if n)
        url = f"{SITE}/park/{fac.get('PlaceId', '')}/{campground_id}"
        details = any(norm(a) not in GRID_ATTRIBUTES for a in wanted)

        sites = []
        for u in units:
            unit_name = u.get("Name") or ""
            type_, _, site = unit_name.rpartition("#") if "#" in unit_name else ("", "", unit_name)
            attrs = {norm("Max Vehicle Length"): u.get("VehicleLength")}
            if details:
                d = self.client.get_json(
                    f"{self.rdr}/search/details/{u['UnitId']}/startdate/{start.isoformat()}/nights/1/0/0")
                amenities = {a["Name"]: a.get("Value", "") for a in (d.get("Amenities") or {}).values()}
                attrs.update({norm(k): v for k, v in amenities.items()})
                attrs[norm("Driveway Entry")] = d.get("PullInTypeName", "")
                attrs[norm("Max Num of Vehicles")] = (d.get("NightlyUnit") or {}).get("MaxVehicles", "")
                attrs[norm("Site Length")] = amenities.get(SITE_LENGTH, "")
                attrs[norm("Site Width")] = amenities.get(SITE_WIDTH, "")
                type_ = type_ or amenities.get("Standard Campsite") or (d.get("UnitType") or {}).get("Name", "")
            attrs = {k: "" if v is None else str(v) for k, v in attrs.items()}
            sites.append(Campsite(
                provider="ca", campground_id=str(campground_id), campground_name=name,
                campsite_id=str(u["UnitId"]), site=site.strip(), loop="", type=type_.strip(),
                attributes=attrs if self.raw else normalize.attributes(attrs), url=url,
                bookable=bool(u.get("AllowWebBooking", True))))
        return sites

    # ---- catalog ----
    def site_count(self, facility_id):
        """(bookable sites, {VehicleLength: sites}) for one campground (one grid request)."""
        grid = self.client.post_json(f"{self.rdr}/search/grid", grid_body(facility_id, query_date()))
        units = [u for u in ((grid.get("Facility") or {}).get("Units") or {}).values()
                 if u.get("AllowWebBooking", True)]
        lengths = {}
        for u in units:
            feet = u.get("VehicleLength")
            if isinstance(feet, (int, float)) and feet > 0:
                lengths[int(feet)] = lengths.get(int(feet), 0) + 1
        return len(units), lengths

    def catalog(self, log):
        """Site counts and lengths are unknown (None) unless count_sites: one request per campground."""
        places, facilities = self._lookups()
        counts, lengths = {}, {}
        if self.count_sites:
            log(f"ca: counting sites in {len(facilities)} campgrounds (one request each)...")
            for n, fid in enumerate(sorted(facilities), 1):
                counts[fid], lengths[fid] = self.site_count(fid)
                if n % 50 == 0:
                    log(f"  {n}/{len(facilities)}")
        campgrounds = []
        for fid, f in facilities.items():
            p = places.get(f.get("PlaceId"), {})
            lat, lon = p.get("Latitude") or None, p.get("Longitude") or None
            campgrounds.append({"id": str(fid), "name": " - ".join(n for n in (p.get("Name"), f.get("Name")) if n),
                                "state": (p.get("State") or "CA").strip().upper(), "lat": lat, "lon": lon,
                                "sites": counts.get(fid), "lengths": lengths.get(fid)})
        attrs = {name: 1 for name in NATIVE_ATTRIBUTES}
        return CatalogData(campgrounds, attrs)

    @staticmethod
    def mock(fixtures, state):
        return _Mock(Path(fixtures) / "reservecal", state)


class _Mock:
    def __init__(self, fixtures, state):
        self.fixtures = fixtures
        self.state = state

    def _json(self, *parts):
        path = self.fixtures.joinpath(*parts)
        return json.loads(path.read_text()) if path.exists() else None

    def handle(self, method, path, query, body, headers):
        if path == "/config.json":
            return 200, {"rdrApiUrl": f"{self.state.url}/rdr/", "dateFormat": "MM/dd/yyyy"}
        if not path.startswith("/rdr/"):
            return None
        parts = path[len("/rdr/"):].strip("/").split("/")
        if parts == ["fd", "places"]:
            return 200, self._json("places.json")
        if parts == ["fd", "facilities"]:
            return 200, self._json("facilities.json")
        if parts == ["search", "grid"] and method == "POST":
            fid = str((body or {}).get("FacilityId", ""))
            grid = self._json("grid", f"{fid}.json") if fid.isdigit() else None
            return 200, grid or self._json("grid_invalid.json")
        if parts[:2] == ["search", "details"] and len(parts) >= 3:
            detail = self._json("details", f"{parts[2]}.json") if parts[2].isdigit() else None
            return (200, detail) if detail else (200, {"Message": "Unit not found", "Unit": None})
        return None
