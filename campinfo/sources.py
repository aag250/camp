"""The two remote data sources, normalized to Campsite objects.

Observed behaviour (Nov 2026), mirrored by mock_server.py:
  JSON API  GET /api/search/campsites?fq=asset_id:<id>&size=N&start=M  (no key; unknown id -> 200, total 0)
  RIDB      GET /api/v1/facilities/<id>/campsites?limit=N&offset=M     (apikey header; 401 without;
                                                                       unknown id -> 200, TOTAL_COUNT 0)
            GET /api/v1/facilities/<id>                                (unknown id -> 200, FacilityName "")
"""
from .model import Campsite, fmt_number, norm

JSON_API_BASE = "https://www.recreation.gov"
RIDB_BASE = "https://ridb.recreation.gov"
PAGE_SIZE = 200  # both APIs accept large pages; keeps request count low for big campgrounds


class SourceError(Exception):
    pass


class JsonApiSource:
    name = "json"

    def __init__(self, client, base=JSON_API_BASE):
        self.client = client
        self.base = base.rstrip("/")

    def campsites(self, campground_id):
        sites, start = [], 0
        while True:
            data = self.client.get_json(f"{self.base}/api/search/campsites",
                                        {"fq": f"asset_id:{campground_id}", "size": PAGE_SIZE, "start": start})
            page = data.get("campsites") or []
            sites.extend(page)
            start += len(page)
            if not page or start >= int(data.get("total", 0)):
                break
        return [self._convert(campground_id, s) for s in sites]

    @staticmethod
    def _convert(campground_id, s):
        return Campsite(
            campground_id=campground_id,
            campground_name=s.get("parent_asset_name") or s.get("asset_name") or "",
            campsite_id=str(s.get("campsite_id", "")),
            site=s.get("name", ""),
            loop=(s.get("loop") or "").strip(),
            type=s.get("type", ""),
            attributes={norm(a["attribute_name"]): a.get("attribute_value", "")
                        for a in s.get("attributes") or []},
            equipment={norm(e["equipment_name"]): fmt_number(e.get("max_length"))
                       for e in s.get("permitted_equipment") or []},
        )


class RidbSource:
    name = "ridb"

    def __init__(self, client, api_key, base=RIDB_BASE):
        if not api_key:
            raise SourceError("RIDB needs an API key: set RIDB_API_KEY, use --api-key, or create .ridb_api_key")
        self.client = client
        self.base = base.rstrip("/")
        self.headers = {"apikey": api_key}

    def campsites(self, campground_id):
        facility = self.client.get_json(f"{self.base}/api/v1/facilities/{campground_id}", headers=self.headers)
        name = facility.get("FacilityName", "")
        sites, offset = [], 0
        while True:
            data = self.client.get_json(f"{self.base}/api/v1/facilities/{campground_id}/campsites",
                                        {"limit": PAGE_SIZE, "offset": offset}, headers=self.headers)
            page = data.get("RECDATA") or []
            sites.extend(page)
            offset += len(page)
            total = int(data.get("METADATA", {}).get("RESULTS", {}).get("TOTAL_COUNT", 0))
            if not page or offset >= total:
                break
        return [self._convert(campground_id, name, s) for s in sites]

    @staticmethod
    def _convert(campground_id, name, s):
        return Campsite(
            campground_id=campground_id,
            campground_name=name,
            campsite_id=str(s.get("CampsiteID", "")),
            site=s.get("CampsiteName", ""),
            loop=(s.get("Loop") or "").strip(),
            type=s.get("CampsiteType", ""),
            attributes={norm(a["AttributeName"]): a.get("AttributeValue", "")
                        for a in s.get("ATTRIBUTES") or []},
            equipment={norm(e["EquipmentName"]): fmt_number(e.get("MaxLength"))
                       for e in s.get("PERMITTEDEQUIPMENT") or []},
        )
