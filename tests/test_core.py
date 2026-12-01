"""Provider-neutral pieces: input files, HTTP client, geo, value normalization."""
import unittest

from campinfo import geo, normalize
from campinfo.http import Client, HttpError
from campinfo.mock_server import MockServer
from campinfo.model import parse_campground_ref, read_campground_ids, read_list_file

from .helpers import TmpDirTest


class TestListFiles(TmpDirTest):
    def test_comments_blanks_and_duplicates(self):
        p = self.write("a.txt", "# header\n\nDriveway Length\n  Max Vehicle Length  # note\n# Shade\nDriveway Length\n")
        self.assertEqual(read_list_file(p), ["Driveway Length", "Max Vehicle Length"])

    def test_campground_refs(self):
        p = self.write("c.txt", "232805    # CA  MONO HOT SPRINGS\nus:234039 MANZANITA\nCA:797  # Bidwell\n"
                                "us:232805  # duplicate of the bare id\n")
        self.assertEqual(read_campground_ids(p), [("us", "232805"), ("us", "234039"), ("ca", "797")])

    def test_bad_refs_rejected(self):
        for bad in ["Mono Hot Springs", "zz:123", "ca:abc", "us:"]:
            with self.assertRaises(ValueError, msg=bad):
                parse_campground_ref(bad)


class TestClient(unittest.TestCase):
    def test_delay_between_requests(self):
        now, slept = [0.0], []

        def sleep(s):
            slept.append(s)
            now[0] += s

        with MockServer() as m:
            c = Client(delay=3.0, sleep=sleep, clock=lambda: now[0])
            c.get_json(f"{m.url}/api/search/campsites", {"fq": "asset_id:232805", "size": 1})
            c.post_json(f"{m.url}/rdr/search/grid", {"FacilityId": 797})
            c.get_json(f"{m.url}/rdr/fd/places")
        self.assertEqual(slept, [3.0, 3.0])  # no wait before the first request; GET and POST both paced
        self.assertEqual(c.request_count, 3)

    def test_retries_on_429_then_succeeds(self):
        with MockServer() as m:
            m.state.fail_next = [429, 503]
            c = Client(delay=0, sleep=lambda s: None, log=lambda msg: None)
            data = c.get_json(f"{m.url}/api/search/campsites", {"fq": "asset_id:232805", "size": 500})
        self.assertEqual(data["total"], 23)
        self.assertEqual(c.request_count, 3)

    def test_post_retries_too(self):
        with MockServer() as m:
            m.state.fail_next = [502]
            c = Client(delay=0, sleep=lambda s: None, log=lambda msg: None)
            data = c.post_json(f"{m.url}/rdr/search/grid", {"FacilityId": 797})
        self.assertEqual(len(data["Facility"]["Units"]), 31)

    def test_gives_up_after_retries(self):
        with MockServer() as m:
            m.state.fail_next = [429] * 10
            c = Client(delay=0, retries=2, sleep=lambda s: None, log=lambda msg: None)
            with self.assertRaises(HttpError) as cm:
                c.get_json(f"{m.url}/api/search/campsites", {"fq": "asset_id:232805"})
        self.assertEqual(cm.exception.status, 429)
        self.assertEqual(c.request_count, 3)

    def test_404_not_retried(self):
        with MockServer() as m:
            c = Client(delay=0, sleep=lambda s: None)
            with self.assertRaises(HttpError):
                c.get_json(f"{m.url}/nope")
        self.assertEqual(c.request_count, 1)


class TestGeo(unittest.TestCase):
    def test_zip_and_latlon(self):
        (lat, lon), label = geo.parse_origin("93720")
        self.assertAlmostEqual(lat, 36.86, places=1)
        self.assertAlmostEqual(lon, -119.76, places=1)
        self.assertEqual(label, "ZIP 93720")
        self.assertEqual(geo.parse_origin("93720-1234")[0], (lat, lon))
        self.assertEqual(geo.parse_origin(" 40.5, -121.5 ")[0], (40.5, -121.5))

    def test_bad_origins(self):
        for bad in ["00000", "9372", "Fresno", "91,0", "40,-200"]:
            with self.assertRaises(ValueError, msg=bad):
                geo.parse_origin(bad)

    def test_miles(self):
        self.assertAlmostEqual(geo.miles((33.9425, -118.4081), (40.6398, -73.7789)), 2475, delta=10)  # LAX-JFK
        self.assertEqual(geo.miles((40, -120), (40, -120)), 0)


class TestNormalize(unittest.TestCase):
    CASES = [
        # spellings seen on recreation.gov
        ("Driveway Entry", "Back-in", "Back-In"), ("Driveway Entry", "Pull-Thru", "Pull-Through"),
        ("Driveway Entry", "BACK-IN", "Back-In"), ("Driveway Length", "30'", "30"),
        ("Driveway Length", "55 ft", "55"), ("Max Vehicle Length", "70FT", "70"), ("Site Length", "40.0", "40"),
        ("Electricity Hookup", "50 /20/30/50", "20/30/50"), ("Electricity Hookup", "50/30", "30/50"),
        ("Sewer Hookup", "Y", "Yes"), ("Sewer Hookup", "Sewer Hookup", "Yes"), ("Water Hookup", "NO", "No"),
        ("Is Equipment Mandatory", "true", "Yes"), ("Driveway Surface", "GRAVEL", "Gravel"),
        ("Site Access", "Drive In", "Drive-In"), ("Site Access", "Hike-In,Boat-In", "Hike-In,Boat-In"),
        ("Driveway Grade", "n/a", "N/A"), ("Capacity/Size Rating", "DOUBLE", "Double"),
        ("Max Vehicle Length", "NaN", ""), ("Max Num of Horses", "nan", ""), ("Site Length", "Infinity", ""),
        # spellings seen on ReserveCalifornia
        ("Driveway Entry", "Back In", "Back-In"), ("Driveway Entry", "Pull Through", "Pull-Through"),
        ("Driveway Entry", "Unknown", "N/A"), ("Driveway Entry", "Not Applicable", "N/A"),
        ("Driveway Entry", "Walk In", "Walk-In"), ("Electricity Hookup", "50 amps", "50"),
        ("Electricity Hookup", "None", "No"), ("Shade", "Partial ", "Partial"), ("Shade", "None", "No"),
        ("Driveway Surface", "Paved ", "Paved"), ("Hot Water", "No.", "No"), ("Pets Allowed", "Domestic ", "Domestic"),
        # left alone
        ("Driveway Grade", "None", "None"), ("Proximity to Water", "High Water Only - Lake Front",
                                             "High Water Only - Lake Front"),
        ("Driveway Length", "about 40", "about 40"), ("Anything", "", ""), ("Anything", None, ""),
    ]

    def test_cases(self):
        for attr, raw, want in self.CASES:
            self.assertEqual(normalize.value(attr, raw), want, (attr, raw))

    def test_attribute_name_spelling_irrelevant(self):
        self.assertEqual(normalize.value("DRIVEWAY ENTRY", "back in"), "Back-In")
