"""ReserveCalifornia provider specifics."""
import datetime
import unittest

from campinfo.http import Client
from campinfo.mock_server import MockServer
from campinfo.providers import reservecal


class TestReserveCal(unittest.TestCase):
    def setUp(self):
        self.mock = MockServer().__enter__()
        self.client = Client(delay=0)
        self.rc = reservecal.ReserveCal(self.client, self.mock.url)

    def tearDown(self):
        self.mock.__exit__(None, None, None)

    def requests(self, kind):
        return [r for r in self.mock.state.requests if kind in r]

    def test_api_url_comes_from_config(self):
        self.rc.campsites("797", ["Max Vehicle Length"])
        self.assertEqual(self.mock.state.requests[0], "GET /config.json")
        self.assertTrue(all(r.split()[1].startswith("/rdr/") for r in self.mock.state.requests[1:]))

    def test_length_only_needs_no_detail_requests(self):
        sites = self.rc.campsites("797", ["Max Vehicle Length"])
        self.assertEqual(len(sites), 31)
        self.assertEqual({s.get("Max Vehicle Length") for s in sites}, {"40"})
        self.assertEqual(self.requests("search/details"), [])
        self.assertEqual(self.client.request_count, 4)  # config, grid, places, facilities

    def test_other_attributes_fetch_details_once_per_site(self):
        sites = self.rc.campsites("797", ["Max Vehicle Length", "Driveway Entry"])
        self.assertEqual(len(self.requests("search/details")), 31)
        # Bidwell Canyon reports "Back In" x13, "Unknown" x17, "Not Applicable" x1
        self.assertEqual({s.get("Driveway Entry") for s in sites}, {"Back-In", "N/A"})

    def test_lookups_cached_across_campgrounds(self):
        for cg in ("797", "453", "1119"):
            self.rc.campsites(cg, ["Max Vehicle Length"])
        self.assertEqual(len(self.requests("GET /config.json")), 1)
        self.assertEqual(len(self.requests("fd/places")), 1)
        self.assertEqual(len(self.requests("fd/facilities")), 1)
        self.assertEqual(len(self.requests("search/grid")), 3)

    def test_shared_names_and_standard_values(self):
        s = {x.site: x for x in self.rc.campsites("797", ["Driveway Grade"])}["GF01"]
        self.assertEqual(s.campground_name, "Lake Oroville SRA - Bidwell Canyon (sites 1-39)")
        self.assertEqual(s.type, "Hook Up (E/W/S) Campsite")
        self.assertEqual(s.get("Max Vehicle Length"), "40")
        self.assertEqual(s.get("Site Length"), "40")              # from "Site Length(Camp Space/Unit Max Length)"
        self.assertEqual(s.get("Driveway Entry"), "Back-In")      # from PullInTypeName "Back In"
        self.assertEqual(s.get("Electricity Hookup"), "50")       # "50 amps"
        self.assertEqual(s.get("Sewer Hookup"), "Yes")
        self.assertEqual(s.get("Max Num of Vehicles"), "2")       # NightlyUnit.MaxVehicles
        self.assertEqual(s.get("Driveway Surface"), "Paved")
        self.assertEqual(s.get("Hook Up Type"), "(E,W,S)")        # native names still work
        self.assertEqual(s.get("Driveway Length"), "")            # not reported, not faked
        self.assertEqual(s.get("Equipment: Trailer"), "")
        self.assertTrue(s.url.endswith("/park/662/797"))

    def test_raw_keeps_original_spelling(self):
        raw = reservecal.ReserveCal(self.client, self.mock.url, raw=True)
        s = {x.site: x for x in raw.campsites("797", ["Driveway Entry"])}["GF01"]
        self.assertEqual(s.get("Driveway Entry"), "Back In")
        self.assertEqual(s.get("Electricity Hookup"), "50 amps")

    def test_non_web_bookable_units_flagged(self):
        sites = self.rc.campsites("453", ["Max Vehicle Length"])
        self.assertEqual(sum(not s.bookable for s in sites), 2)

    def test_capacity_from_type(self):
        cases = {"Premium Double Hook Up (E/W/S) Campsite": "Double", "Group Tent Campsite": "Group",
                 "Mini-Group Campsite": "Group", "Equestrian Group Primitive Campsite": "Group",
                 "Campsite": "", "Tent Campsite": "", "Hook Up (E/W/S) Campsite": "", "Doubletree Campsite": ""}
        for site_type, want in cases.items():
            self.assertEqual(reservecal.capacity_from_type(site_type), want, site_type)

    def test_capacity_needs_no_detail_requests(self):
        sites = self.rc.campsites("797", ["Capacity/Size Rating", "Max Vehicle Length"])
        self.assertEqual(self.requests("search/details"), [])
        self.assertEqual({s.get("Capacity/Size Rating") for s in sites}, {""})  # "Hook Up (E/W/S) Campsite"

    def test_query_date_is_next_mid_summer(self):
        self.assertEqual(reservecal.query_date(datetime.date(2026, 11, 29)), datetime.date(2027, 7, 15))
        self.assertEqual(reservecal.query_date(datetime.date(2027, 3, 1)), datetime.date(2027, 7, 15))
        self.assertEqual(reservecal.query_date(datetime.date(2027, 7, 15)), datetime.date(2027, 7, 15))

    def test_catalog_names_and_coordinates(self):
        data = self.rc.catalog(lambda m: None)
        self.assertEqual(len(data.campgrounds), 514)
        bidwell = next(c for c in data.campgrounds if c["id"] == "797")
        self.assertEqual(bidwell["name"], "Lake Oroville SRA - Bidwell Canyon (sites 1-39)")
        self.assertEqual(bidwell["state"], "CA")
        self.assertIsNone(bidwell["sites"])
        self.assertAlmostEqual(bidwell["lat"], 39.53, places=1)
