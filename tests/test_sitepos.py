import json
import tempfile
import unittest
from pathlib import Path

from campinfo import sitepos
from campinfo.model import Campsite


def site(name, lat=None, lon=None, cid=None, bookable=True):
    s = Campsite("us", "1", "CG", cid or f"id-{name}", name, "", "STANDARD NONELECTRIC", bookable=bookable)
    s.lat, s.lon = lat, lon
    return s


class SiteKey(unittest.TestCase):
    def test_keys(self):
        self.assertEqual(sitepos.site_key("014"), ("", 14))
        self.assertEqual(sitepos.site_key("A-12"), ("A", 12))
        self.assertEqual(sitepos.site_key("T101"), ("T", 101))
        self.assertEqual(sitepos.site_key("Site: 7"), ("", 7))
        self.assertIsNone(sitepos.site_key("14A"))
        self.assertIsNone(sitepos.site_key("GROUP"))


class Fill(unittest.TestCase):
    def test_midpoint_between_numbered_neighbours(self):
        sites = [site("013", 40.0, -120.0), site("014"), site("015", 40.0004, -120.0)]  # 44 m apart
        report = sitepos.fill({"1": sites}, manual={})
        s = sites[1]
        self.assertEqual(s.pos, "est")
        self.assertAlmostEqual(s.lat, 40.0002)
        self.assertEqual(report["1"], {"missing": 1, "manual": 0, "est": 1, "left": 0})

    def test_needs_both_neighbours_close_and_same_prefix(self):
        far = [site("1", 40.0, -120.0), site("2"), site("3", 40.01, -120.0)]  # ~1 km: different loops
        prefix = [site("A1", 40.0, -120.0), site("B2"), site("A3", 40.0004, -120.0)]
        one = [site("1", 40.0, -120.0), site("2")]
        for sites in (far, prefix, one):
            sitepos.fill({"1": sites}, manual={})
            self.assertIsNone(sites[1].lat, [s.site for s in sites])

    def test_estimates_do_not_chain(self):
        sites = [site("1", 40.0, -120.0), site("2"), site("3"), site("4", 40.0006, -120.0)]
        sitepos.fill({"1": sites}, manual={})
        self.assertIsNone(sites[1].lat)
        self.assertIsNone(sites[2].lat)

    def test_manual_first_and_used_as_neighbour(self):
        manual = {"id-2": {"campground": "1", "site": "2", "lat": 40.0002, "lon": -120.0}}
        sites = [site("1", 40.0, -120.0), site("2"), site("3"), site("4", 40.0006, -120.0)]
        report = sitepos.fill({"1": sites}, manual=manual)
        self.assertEqual((sites[1].pos, sites[1].lat), ("manual", 40.0002))
        self.assertEqual(sites[2].pos, "est")  # between hand-placed 2 and official 4
        self.assertEqual(report["1"], {"missing": 2, "manual": 1, "est": 1, "left": 0})

    def test_never_overrides_official_or_mismatched_names(self):
        manual = {"id-1": {"campground": "1", "site": "1", "lat": 1.0, "lon": 1.0},
                  "id-2": {"campground": "1", "site": "renamed", "lat": 1.0, "lon": 1.0}}
        sites = [site("1", 40.0, -120.0), site("2")]
        sitepos.fill({"1": sites}, manual=manual)
        self.assertEqual((sites[0].lat, sites[0].pos), (40.0, ""))
        self.assertIsNone(sites[1].lat)

    def test_non_bookable_placed_but_not_counted(self):
        # a host site (Fallen Leaf 069) still gets a position, so the map can grey it out; the counts are bookable only
        sites = [site("1", 40.0, -120.0), site("2", bookable=False), site("3", 40.0004, -120.0)]
        self.assertEqual(sitepos.fill({"1": sites}, manual={}), {})
        self.assertEqual((round(sites[1].lat, 6), sites[1].pos), (40.0002, "est"))

    def test_save_and_load_round_trip(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pos.json"
            entries = {"9": {"campground": "2", "site": "9", "lat": 1.5, "lon": 2.5},
                       "3": {"campground": "1", "site": "3", "lat": 1.0, "lon": 2.0}}
            sitepos.save_manual(entries, p)
            self.assertEqual(list(json.loads(p.read_text())["sites"]), ["3", "9"])  # by campground
            self.assertEqual(sitepos.load_manual(p), entries)
            self.assertEqual(sitepos.load_manual(Path(d) / "absent.json"), {})

    def test_repo_fallback_file_is_valid(self):
        for cid, e in sitepos.load_manual().items():
            self.assertTrue({"campground", "site", "lat", "lon"} <= set(e), cid)
            self.assertTrue(-90 <= e["lat"] <= 90 and -180 <= e["lon"] <= 180, cid)


if __name__ == "__main__":
    unittest.main()
