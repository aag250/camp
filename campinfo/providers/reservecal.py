"""ReserveCalifornia ("ca", California State Parks): UseDirect "RDR" API behind reservecalifornia.com.

Observed behaviour (Nov 2026), mirrored by the mock below. No API key.
  GET  https://www.reservecalifornia.com/config.json      {"rdrApiUrl": ".../rdr/", ...}  (the API host moves:
                                                          calirdr.usedirect.com was retired in 2026)
  GET  {rdr}fd/places                                     all parks: PlaceId, Name, State, Latitude, Longitude
  GET  {rdr}fd/facilities                                 all campgrounds: FacilityId, PlaceId, Name
  POST {rdr}search/grid  {FacilityId, StartDate, ...}     Facility.Units: {UnitId, Name, ShortName, VehicleLength}
                                                          unknown id -> 200, Message "Invalid FacilityId...", no units
                                                          Facility.FacilityImage: the campground map ("California/
                                                          Facilities/<name>.jpg"; ".../NoMapImage.jpg" if none),
                                                          Units.*.MapInfo.ImageCoordinateX/Y: the site's centre on
                                                          it in image pixels (-50/-50: not on the map)
  GET  {rdr}search/details/<unit>/startdate/<d>/nights/1/0/0
                                                          PullInTypeName, NightlyUnit.MaxVehicles,
                                                          Amenities {name: {Name, Value}} (grade, surface, hookups...)
"""
import datetime
import json
from pathlib import Path

from .. import availability as av, normalize
from ..model import Campsite, norm
from . import CatalogData, Provider

SITE = "https://www.reservecalifornia.com"
# Site photos and campground maps. The API names images by path only, and the host it suggests
# (cali-content.usedirect.com) answers 404; the website loads them from here (Dec 2026). Every site's photo is
# California/ParkImages/Units/<UnitId>.jpg (a site without one answers 403: the web app then says so).
IMAGE_BASE = f"{SITE}/images/"
NO_MAP = "NoMapImage"
SITE_LENGTH = "Site Length(Camp Space/Unit Max Length)"
SITE_WIDTH = "Site Width (Camp Space/Unit Max Width)"
# Shared name <- where ReserveCalifornia keeps it. Everything else is passed through under its own name.
SHARED = {"Max Vehicle Length": "grid VehicleLength", "Driveway Entry": "details PullInTypeName",
          "Capacity/Size Rating": "derived from the site type when it names it",
          "Site Length": SITE_LENGTH, "Site Width": SITE_WIDTH, "Max Num of Vehicles": "details MaxVehicles"}
# available without a per-site details request (capacity is derived from the grid's site type)
GRID_ATTRIBUTES = {norm("Max Vehicle Length"), norm("Capacity/Size Rating")}
# Amenity names seen in the captured campgrounds (Nov 2026). Others may exist and still work when requested.
NATIVE_ATTRIBUTES = [
    "Bathroom Type", "BBQ", "Campfire Allowed", "Driveway Grade", "Driveway Surface", "Electricity Hookup",
    "Fire Pit (Fire Ring Only)", "Fire Ring w/ Grill", "Food Locker", "Grills/Fire Ring", "Hook Up Type",
    "Hot Water", "Pad Length", "Pets Allowed", "Picnic Table", "Proximity to Water", "Sewer Hookup", "Shade",
    "Shower Type", "Site Height/Overhead Clearance", "Site Reserve Type", "Standard Campsite", "Tent Pad Length",
    "Tent Pad Width", "Toilet Type", "Water Hookup", SITE_LENGTH, SITE_WIDTH,
]


def capacity_from_type(site_type):
    """ReserveCalifornia has no capacity field; some site types name it ("Premium Double Hook Up ...",
    "Group Campsite", "Mini-Group Campsite"). Returns Single/Double/Triple/Quad/Group, or "" when the type
    doesn't say (we don't assume Single)."""
    words = site_type.casefold().replace("-", " ").split()
    for word, label in (("double", "Double"), ("triple", "Triple"), ("quad", "Quad"), ("group", "Group"),
                        ("single", "Single")):
        if word in words:
            return label
    return ""


def grid_body(facility_id, start, last_night=None):
    """EndDate is the last night stayed (inclusive), not the departure day."""
    end = last_night or start + datetime.timedelta(days=1)
    return {"FacilityId": int(facility_id), "UnitSort": "", "StartDate": start.isoformat(),
            "EndDate": end.isoformat(), "InSeasonOnly": True, "WebOnly": True,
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
        self.map_images = {}  # {facility id: campground map URL}, filled by campsites()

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
    def campsites(self, campground_id, wanted=(), stay=None):
        start = stay.arrive if stay else query_date()
        body = grid_body(campground_id, start, stay.last_night if stay else None)
        grid = self.client.post_json(f"{self.rdr}/search/grid", body)
        max_date = _date(grid.get("MaxDate"))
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
        image = facility.get("FacilityImage") or ""
        has_map = image.lower().endswith((".jpg", ".jpeg", ".png")) and NO_MAP not in image
        if has_map:
            self.map_images[str(campground_id)] = IMAGE_BASE + image.lstrip("/")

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
            attrs.setdefault(norm("Capacity/Size Rating"), capacity_from_type(type_))
            attrs = {k: "" if v is None else str(v) for k, v in attrs.items()}
            mi = u.get("MapInfo") or {}
            x, y = mi.get("ImageCoordinateX"), mi.get("ImageCoordinateY")
            on_map = has_map and isinstance(x, (int, float)) and isinstance(y, (int, float)) and x >= 0 and y >= 0
            sites.append(Campsite(
                provider="ca", campground_id=str(campground_id), campground_name=name,
                campsite_id=str(u["UnitId"]), site=site.strip(), loop="", type=type_.strip(),
                attributes=attrs if self.raw else normalize.attributes(attrs), url=url,
                bookable=bool(u.get("AllowWebBooking", True)),
                photo=f"{IMAGE_BASE}California/ParkImages/Units/{u['UnitId']}.jpg",
                map_x=x if on_map else None, map_y=y if on_map else None,
                availability=_nights(u, stay, max_date) if stay else None))
        return sites

    # ---- catalog ----
    def all_sites(self, log):
        """Every campground's sites from the grid alone (one request each, ~514): names, types and
        Max Vehicle Length; no per-site detail requests. -> {facility_id: [Campsite]}"""
        _, facilities = self._lookups()
        out = {}
        log(f"ca: listing sites in {len(facilities)} campgrounds (one request each)...")
        for n, fid in enumerate(sorted(facilities), 1):
            out[str(fid)] = self.campsites(str(fid), ["Max Vehicle Length"])
            if n % 50 == 0:
                log(f"  {n}/{len(facilities)}")
        return out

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


def _date(text):
    try:
        return datetime.date.fromisoformat(str(text)[:10])
    except ValueError:
        return None


def _nights(unit, stay, max_date):
    """Grid 'Slices' -> {date: standardized status}. A night with no slice is either beyond the booking
    window (Not Yet Released) or not offered (out of season, closed): Unavailable."""
    slices = {_date(k): v for k, v in (unit.get("Slices") or {}).items()}
    out = {}
    for day in stay.nights:
        sl = slices.get(day)
        if sl is None:
            out[day] = av.NOT_YET_RELEASED if max_date and day > max_date else av.UNAVAILABLE
        elif sl.get("IsWalkin"):
            out[day] = av.WALK_IN
        elif sl.get("IsFree"):
            out[day] = av.AVAILABLE
        elif sl.get("IsBlocked"):
            out[day] = av.UNAVAILABLE
        elif sl.get("ReservationId"):
            out[day] = av.RESERVED
        else:
            out[day] = av.UNAVAILABLE
    return out


class _Mock:
    def __init__(self, fixtures, state):
        self.fixtures = fixtures
        self.state = state

    def _json(self, *parts):
        path = self.fixtures.joinpath(*parts)
        return json.loads(path.read_text()) if path.exists() else None

    @staticmethod
    def _with_slices(grid, start, end):
        """Deterministic nights for the requested dates, inside a 180-day booking window:
        a third of sites booked solid, the rest mostly free, every 5th site walk-in only."""
        first, last = _date(start), _date(end)
        max_date = datetime.date.today() + datetime.timedelta(days=180)
        grid = {**grid, "StartDate": start, "EndDate": end, "MaxDate": max_date.isoformat()}
        units = {}
        for n, (k, u) in enumerate(grid["Facility"]["Units"].items()):
            slices = {}
            day = first
            while first and last and day <= last and day <= max_date:
                taken = u["UnitId"] % 3 == 0 or (u["UnitId"] + day.toordinal()) % 11 == 0
                slices[f"{day.isoformat()}T00:00:00"] = {
                    "Date": day.isoformat(), "IsFree": not taken and n % 5 != 4, "IsBlocked": False,
                    "IsWalkin": n % 5 == 4, "ReservationId": 1000 + n if taken and n % 5 != 4 else None,
                    "MinStay": 1}
                day += datetime.timedelta(days=1)
            units[k] = {**u, "Slices": slices}
        grid["Facility"] = {**grid["Facility"], "Units": units}
        return grid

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
            body = body or {}
            fid = str(body.get("FacilityId", ""))
            start, end = body.get("StartDate", ""), body.get("EndDate", "")
            captured = self._json("availability", f"{fid}_{start}_{end}.json") if fid.isdigit() else None
            if captured:
                return 200, captured
            grid = self._json("grid", f"{fid}.json") if fid.isdigit() else None
            if not grid:
                return 200, self._json("grid_invalid.json")
            return 200, self._with_slices(grid, start, end)
        if parts[:2] == ["search", "details"] and len(parts) >= 3:
            detail = self._json("details", f"{parts[2]}.json") if parts[2].isdigit() else None
            return (200, detail) if detail else (200, {"Message": "Unit not found", "Unit": None})
        return None
