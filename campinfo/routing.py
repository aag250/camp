"""Driving distance from one origin to many campgrounds, via an OSRM "table" service.

Default server: the public OSRM demo at router.project-osrm.org (run by FOSSGIS, no key). Its policy asks
for light use and an identifying User-Agent, so requests go through the polite Client and results are
cached on disk. --router-url points at any other OSRM server (e.g. one you run yourself).

Privacy: the origin (your ZIP's center or the lat,lon you give) is sent to the routing server.

Observed (Nov 2026): GET /table/v1/driving/<lon,lat;lon,lat;...>?sources=0&annotations=distance,duration
  -> {"code": "Ok", "distances": [[0, m, ...]], "durations": [[0, s, ...]],
      "destinations": [{"location": [lon, lat], "distance": <m from the given point to the nearest road>}, ...]}
  Unroutable destinations come back as null. The demo server allows about 100 locations per request.
"""
import json
from dataclasses import dataclass
from pathlib import Path

from . import geo

OSRM_DEMO = "https://router.project-osrm.org"
BATCH = 99                 # destinations per request (+1 origin = 100 locations)
METERS_PER_MILE = 1609.344
FAR_FROM_ROAD_MILES = 3.0  # campground point this far from any road: route is approximate


@dataclass
class Drive:
    miles: float
    minutes: float
    snap_miles: float      # distance from the campground's coordinates to the road the route ends on

    @property
    def approximate(self):
        return self.snap_miles > FAR_FROM_ROAD_MILES


def _key(point):
    return f"{point[0]:.4f},{point[1]:.4f}"


class Cache:
    """{origin key: {destination key: [miles, minutes, snap_miles] | null}} in a JSON file."""

    def __init__(self, path):
        self.path = Path(path) if path else None
        self.data = {}
        if self.path and self.path.exists():
            self.data = json.loads(self.path.read_text())

    def get(self, origin, dest):
        return self.data.get(_key(origin), {}).get(_key(dest), ...)

    def put(self, origin, dest, value):
        self.data.setdefault(_key(origin), {})[_key(dest)] = value

    def save(self):
        if self.path:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(self.data))


class OsrmRouter:
    def __init__(self, client, base_url=OSRM_DEMO, cache_path=None, log=lambda m: None):
        self.client = client
        self.base = base_url.rstrip("/")
        self.cache = Cache(cache_path)
        self.log = log

    def drives(self, origin, dests):
        """origin (lat, lon), dests [(lat, lon)] -> [Drive | None] in the same order (None = no route)."""
        points = {_key(d): d for d in dests}  # campgrounds sharing a point (one per CA park) route once
        todo = sorted(d for d in points.values() if self.cache.get(origin, d) is ...)
        if todo:
            batches = (len(todo) + BATCH - 1) // BATCH
            self.log(f"driving distances: {len(todo)} locations, {batches} request(s) to {self.base}"
                     f" ({len(points) - len(todo)} cached)")
        for i in range(0, len(todo), BATCH):
            batch = todo[i:i + BATCH]
            coords = ";".join(f"{lon:.5f},{lat:.5f}" for lat, lon in [origin, *batch])
            data = self.client.get_json(f"{self.base}/table/v1/driving/{coords}",
                                        {"sources": "0", "annotations": "distance,duration"})
            if data.get("code") != "Ok":
                raise ValueError(f"routing failed: {data.get('code')}: {data.get('message', '')}")
            dist, dur, snaps = data["distances"][0][1:], data["durations"][0][1:], data["destinations"][1:]
            for d, m, s, snap in zip(batch, dist, dur, snaps):
                value = None if m is None or s is None else \
                    [round(m / METERS_PER_MILE, 1), round(s / 60, 1), round(snap.get("distance", 0) / METERS_PER_MILE, 2)]
                self.cache.put(origin, d, value)
            self.cache.save()
        out = []
        for d in dests:
            v = self.cache.get(origin, d)
            out.append(Drive(*v) if v else None)
        return out


def fmt_duration(minutes):
    h, m = divmod(int(round(minutes)), 60)
    return f"{h}h{m:02d}" if h else f"{m}m"


class MockRoutes:
    """Mock OSRM for --local and tests: road distance = 1.3 x straight line at 45 mph. Points with
    latitude above 60 (Alaska here) have no route, to exercise the null path."""

    def __init__(self, fixtures, state):
        self.state = state

    def handle(self, method, path, query, body, headers):
        prefix = "/table/v1/driving/"
        if not path.startswith(prefix):
            return None
        try:
            pts = [tuple(map(float, p.split(",")))[::-1] for p in path[len(prefix):].split(";")]  # -> (lat, lon)
        except ValueError:
            return 400, {"code": "InvalidUrl", "message": "URL string malformed"}
        if len(pts) > 100:
            return 400, {"code": "TooBig", "message": "Too many table coordinates"}
        origin = pts[0]
        dist, dur = [0.0], [0.0]
        for p in pts[1:]:
            if p[0] > 60:
                dist.append(None)
                dur.append(None)
            else:
                meters = geo.miles(origin, p) * 1.3 * METERS_PER_MILE
                dist.append(meters)
                dur.append(meters / METERS_PER_MILE / 45 * 3600)
        dests = [{"location": [p[1], p[0]], "distance": 10.0} for p in pts]
        return 200, {"code": "Ok", "distances": [dist], "durations": [dur], "destinations": dests,
                     "sources": [dests[0]]}
