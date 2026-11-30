"""ZIP code lookup and straight-line distance."""
import csv
import gzip
import math
import re
from functools import lru_cache
from pathlib import Path

ZIP_FILE = Path(__file__).resolve().parent / "data" / "zip_centroids.csv.gz"
EARTH_RADIUS_MILES = 3958.8


@lru_cache(maxsize=1)
def _zips():
    with gzip.open(ZIP_FILE, "rt", encoding="utf-8", newline="") as f:
        return {r["zip"]: (float(r["lat"]), float(r["lon"])) for r in csv.DictReader(f)}


def parse_origin(text):
    """'93720', '93720-1234' or 'lat,lon' -> ((lat, lon), label)."""
    text = text.strip()
    m = re.fullmatch(r"(\d{5})(?:-\d{4})?", text)
    if m:
        z = m.group(1)
        if z not in _zips():
            raise ValueError(f"ZIP {z} not found (PO-box-only ZIPs have no location); try 'lat,lon' instead")
        return _zips()[z], f"ZIP {z}"
    m = re.fullmatch(r"(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)", text)
    if m:
        lat, lon = float(m.group(1)), float(m.group(2))
        if not (-90 <= lat <= 90 and -180 <= lon <= 180):
            raise ValueError(f"coordinates out of range: {text}")
        return (lat, lon), f"{lat:g},{lon:g}"
    raise ValueError(f"--near must be a 5-digit ZIP or 'lat,lon', got {text!r}")


def miles(a, b):
    """Great-circle distance between (lat, lon) points."""
    lat1, lon1, lat2, lon2 = map(math.radians, (*a, *b))
    h = math.sin((lat2 - lat1) / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin((lon2 - lon1) / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * math.asin(math.sqrt(h))
