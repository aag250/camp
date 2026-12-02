"""recreation.gov provider specifics (both backends)."""
import unittest
from unittest import mock

from campinfo.http import Client, HttpError
from campinfo.mock_server import MockServer
from campinfo.providers import ProviderError, recgov

from .helpers import US_IDS


class TestRecGov(unittest.TestCase):
    def setUp(self):
        self.mock = MockServer(valid_keys={"good-key"}).__enter__()
        self.client = Client(delay=0)

    def tearDown(self):
        self.mock.__exit__(None, None, None)

    def provider(self, **kw):
        return recgov.RecGov(self.client, self.mock.url, **kw)

    def test_json_api_paginates(self):
        with mock.patch.object(recgov, "PAGE_SIZE", 50):
            sites = self.provider().campsites("234039")
        self.assertEqual(len(sites), 170)
        self.assertEqual(len({s.campsite_id for s in sites}), 170)
        self.assertEqual(self.client.request_count, 4)  # 50+50+50+20

    def test_ridb_paginates(self):
        with mock.patch.object(recgov, "PAGE_SIZE", 50):
            sites = self.provider(backend="ridb", api_key="good-key").campsites("234039")
        self.assertEqual(len(sites), 180)
        self.assertEqual(sites[0].campground_name, "MANZANITA LAKE")
        self.assertEqual(self.client.request_count, 1 + 4)  # facility + 4 pages

    def test_ridb_bad_key_is_401(self):
        with self.assertRaises(HttpError) as cm:
            self.provider(backend="ridb", api_key="wrong").campsites("234039")
        self.assertEqual(cm.exception.status, 401)

    def test_ridb_requires_key(self):
        with self.assertRaises(ProviderError):
            self.provider(backend="ridb")

    def test_management_sites_not_bookable(self):
        sites = self.provider(backend="ridb", api_key="good-key").campsites("234039")
        mgmt = [s for s in sites if s.type == "MANAGEMENT"]
        self.assertEqual(len(mgmt), 10)
        self.assertFalse(any(s.bookable for s in mgmt))
        self.assertTrue(all(s.bookable for s in sites if s.type != "MANAGEMENT"))

    def test_backends_agree_after_standardizing(self):
        fields = ["Driveway Length", "Max Vehicle Length", "Driveway Entry", "Equipment: Trailer",
                  "Is Equipment Mandatory", "Driveway Surface"]
        for cg in US_IDS:
            j = {s.campsite_id: s for s in self.provider().campsites(cg)}
            r = {s.campsite_id: s for s in self.provider(backend="ridb", api_key="good-key").campsites(cg)
                 if s.bookable}
            self.assertEqual(set(j), set(r), cg)
            for cid in j:
                for f in fields:
                    self.assertEqual(j[cid].get(f), r[cid].get(f), (cg, cid, f))  # exact, not casefolded

    def test_known_values(self):
        a03 = {s.site: s for s in self.provider().campsites("234039")}["A03"]
        self.assertEqual(a03.get("Driveway Length"), "95")
        self.assertEqual(a03.get("driveway entry"), "Pull-Through")
        self.assertEqual(a03.get("Equipment: Trailer"), "40")
        self.assertEqual(a03.get("Is Equipment Mandatory"), "Yes")  # RIDB says 'true'
        self.assertEqual(a03.get("No Such Attribute"), "")
        self.assertEqual(a03.url, "https://www.recreation.gov/camping/campsites/7125")

    def test_raw_keeps_original_spelling(self):
        ridb_raw = self.provider(backend="ridb", api_key="good-key", raw=True)
        a03 = {s.site: s for s in ridb_raw.campsites("234039")}["A03"]
        self.assertEqual(a03.get("Is Equipment Mandatory"), "true")
        azalea = ridb_raw.campsites("10124502")  # Azalea spells it "Back-in"
        self.assertIn("Back-in", {s.get("Driveway Entry") for s in azalea})
        normalized = self.provider(backend="ridb", api_key="good-key").campsites("10124502")
        self.assertNotIn("Back-in", {s.get("Driveway Entry") for s in normalized})

    def test_fit_length_takes_the_largest(self):
        fit = {}
        for feet in ("30", "45", "0", "", "about 50", "40.0"):
            recgov._fit(fit, "s1", feet)
        recgov._fit(fit, "s2", "0")
        self.assertEqual(fit, {"s1": 45})

    def test_state_names_normalized(self):
        self.assertEqual(recgov.state_code("CALIFORNIA"), "CA")
        self.assertEqual(recgov.state_code(" new  york "), "NY")
        self.assertEqual(recgov.state_code("or"), "OR")


class TestHostSites(unittest.TestCase):
    """Camp host sites the public can't book, also when not typed MANAGEMENT."""

    def test_is_bookable(self):
        from campinfo.providers.recgov import is_bookable
        for type_, site, loop in [("STANDARD NONELECTRIC", "069", "HOST"),        # Fallen Leaf: marked by its loop
                                  ("STANDARD NONELECTRIC", "012 Host", "A"), ("STANDARD ELECTRIC", "Camp host 2", ""),
                                  ("STANDARD NONELECTRIC", "16 (Camphost Site)", ""), ("RV ELECTRIC", " Host Site 1", ""),
                                  ("MANAGEMENT", "5", "A")]:
            self.assertFalse(is_bookable(type_, site, loop), (site, loop))
        for type_, site, loop in [("CABIN ELECTRIC", "Red Feather Ranger Cabin", ""),  # rentable historic cabin
                                  ("STANDARD NONELECTRIC", "Ghost Pine 4", "GHOST LOOP"),
                                  ("STANDARD NONELECTRIC", "A01", "Hostetter Loop"), ("STANDARD NONELECTRIC", "069", "A")]:
            self.assertTrue(is_bookable(type_, site, loop), (site, loop))
