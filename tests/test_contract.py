"""Checks every provider must pass. A new provider gets these by adding a subclass at the bottom."""
import unittest

from campinfo.http import Client
from campinfo.mock_server import MockServer
from campinfo.model import Campsite
from campinfo.providers import registry

from .helpers import CA_IDS, US_IDS

TRAILER = ["Max Vehicle Length", "Driveway Entry", "Driveway Surface", "Driveway Grade", "Site Length",
           "Electricity Hookup", "Water Hookup", "Sewer Hookup"]
STANDARD = {"Driveway Entry": {"", "Back-In", "Pull-Through", "Parallel", "Walk-In", "N/A"},
            "Water Hookup": {"", "Yes", "No", "N/A"}, "Sewer Hookup": {"", "Yes", "No", "N/A"}}


class ProviderContract:
    prefix = ""
    ids = []
    options = {}

    def setUp(self):
        self.mock = MockServer().__enter__()
        self.client = Client(delay=0)
        self.provider = registry()[self.prefix](self.client, self.mock.url, **self.options)

    def tearDown(self):
        self.mock.__exit__(None, None, None)

    def sites(self, cg, wanted=TRAILER):
        return self.provider.campsites(cg, wanted)

    def test_every_fixture_campground_has_sites(self):
        for cg in self.ids:
            sites = self.sites(cg)
            self.assertGreater(len(sites), 0, cg)
            for s in sites:
                self.assertIsInstance(s, Campsite)
                self.assertEqual((s.provider, s.campground_id), (self.prefix, cg))
                self.assertTrue(s.campsite_id and s.site and s.campground_name and s.url, s)

    def test_campsite_ids_unique(self):
        for cg in self.ids:
            ids = [s.campsite_id for s in self.sites(cg)]
            self.assertEqual(len(ids), len(set(ids)), cg)

    def test_lengths_are_plain_numbers(self):
        for cg in self.ids:
            for s in self.sites(cg):
                for attr in ("Max Vehicle Length", "Site Length"):
                    v = s.get(attr)
                    self.assertTrue(v == "" or v == "N/A" or v.replace(".", "", 1).isdigit(), (cg, s.site, attr, v))

    def test_values_are_standardized(self):
        for cg in self.ids:
            for s in self.sites(cg):
                for attr, allowed in STANDARD.items():
                    self.assertIn(s.get(attr), allowed, (cg, s.site, attr))

    def test_some_trailer_data_present(self):
        values = [s.get("Max Vehicle Length") for cg in self.ids for s in self.sites(cg)]
        self.assertGreater(sum(v.isdigit() and int(v) > 0 for v in values), len(values) // 2)

    def test_unknown_campground_is_empty(self):
        self.assertEqual(self.sites("999999999"), [])

    def test_catalog(self):
        data = self.provider.catalog(lambda msg: None)
        ids = {c["id"] for c in data.campgrounds}
        self.assertTrue(set(self.ids) <= ids)
        for c in data.campgrounds:
            self.assertTrue(c["id"].isdigit() and c["name"], c)
            self.assertTrue(c["lat"] is None or -90 <= c["lat"] <= 90, c)
        self.assertGreater(len(data.attributes), 5)


class TestRecGovContract(ProviderContract, unittest.TestCase):
    prefix, ids = "us", US_IDS


class TestRecGovRidbContract(ProviderContract, unittest.TestCase):
    prefix, ids, options = "us", US_IDS, {"backend": "ridb", "api_key": "test"}


class TestReserveCalContract(ProviderContract, unittest.TestCase):
    prefix, ids = "ca", CA_IDS
