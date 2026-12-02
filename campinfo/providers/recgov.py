"""recreation.gov ("us"): web JSON API or official RIDB API for sites, RIDB bulk export for the catalog.

Observed behaviour (Nov 2026), mirrored by the mock below:
  JSON API  GET /api/search/campsites?fq=asset_id:<id>&size=N&start=M  (no key; unknown id -> 200, total 0)
  RIDB      GET /api/v1/facilities/<id>/campsites?limit=N&offset=M     (apikey header; 401 without;
                                                                       unknown id -> 200, TOTAL_COUNT 0)
            GET /api/v1/facilities/<id>                                (unknown id -> 200, FacilityName "")
  Export    GET /downloads/RIDBFullExport_V1_CSV.zip                   (~250 MB, no key)
"""
import collections
import csv
import datetime
import io
import json
import math
import re
import tempfile
import zipfile
from pathlib import Path

from .. import availability, normalize
from ..model import Campsite, fmt_number, norm
from . import CatalogData, Provider, ProviderError

JSON_API_BASE = "https://www.recreation.gov"
RIDB_BASE = "https://ridb.recreation.gov"
EXPORT_PATH = "/downloads/RIDBFullExport_V1_CSV.zip"
PHOTO_BASE = "https://cdn.recreation.gov/"  # campsite photos; the web app loads them from visitors' browsers
PAGE_SIZE = 200
# Returned by the JSON API but absent from RIDB (seen Nov 2026).
JSON_API_ONLY = ["Map X Coordinate", "Map Y Coordinate"]
STATE_CODES = {
    "ALABAMA": "AL", "ALASKA": "AK", "ARIZONA": "AZ", "ARKANSAS": "AR", "CALIFORNIA": "CA", "COLORADO": "CO",
    "CONNECTICUT": "CT", "DELAWARE": "DE", "DISTRICT OF COLUMBIA": "DC", "FLORIDA": "FL", "GEORGIA": "GA",
    "HAWAII": "HI", "IDAHO": "ID", "ILLINOIS": "IL", "INDIANA": "IN", "IOWA": "IA", "KANSAS": "KS",
    "KENTUCKY": "KY", "LOUISIANA": "LA", "MAINE": "ME", "MARYLAND": "MD", "MASSACHUSETTS": "MA",
    "MICHIGAN": "MI", "MINNESOTA": "MN", "MISSISSIPPI": "MS", "MISSOURI": "MO", "MONTANA": "MT",
    "NEBRASKA": "NE", "NEVADA": "NV", "NEW HAMPSHIRE": "NH", "NEW JERSEY": "NJ", "NEW MEXICO": "NM",
    "NEW YORK": "NY", "NORTH CAROLINA": "NC", "NORTH DAKOTA": "ND", "OHIO": "OH", "OKLAHOMA": "OK",
    "OREGON": "OR", "PENNSYLVANIA": "PA", "RHODE ISLAND": "RI", "SOUTH CAROLINA": "SC", "SOUTH DAKOTA": "SD",
    "TENNESSEE": "TN", "TEXAS": "TX", "UTAH": "UT", "VERMONT": "VT", "VIRGINIA": "VA", "WASHINGTON": "WA",
    "WEST VIRGINIA": "WV", "WISCONSIN": "WI", "WYOMING": "WY", "PUERTO RICO": "PR", "GUAM": "GU",
    "VIRGIN ISLANDS": "VI", "AMERICAN SAMOA": "AS",
}


def state_code(value):
    value = " ".join(value.split()).upper()
    return STATE_CODES.get(value, value)


# Camp host sites the public can't book. Most are typed MANAGEMENT; some are ordinary types marked only by their loop
# or name: loop "HOST" (Fallen Leaf 069), "012 Host", "Camp host 2", "16 (Camphost Site)", "Host Site 15".
# Only "host": ranger / staff / admin names are mostly rentable historic cabins (e.g. "Red Feather Ranger Cabin").
HOST_SITE = re.compile(r"\b(?:CAMP\s*)?HOSTS?\b", re.I)


def is_bookable(type_, site, loop):
    return (type_ or "").upper() != "MANAGEMENT" and not HOST_SITE.search(f"{site or ''} {loop or ''}")


def _site(cg_id, cg_name, campsite_id, site, loop, type_, attrs, equip, raw):
    attributes = {norm(n): v for n, v in attrs}
    return Campsite(
        provider="us", campground_id=cg_id, campground_name=cg_name, campsite_id=str(campsite_id),
        site=site, loop=(loop or "").strip(), type=type_ or "",
        attributes=attributes if raw else normalize.attributes(attributes),
        equipment={norm(n): fmt_number(v) for n, v in equip},
        url=f"https://www.recreation.gov/camping/campsites/{campsite_id}",
        bookable=is_bookable(type_, site, loop),
    )


class RecGov(Provider):
    prefix = "us"
    label = "recreation.gov"

    def __init__(self, client, base_url=None, backend="json", api_key=None, export_zip=None, raw=False, **kw):
        super().__init__(client, base_url, **kw)
        self.backend = backend
        self.raw = raw
        self.export_zip = export_zip
        self.json_base = (base_url or JSON_API_BASE).rstrip("/")
        self.ridb_base = (base_url or RIDB_BASE).rstrip("/")
        if backend == "ridb" and not api_key:
            raise ProviderError("RIDB needs an API key: set RIDB_API_KEY, use --api-key, or create .ridb_api_key")
        self.headers = {"apikey": api_key} if api_key else {}

    # ---- sites ----
    def campsites(self, campground_id, wanted=(), stay=None):
        sites = self._ridb(campground_id) if self.backend == "ridb" else self._json(campground_id)
        if stay and sites:
            nights = self.availability(campground_id, stay)
            for s in sites:
                s.availability = nights.get(s.campsite_id, {})
        return sites

    def availability(self, campground_id, stay):
        """{campsite_id: {date: status}} for the stay's nights: one request per calendar month touched.
        Always the web JSON API (RIDB has no availability), whichever backend lists the sites."""
        wanted = set(stay.nights)
        out = {}
        for first in stay.months():
            data = self.client.get_json(
                f"{self.json_base}/api/camps/availability/campground/{campground_id}/month",
                {"start_date": f"{first.isoformat()}T00:00:00.000Z"})
            for cid, site in (data.get("campsites") or {}).items():
                for stamp, code in (site.get("availabilities") or {}).items():
                    day = datetime.date.fromisoformat(stamp[:10])
                    if day in wanted:
                        out.setdefault(str(cid), {})[day] = availability.recgov_status(code)
        return out

    def _json(self, cg):
        sites, start = [], 0
        while True:
            data = self.client.get_json(f"{self.json_base}/api/search/campsites",
                                        {"fq": f"asset_id:{cg}", "size": PAGE_SIZE, "start": start})
            page = data.get("campsites") or []
            sites.extend(page)
            start += len(page)
            if not page or start >= int(data.get("total", 0)):
                break
        return [_site(cg, s.get("parent_asset_name") or s.get("asset_name") or "", s.get("campsite_id", ""),
                      s.get("name", ""), s.get("loop"), s.get("type"),
                      [(a["attribute_name"], a.get("attribute_value", "")) for a in s.get("attributes") or []],
                      [(e["equipment_name"], e.get("max_length")) for e in s.get("permitted_equipment") or []],
                      self.raw)
                for s in sites]

    def _ridb(self, cg):
        facility = self.client.get_json(f"{self.ridb_base}/api/v1/facilities/{cg}", headers=self.headers)
        name = facility.get("FacilityName", "")
        sites, offset = [], 0
        while True:
            data = self.client.get_json(f"{self.ridb_base}/api/v1/facilities/{cg}/campsites",
                                        {"limit": PAGE_SIZE, "offset": offset}, headers=self.headers)
            page = data.get("RECDATA") or []
            sites.extend(page)
            offset += len(page)
            total = int(data.get("METADATA", {}).get("RESULTS", {}).get("TOTAL_COUNT", 0))
            if not page or offset >= total:
                break
        return [_site(cg, name, s.get("CampsiteID", ""), s.get("CampsiteName", ""), s.get("Loop"),
                      s.get("CampsiteType"),
                      [(a["AttributeName"], a.get("AttributeValue", "")) for a in s.get("ATTRIBUTES") or []],
                      [(e["EquipmentName"], e.get("MaxLength")) for e in s.get("PERMITTEDEQUIPMENT") or []],
                      self.raw)
                for s in sites]

    # ---- catalog ----
    def catalog(self, log):
        if self.export_zip:
            return catalog_from_export(self.export_zip)
        url = self.ridb_base + EXPORT_PATH
        with tempfile.TemporaryDirectory() as tmp:
            dest = Path(tmp) / "export.zip"
            log(f"downloading {url} (about 250 MB unless --local)...")
            self.client.download(url, dest)
            return catalog_from_export(dest)

    @staticmethod
    def mock(fixtures, state):
        return _Mock(Path(fixtures) / "recgov", state)


def _rows(z, table):
    with z.open(f"{table}_API_v1.csv") as f:
        yield from csv.DictReader(io.TextIOWrapper(f, encoding="utf-8-sig", newline=""))


def _coord(value):
    """RIDB uses 0 (or blank) for unknown coordinates."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if f != 0 and math.isfinite(f) else None


# Lengths that say what fits on a site; --min-length uses the largest one a site reports.
FIT_ATTRIBUTES = ["Max Vehicle Length", "Driveway Length", "Site Length"]
FIT_EQUIPMENT = ["Trailer", "RV", "Fifth Wheel"]


def _fit(fit, site, feet):
    """Keep the largest positive whole-feet length per site (0 = tent / walk-in, not a 0 ft pad)."""
    try:
        value = int(float(feet))
    except (TypeError, ValueError):
        return
    if value > 0 and value > fit.get(site, 0):
        fit[site] = value


def catalog_from_export(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        attrs = collections.Counter(r["AttributeName"] for r in _rows(z, "CampsiteAttributes"))
        attrs.update(JSON_API_ONLY)
        equip = collections.Counter(r["EquipmentName"] for r in _rows(z, "PermittedEquipment"))
        facilities = {r["FacilityID"]: r for r in _rows(z, "Facilities")
                      if r["FacilityTypeDescription"] == "Campground"}
        states = {r["FacilityID"]: state_code(r["AddressStateCode"]) for r in _rows(z, "FacilityAddresses")
                  if r["FacilityID"] in facilities and r["AddressStateCode"].strip()}
        # bookable sites only: MANAGEMENT (camp host / staff) sites would let a staff-only campground look usable
        site_fac = {r["CampsiteID"]: r["FacilityID"] for r in _rows(z, "Campsites")
                    if r["FacilityID"] in facilities and r["CampsiteType"].upper() != "MANAGEMENT"}
        counts = collections.Counter(site_fac.values())
        # Permissive fit length per site: the largest of every length that says what can park there
        fit = {}
        fit_attrs = {norm(a) for a in FIT_ATTRIBUTES}
        for r in _rows(z, "CampsiteAttributes"):
            if r["EntityID"] in site_fac and norm(r["AttributeName"]) in fit_attrs:
                _fit(fit, r["EntityID"], normalize.value(r["AttributeName"], r["AttributeValue"]))
        fit_equipment = {norm(e) for e in FIT_EQUIPMENT}
        for r in _rows(z, "PermittedEquipment"):
            if r["CampsiteID"] in site_fac and norm(r["EquipmentName"]) in fit_equipment:
                _fit(fit, r["CampsiteID"], fmt_number(r["MaxLength"]))
        lengths = collections.defaultdict(collections.Counter)  # facility -> {fit length: sites}
        for site, feet in fit.items():
            lengths[site_fac[site]][feet] += 1
    campgrounds = [{"id": fid, "name": f["FacilityName"].strip(), "state": states.get(fid, ""),
                    "lat": _coord(f["FacilityLatitude"]), "lon": _coord(f["FacilityLongitude"]),
                    "sites": counts.get(fid, 0), "lengths": dict(lengths.get(fid, {}))}
                   for fid, f in facilities.items()]
    return CatalogData(campgrounds, attrs, equip)


def sites_from_export(zip_path, attributes):
    """Every site of every campground, straight from the bulk export (no API requests); non-bookable
    (MANAGEMENT or camp host) ones have bookable=False, except old records duplicating a bookable site's name.
    -> {facility_id: [Campsite]} with the requested attributes, standardized, plus permitted equipment."""
    wanted = {norm(a) for a in attributes}
    with zipfile.ZipFile(zip_path) as z:
        names = {r["FacilityID"]: r["FacilityName"].strip() for r in _rows(z, "Facilities")
                 if r["FacilityTypeDescription"] == "Campground"}
        sites = {}
        # recreation.gov sometimes re-creates a site under a new id with no position and turns the old record
        # into a MANAGEMENT one that keeps it (e.g. Shirttail Creek 002). Positions by (campground, site name)
        # from every record, to fill those gaps; only used when they agree on one point.
        known = collections.defaultdict(set)
        for r in _rows(z, "Campsites"):
            lat, lon = _coord(r.get("CampsiteLatitude")), _coord(r.get("CampsiteLongitude"))
            if r["FacilityID"] in names and lat is not None and lon is not None:
                known[(r["FacilityID"], r["CampsiteName"].strip())].add((lat, lon))
            if r["FacilityID"] in names:  # MANAGEMENT (staff / host) sites too, as bookable=False: shown on maps
                s = sites[r["CampsiteID"]] = _site(r["FacilityID"], names[r["FacilityID"]], r["CampsiteID"],
                                                   r["CampsiteName"], r["Loop"], r["CampsiteType"], [], [], raw=True)
                s.lat, s.lon = _coord(r.get("CampsiteLatitude")), _coord(r.get("CampsiteLongitude"))
                if s.lat is None or s.lon is None:
                    s.lat = s.lon = None
        for s in sites.values():
            if s.bookable and s.lat is None and len(same := known.get((s.campground_id, s.site.strip()), ())) == 1:
                s.lat, s.lon = next(iter(same))
        # a non-bookable record named like a bookable site is that site's old record, not another site
        bookable_names = {(s.campground_id, s.site.strip()) for s in sites.values() if s.bookable}
        sites = {k: s for k, s in sites.items() if s.bookable or (s.campground_id, s.site.strip()) not in bookable_names}
        for r in _rows(z, "CampsiteAttributes"):
            s = sites.get(r["EntityID"])
            key = norm(r["AttributeName"])
            if s is not None and key in wanted:
                s.attributes[key] = normalize.value(key, r["AttributeValue"])
        for r in _rows(z, "PermittedEquipment"):
            s = sites.get(r["CampsiteID"])
            if s is not None:
                s.equipment[norm(r["EquipmentName"])] = fmt_number(r["MaxLength"])
        # Photo links (not photos): the site's preview image, else its primary one, else the first listed.
        if "Media_API_v1.csv" in z.namelist():
            rank = {}
            for r in _rows(z, "Media"):
                s = sites.get(r["EntityID"])
                url = r["URL"].strip()
                if s is None or r["EntityType"] != "Campsite" or r["MediaType"] != "Image" or not url.startswith(PHOTO_BASE):
                    continue
                score = 2 if r["IsPreview"] == "true" else 1 if r["IsPrimary"] == "true" else 0
                if score > rank.get(r["EntityID"], -1):
                    rank[r["EntityID"]] = score
                    s.photo = url
    by_facility = collections.defaultdict(list)
    for s in sites.values():
        by_facility[s.campground_id].append(s)
    return dict(by_facility)


def fit_length(site):
    """Permissive fit length of one Campsite (same rule as the catalog's length histograms); 0 if unknown."""
    fit = {}
    for a in FIT_ATTRIBUTES:
        _fit(fit, "s", site.get(a))
    for e in FIT_EQUIPMENT:
        _fit(fit, "s", site.get(f"Equipment: {e}"))
    return fit.get("s", 0)


class _Mock:
    def __init__(self, fixtures, state):
        self.fixtures = fixtures
        self.state = state

    def _month(self, fid, start):
        """A real capture (availability/<id>_<YYYY-MM>.json) if there is one, else a deterministic month
        built from the campground's site list: a third of sites booked solid, the rest mostly free with the
        odd reserved night, every 7th site first-come,
        and nights more than 180 days out not yet released."""
        captured = self.fixtures / "availability" / f"{fid}_{start[:7]}.json"
        if captured.exists():
            return json.loads(captured.read_text())
        sites = (self._load("json_api", fid) or {}).get("campsites", [])
        try:
            first = datetime.date.fromisoformat(start)
        except ValueError:
            return {"campsites": {}, "count": 0}
        horizon = datetime.date.today() + datetime.timedelta(days=180)
        days = []
        d = first
        while d.month == first.month:
            days.append(d)
            d += datetime.timedelta(days=1)
        out = {}
        for n, s in enumerate(sites):
            cid = str(s["campsite_id"])
            avail = {}
            for day in days:
                if day > horizon:
                    code = "NYR"
                elif n % 7 == 6:
                    code = "Not Reservable"
                else:
                    # a third of sites booked solid, the rest with the odd reserved night
                    taken = int(cid) % 3 == 0 or (int(cid) + day.toordinal()) % 11 == 0
                    code = "Reserved" if taken else "Available"
                avail[f"{day.isoformat()}T00:00:00Z"] = code
            out[cid] = {"campsite_id": cid, "site": s.get("name"), "loop": s.get("loop"), "availabilities": avail}
        return {"campsites": out, "count": len(out)}

    def _load(self, kind, fid):
        path = self.fixtures / kind / f"{fid}.json"
        return json.loads(path.read_text()) if fid.isdigit() and path.exists() else None

    def handle(self, method, path, query, body, headers):
        parts = [p for p in path.split("/") if p]
        if path == "/api/search/campsites":
            fq = query.get("fq", "")
            fid = fq.split(":", 1)[1] if fq.startswith("asset_id:") else ""
            sites = (self._load("json_api", fid) or {}).get("campsites", [])
            start, size = int(query.get("start", 0)), int(query.get("size", 10))
            page = sites[start:start + size]
            return 200, {"campsites": page, "fq": [fq], "size": len(page), "spelling_autocorrected": False,
                         "start": str(start), "total": len(sites)}
        if parts[:3] == ["api", "v1", "facilities"] and len(parts) in (4, 5):
            key = headers.get("apikey", "")
            if not key or (self.state.valid_keys is not None and key not in self.state.valid_keys):
                return 401, {"error": "Unauthorized Access"}
            data = self._load("ridb", parts[3])
            if len(parts) == 4:
                return 200, data["facility"] if data else {"FacilityID": "", "FacilityName": "", "Enabled": False}
            if parts[4] == "campsites":
                sites = (data or {}).get("campsites", [])
                offset, limit = int(query.get("offset", 0)), int(query.get("limit", 50))
                page = sites[offset:offset + limit]
                return 200, {"METADATA": {"RESULTS": {"CURRENT_COUNT": len(page), "TOTAL_COUNT": len(sites)},
                                          "SEARCH_PARAMETERS": {"LIMIT": limit, "OFFSET": offset, "QUERY": ""}},
                             "RECDATA": page}
        if parts[:4] == ["api", "camps", "availability", "campground"] and len(parts) == 6 and parts[5] == "month":
            return 200, self._month(parts[4], query.get("start_date", "")[:10])
        if path == EXPORT_PATH:
            return 200, (self.fixtures / "ridb_export.zip").read_bytes(), "application/zip"
        return None
