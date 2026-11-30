"""Regenerate campinfo/data/zip_centroids.csv.gz from the Census ZCTA gazetteer.

Source (public domain, ~1 MB):
  https://www2.census.gov/geo/docs/maps-data/data/gazetteer/2024_Gazetteer/2024_Gaz_zcta_national.zip
Unzip it into research/census/ and run: python3 tools/build_zip_centroids.py

ZCTAs cover nearly all residential ZIP codes; PO-box-only and single-business ZIPs have no ZCTA.
"""
import csv
import gzip
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "research" / "census" / "2024_Gaz_zcta_national.txt"
DEST = ROOT / "campinfo" / "data" / "zip_centroids.csv.gz"


def main():
    DEST.parent.mkdir(parents=True, exist_ok=True)
    n = 0
    with open(SRC, encoding="utf-8") as src, gzip.open(DEST, "wt", encoding="utf-8", newline="") as out:
        reader = csv.reader(src, delimiter="\t")
        header = [h.strip() for h in next(reader)]
        zi, la, lo = header.index("GEOID"), header.index("INTPTLAT"), header.index("INTPTLONG")
        w = csv.writer(out)
        w.writerow(["zip", "lat", "lon"])
        for row in reader:
            row = [c.strip() for c in row]
            w.writerow([row[zi], f"{float(row[la]):.5f}", f"{float(row[lo]):.5f}"])
            n += 1
    print(f"wrote {DEST} ({n} ZIPs)")


if __name__ == "__main__":
    main()
