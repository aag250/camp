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


class IgnoreOfficial(unittest.TestCase):
    """Campgrounds whose recreation.gov positions are wrong (Silver Lake East after its remodel)."""

    def test_official_dropped_hand_placed_used_and_estimated_between(self):
        sites = [site("001", 40.0, -120.0), site("002", 40.1, -120.1), site("003", 40.2, -120.2)]
        fp = sitepos.fingerprint(sites)
        manual = {"id-001": {"campground": "1", "site": "001", "lat": 38.0, "lon": -119.0},
                  "id-003": {"campground": "1", "site": "003", "lat": 38.0004, "lon": -119.0}}
        logs = []
        report = sitepos.fill({"1": sites}, manual=manual, ignored={"1": {"fingerprint": fp}}, log=logs.append)
        self.assertEqual([(x.lat, x.pos) for x in (sites[0], sites[2])], [(38.0, "manual"), (38.0004, "manual")])
        self.assertEqual((round(sites[1].lat, 4), sites[1].pos), (38.0002, "est"))  # from the hand-placed ones only
        self.assertEqual(report["1"], {"missing": 3, "manual": 2, "est": 1, "left": 0})
        self.assertEqual(logs, [])  # same official positions as when it was set aside

    def test_unplaced_sites_have_no_position_and_others_untouched(self):
        cg1 = [site("001", 40.0, -120.0)]
        cg2 = [site("001", 41.0, -121.0)]
        sitepos.fill({"1": cg1, "2": cg2}, manual={}, ignored={"1": {}})
        self.assertIsNone(cg1[0].lat)
        self.assertEqual((cg2[0].lat, cg2[0].pos), (41.0, ""))

    def test_changed_official_positions_are_reported(self):
        sites = [site("001", 40.0, -120.0)]
        old = sitepos.fingerprint([site("001", 39.0, -120.0)])
        logs = []
        sitepos.fill({"1": sites}, manual={}, ignored={"1": {"name": "SILVER LAKE EAST", "since": "2026-12-02",
                                                             "fingerprint": old}}, log=logs.append)
        self.assertEqual(len(logs), 1)
        self.assertIn("SILVER LAKE EAST", logs[0])
        self.assertIn("changed", logs[0])
        self.assertIsNone(sites[0].lat)  # still ignored until someone reviews the entry

    def test_save_keeps_ignore_entries(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "pos.json"
            sitepos.save_manual({}, p, ignored={"232263": {"reason": "remodel"}})
            sitepos.save_manual({"9": {"campground": "2", "site": "9", "lat": 1.0, "lon": 2.0}}, p)  # keeps it
            self.assertEqual(sitepos.load_ignored(p), {"232263": {"reason": "remodel"}})
            self.assertEqual(list(sitepos.load_manual(p)), ["9"])
