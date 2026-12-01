"""End-to-end CLI runs against the mock: fetch, templates, --near."""
import re
from unittest import mock

from campinfo import cli, templates
from campinfo.http import Client
from campinfo.model import read_campground_ids, read_list_file
from campinfo.mock_server import FIXTURES

from .helpers import CA_IDS, EXAMPLES, ROOT, US_IDS, TmpDirTest, read_rows, run_cli

TRAILER = EXAMPLES / "trailer_attributes.txt"


class TestFetch(TmpDirTest):
    def fetch(self, campgrounds=EXAMPLES / "campgrounds.txt", *extra, attributes=TRAILER):
        out = self.tmp / "out"
        code, logs = run_cli("fetch", campgrounds, attributes, "--local", "--out", out, *extra)
        return code, logs, out

    def test_us_end_to_end(self):
        code, logs, out = self.fetch(EXAMPLES / "campgrounds.txt")
        self.assertEqual(code, 0, logs)
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["all_campsites.csv", "us_10124502_azalea_campground.csv", "us_232805_mono_hot_springs.csv",
                          "us_234039_manzanita_lake.csv"])
        rows = read_rows(out / "all_campsites.csv")
        self.assertEqual(len(rows), 23 + 102 + 170)
        header = list(rows[0])
        self.assertEqual(header[:7], ["provider", "campground_id", "campground", "site", "loop", "type",
                                      "Driveway Length"])
        self.assertEqual(header[-2:], ["campsite_id", "url"])
        a03 = next(r for r in rows if r["campground_id"] == "us:234039" and r["site"] == "A03")
        self.assertEqual((a03["Driveway Length"], a03["Driveway Entry"]), ("95", "Pull-Through"))

    def test_mixed_providers_one_csv(self):
        cgs = self.write("cg.txt", "us:232805\nca:797\nca:453\n")
        code, logs, out = self.fetch(cgs)
        self.assertEqual(code, 0, logs)
        rows = read_rows(out / "all_campsites.csv")
        by = {p: [r for r in rows if r["provider"] == p] for p in ("us", "ca")}
        self.assertEqual(len(by["us"]), 23)
        self.assertEqual(len(by["ca"]), 31 + 24)  # Lower Pine: 26 units, 2 not bookable
        self.assertTrue((out / "ca_797_lake_oroville_sra_bidwell_canyon_sites_1_39.csv").exists())
        # same columns, same vocabulary
        entries = {r["Driveway Entry"] for r in rows}
        self.assertTrue(entries <= {"Back-In", "Pull-Through", "Parallel", "Walk-In", "N/A", ""}, entries)

    def test_ridb_excludes_management_unless_asked(self):
        code, logs, out = self.fetch(EXAMPLES / "campgrounds.txt", "--source", "ridb")
        self.assertEqual(code, 0, logs)
        self.assertEqual(len(read_rows(out / "all_campsites.csv")), 23 + 102 + 170)
        code, logs, out = self.fetch(EXAMPLES / "campgrounds.txt", "--source", "ridb", "--include-management")
        self.assertEqual(len(read_rows(out / "all_campsites.csv")), 23 + 111 + 180)

    def test_ca_length_only_run_is_cheap(self):
        cgs = self.write("cg.txt", "\n".join(f"ca:{i}" for i in CA_IDS))
        attrs = self.write("a.txt", "Max Vehicle Length\n")
        code, logs, out = self.fetch(cgs, attributes=attrs)
        self.assertEqual(code, 0, logs)
        self.assertIn("6 requests", logs[-1])  # config + places + facilities + 3 grids

    def test_raw_flag(self):
        cgs = self.write("cg.txt", "ca:797\n")
        _, _, out = self.fetch(cgs, "--raw")
        self.assertEqual({r["Driveway Entry"] for r in read_rows(out / "all_campsites.csv")},
                         {"Back In", "Unknown", "Not Applicable"})

    def test_sites_sorted_naturally(self):
        _, _, out = self.fetch(EXAMPLES / "campgrounds.txt")
        sites = [r["site"] for r in read_rows(out / "us_232805_mono_hot_springs.csv")]
        self.assertEqual(sites, sorted(sites, key=int))

    def test_unknown_campgrounds_reported(self):
        cgs = self.write("cg.txt", "232805\n999999999\nca:999999\n")
        code, logs, out = self.fetch(cgs)
        self.assertEqual(code, 0)
        self.assertTrue(any("us:999999999" in l and "no campsites" in l for l in logs), logs)
        self.assertTrue(any("ca:999999" in l and "no campsites" in l for l in logs), logs)
        self.assertEqual(len(read_rows(out / "all_campsites.csv")), 23)

    def test_unused_provider_not_contacted(self):
        _, _, _ = self.fetch(EXAMPLES / "campgrounds.txt")  # us only
        # nothing to assert on the mock directly; a ca request would have shown up as config.json in the log
        code, logs, _ = self.fetch(self.write("cg.txt", "ca:797\n"), attributes=self.write("a.txt", "Max Vehicle Length"))
        self.assertIn("ReserveCalifornia", logs[-1])
        self.assertNotIn("recreation.gov", logs[-1])

    def test_bad_prefix_is_clean_error(self):
        code, logs, _ = self.fetch(self.write("cg.txt", "or:123\n"))
        self.assertEqual(code, 2)
        self.assertIn("unknown provider prefix", logs[-1])

    def test_all_commented_campgrounds_is_error(self):
        with self.assertRaises(SystemExit):
            self.fetch(self.write("cg.txt", "# 232805\n"))

    def test_local_ignores_delay(self):
        with mock.patch("campinfo.cli.Client", wraps=Client) as c:
            self.fetch(EXAMPLES / "campgrounds.txt", "--delay", "30")
        self.assertEqual(c.call_args.kwargs["delay"], 0.0)

    def test_remote_delay_has_floor(self):
        """Don't touch the network: stop right after the Client is built."""
        with mock.patch("campinfo.cli.Client", side_effect=RuntimeError("stop")) as c:
            with self.assertRaises(RuntimeError):
                run_cli("fetch", EXAMPLES / "campgrounds.txt", TRAILER, "--delay", "0.1", "--out", self.tmp / "o",
                        "--ignore-cooldown")
        self.assertEqual(c.call_args.kwargs["delay"], cli.MIN_REMOTE_DELAY)


class TestTemplates(TmpDirTest):
    def generate(self, *extra):
        code, logs = run_cli("templates", "--local", "--out", self.tmp, *extra)
        self.assertEqual(code, 0, logs)
        return (self.tmp / "attributes.txt").read_text(), (self.tmp / "campgrounds.txt").read_text()

    def test_generate_local_both_providers(self):
        attrs, camps = self.generate()
        self.assertEqual(read_list_file(self.tmp / "attributes.txt"), [])   # all commented out
        self.assertEqual(read_list_file(self.tmp / "campgrounds.txt"), [])
        uncommented = self.write("u.txt", "\n".join(l[2:] for l in camps.splitlines() if re.match(r"# (us|ca):\d", l)))
        refs = read_campground_ids(uncommented)
        self.assertTrue({("us", i) for i in US_IDS} <= set(refs))
        self.assertTrue({("ca", i) for i in CA_IDS} <= set(refs))
        self.assertIn("# us:234039", camps)
        self.assertIn("MANZANITA LAKE  (170 sites)", camps)  # bookable: 180 minus 10 MANAGEMENT
        self.assertIn("Lake Oroville SRA - Bidwell Canyon (sites 1-39)", camps)
        # recreation.gov non-campground facilities (2 visitor centers in the mini export) are filtered out
        self.assertFalse([l for l in camps.splitlines() if l.startswith("# us:") and "Visitor Center" in l])
        # attributes: trailer section first, provider tags, cross-provider dedupe
        self.assertLess(attrs.index("# Driveway Length"), attrs.index("# ---- Everything else"))
        self.assertIn("# Max Vehicle Length  # [us ca]", attrs)
        self.assertIn("# Driveway Length  # [us]", attrs)
        self.assertIn("# Hook Up Type  # [ca]", attrs)
        self.assertEqual(attrs.casefold().count("# driveway grade "), 1)
        self.assertEqual(attrs.casefold().count("# is equipment mandatory "), 1)

    def test_refresh_one_provider_keeps_the_other(self):
        self.generate()
        before = templates.read_catalog(self.tmp / templates.CATALOG_NAME)
        self.generate("--providers", "ca")
        after = templates.read_catalog(self.tmp / templates.CATALOG_NAME)
        self.assertEqual(len(before), len(after))
        self.assertIn("[us ca]", (self.tmp / "attributes.txt").read_text())

    def test_bad_provider_name(self):
        with self.assertRaises(SystemExit):
            run_cli("templates", "--providers", "us,zz")

    def test_legacy_catalog_without_provider_column(self):
        legacy = self.write("campgrounds.csv", "id,name,state,lat,lon,sites\n232805,MONO,CA,37.3,-119.0,23\n")
        rows = templates.read_catalog(legacy)
        self.assertEqual(rows[0]["provider"], "us")

    def test_committed_templates_cover_fixture_attributes(self):
        import json
        template = {l[2:].split("#")[0].strip().casefold()
                    for l in (ROOT / "templates" / "attributes.txt").read_text().splitlines() if l.startswith("# ")}
        seen = set()
        for cg in US_IDS:
            for s in json.loads((FIXTURES / "recgov" / "json_api" / f"{cg}.json").read_text())["campsites"]:
                seen |= {a["attribute_name"].casefold() for a in s["attributes"]}
        self.assertEqual(seen - template, set())

    def test_committed_catalog(self):
        catalog = templates.read_catalog(ROOT / "templates" / templates.CATALOG_NAME)
        by = {p: [c for c in catalog if c["provider"] == p] for p in ("us", "ca")}
        self.assertGreater(len(by["us"]), 5000)
        self.assertGreater(len(by["ca"]), 400)
        self.assertTrue(all(len(c["state"]) in (0, 2) for c in catalog))
        mono = next(c for c in by["us"] if c["id"] == "232805")
        self.assertAlmostEqual(mono["lat"], 37.33, places=1)


def _cg(provider, id_, name, lat, lon, sites, state="CA"):
    return {"provider": provider, "id": id_, "name": name, "state": state, "lat": lat, "lon": lon, "sites": sites}


class TestCampgroundLists(TmpDirTest):
    """The `campgrounds` command: filters and distance sorting over the saved catalog."""

    def setUp(self):
        super().setUp()
        code, logs = run_cli("templates", "--local", "--count-sites", "--out", self.tmp)
        self.assertEqual(code, 0, logs)

    def run_list(self, *args):
        code, logs = run_cli("campgrounds", "--catalog", self.tmp, *args)
        self.assertEqual(code, 0, logs)
        return logs

    def entries(self, name, marker=" mi "):
        return [l for l in (self.tmp / name).read_text().splitlines() if l.startswith("# us:") or l.startswith("# ca:")]

    def refs(self, name):
        return [l[2:].split()[0] for l in self.entries(name)]

    def test_count_sites_fills_ca_counts(self):
        catalog = {(c["provider"], c["id"]): c for c in templates.read_catalog(self.tmp / templates.CATALOG_NAME)}
        self.assertEqual(catalog[("ca", "453")]["sites"], 24)   # 26 units, 2 not web-bookable
        self.assertEqual(catalog[("ca", "797")]["sites"], 31)
        self.assertEqual(catalog[("ca", "797")]["lengths"], {40: 31})
        self.assertEqual(catalog[("ca", "1119")]["lengths"], {36: 32})

    def test_us_lengths_from_export(self):
        catalog = {c["id"]: c for c in templates.read_catalog(self.tmp / templates.CATALOG_NAME) if c["provider"] == "us"}
        self.assertEqual(catalog["232805"]["lengths"], {40: 7, 30: 10, 20: 4, 15: 2})
        self.assertNotIn(0, catalog["234039"]["lengths"])  # tent sites (0) are not lengths
        # permissive: Manzanita A03 is rated 40 ft (Max Vehicle Length) but its driveway is 95 ft -> counts as 95
        self.assertIn(95, catalog["234039"]["lengths"])
        self.assertLessEqual(max(catalog["234039"]["lengths"]), 106)

    def test_min_length_cli(self):
        self.run_list("--min-length", "38", "--min-sites", "5")
        refs = self.refs("campgrounds_min5_38ft.txt")
        # Bidwell (40 ft), Manzanita, Azalea, Mono in; Rocky Point (all 36 ft) and Lower Pine (18 ft) out
        self.assertIn("ca:797", refs)
        self.assertNotIn("ca:1119", refs)
        self.assertNotIn("ca:453", refs)

    def test_min_sites_without_near(self):
        self.run_list("--min-sites", "2")
        refs = self.refs("campgrounds_min2.txt")
        self.assertEqual(set(refs), {f"us:{i}" for i in US_IDS} | {f"ca:{i}" for i in CA_IDS})  # 0-site ones gone

    def test_min_sites_excludes_staff_sites_in_us_counts(self):
        catalog = {c["id"]: c for c in templates.read_catalog(self.tmp / templates.CATALOG_NAME) if c["provider"] == "us"}
        self.assertEqual(catalog["234039"]["sites"], 170)  # 180 in RIDB, 10 MANAGEMENT

    def test_provider_and_state_filters(self):
        self.run_list("--providers", "ca", "--min-sites", "1")
        self.assertEqual(sorted(self.refs("campgrounds_min1_ca.txt")), sorted(f"ca:{i}" for i in CA_IDS))
        self.run_list("--states", "ny")
        self.assertEqual(self.refs("campgrounds_ny.txt"), [])

    def test_out_option(self):
        self.run_list("--min-sites", "2", "--out", self.tmp / "mine.txt")
        self.assertTrue((self.tmp / "mine.txt").exists())

    def test_near_straight_line_mixes_providers(self):
        self.run_list("--near", "93720", "--min-sites", "1")
        refs = self.refs("campgrounds_near_93720_min1.txt")
        # Millerton Lake (12 mi) < Azalea (45) < Mono Hot Springs (52) < ... Manzanita Lake (~250)
        self.assertEqual(refs, ["ca:1119", "us:10124502", "us:232805", "ca:453", "ca:797", "us:234039"])
        uncommented = self.write("u.txt", "\n".join(l[2:] for l in self.entries("campgrounds_near_93720_min1.txt")))
        self.assertEqual(len(read_campground_ids(uncommented)), 6)

    def test_max_miles(self):
        self.run_list("--near", "93720", "--max-miles", "100", "--min-sites", "1")
        self.assertEqual(self.refs("campgrounds_near_93720_100mi_min1.txt"), ["ca:1119", "us:10124502", "us:232805"])

    def test_drive_local(self):
        logs = self.run_list("--near", "93720", "--max-miles", "200", "--drive", "--local", "--min-sites", "1")
        name = "campgrounds_near_93720_drive_200mi_min1.txt"
        text = (self.tmp / name).read_text()
        self.assertIn("driving distance", text.splitlines()[0])
        # mock roads are 1.3x straight line: D.L. Bliss (~150 mi straight) is in, Oroville (~200) is out
        self.assertEqual(self.refs(name), ["ca:1119", "us:10124502", "us:232805", "ca:453"])
        miles = [int(l.split("#")[2].split("mi")[0]) for l in self.entries(name)]
        self.assertEqual(miles, sorted(miles))
        self.assertRegex(self.entries(name)[1], r"#\s+\d+ mi\s+1h\d\d  CA  Azalea")
        self.assertTrue(any("1 request(s)" in l for l in logs), logs)

    def test_drive_needs_max_miles_and_near(self):
        for args in (["--drive", "--near", "93720"], ["--drive", "--max-miles", "50"], ["--max-miles", "50"]):
            code, logs = run_cli("campgrounds", "--catalog", self.tmp, "--local", *args)
            self.assertEqual(code, 2, args)

    def test_drive_refuses_huge_requests(self):
        with mock.patch.object(cli, "MAX_ROUTED", 2):
            code, logs = run_cli("campgrounds", "--catalog", self.tmp, "--near", "93720", "--max-miles", "500",
                                 "--drive", "--local")
        self.assertEqual(code, 2)
        self.assertIn("at most 2", logs[-1])


class TestRouting(TmpDirTest):
    def setUp(self):
        super().setUp()
        from campinfo.mock_server import MockServer
        self.mock = MockServer().__enter__()

    def tearDown(self):
        self.mock.__exit__(None, None, None)
        super().tearDown()

    def router(self, cache=None):
        from campinfo import routing
        return routing.OsrmRouter(Client(delay=0), self.mock.url, cache)

    def test_batches_of_99(self):
        dests = [(36 + i / 1000, -119.0) for i in range(150)]
        drives = self.router().drives((37.0, -119.0), dests)
        self.assertEqual(len(drives), 150)
        self.assertEqual(len([r for r in self.mock.state.requests if "/table/" in r]), 2)
        self.assertTrue(all(d and d.miles > 0 for d in drives))

    def test_unroutable_is_none_and_listed(self):
        catalog = [_cg("us", "1", "Near", 37.1, -119.0, 5), _cg("us", "2", "Island", 61.0, -150.0, 5, "AK")]
        from campinfo import routing
        path = self.tmp / "l.txt"
        stats = templates.write_list(path, catalog, origin=(37.0, -119.0), label="t", max_miles=5000,
                                     router=self.router())
        self.assertEqual((stats["listed"], stats["no_route"]), (1, 1))
        self.assertIn("no road route found", path.read_text())

    def test_cache_avoids_repeat_requests(self):
        cache = self.tmp / "cache.json"
        dests = [(37.1, -119.0), (37.2, -119.1)]
        first = self.router(cache).drives((37.0, -119.0), dests)
        n = len(self.mock.state.requests)
        second = self.router(cache).drives((37.0, -119.0), dests)
        self.assertEqual(len(self.mock.state.requests), n)
        self.assertEqual([d.miles for d in first], [d.miles for d in second])

    def test_shared_points_routed_once(self):
        dests = [(37.1, -119.0)] * 5 + [(37.2, -119.0)]
        self.router().drives((37.0, -119.0), dests)
        req = next(r for r in self.mock.state.requests if "/table/" in r)
        self.assertEqual(req.split("driving/")[1].split("?")[0].count(";"), 2)  # origin + 2 unique points

    def test_approximate_marker(self):
        from campinfo import routing
        catalog = [_cg("ca", "1", "Park", 37.1, -119.0, None)]
        with mock.patch.object(routing, "FAR_FROM_ROAD_MILES", 0.001):  # mock snaps are 10 m from the road
            templates.write_list(self.tmp / "l.txt", catalog, origin=(37.0, -119.0), label="t", max_miles=50,
                                 router=self.router())
        self.assertRegex((self.tmp / "l.txt").read_text(), r"#\s+~\d+ mi")

    def test_fmt_duration(self):
        from campinfo.routing import fmt_duration
        self.assertEqual([fmt_duration(m) for m in (5, 59.6, 60, 125)], ["5m", "1h00", "1h00", "2h05"])


class TestNearUnits(TmpDirTest):
    def test_min_sites_keeps_unknown_counts(self):
        catalog = [
            _cg("us", "1", "Big", 37.0, -119.0, 50), _cg("us", "2", "Walkup", 37.0, -119.01, 0),
            _cg("ca", "3", "StatePark", 37.0, -119.02, None), _cg("us", "4", "NoCoords", None, None, 5),
            _cg("us", "5", "NoCoordsFar", None, None, 5, "NY"),
        ]
        path = self.tmp / "n.txt"
        stats = templates.write_list(path, catalog, origin=(37.0, -119.0), label="test", max_miles=10, min_sites=1)
        self.assertEqual((stats["listed"], stats["no_coords"]), (2, 1))
        text = path.read_text()
        self.assertIn("Big", text)
        self.assertIn("ca:3", text)             # unknown site count passes --min-sites
        self.assertIn("without site counts", text)
        self.assertNotIn("Walkup", text)
        self.assertIn("NoCoords ", text)        # same state as in-range results
        self.assertNotIn("NoCoordsFar", text)
        self.assertIn("1 more campgrounds without coordinates", text)

    def test_min_length(self):
        catalog = [
            _cg("us", "1", "BigRigs", 37.0, -119.0, 10) | {"lengths": {45: 3, 30: 5, 20: 2}},
            _cg("us", "2", "OneLong", 37.0, -119.0, 10) | {"lengths": {40: 1, 20: 9}},
            _cg("us", "3", "Short", 37.0, -119.0, 10) | {"lengths": {25: 10}},
            _cg("us", "4", "NoLengths", 37.0, -119.0, 10) | {"lengths": {}},
            _cg("ca", "5", "Unmeasured", 37.0, -119.0, None) | {"lengths": None},
        ]
        names = lambda **kw: [c["name"] for c in templates.select(catalog, **kw)]
        self.assertEqual(names(min_length=30), ["BigRigs", "OneLong", "Unmeasured"])
        # min_sites counts all sites; min_length needs just one that fits
        self.assertEqual(names(min_length=30, min_sites=2), ["BigRigs", "OneLong", "Unmeasured"])
        self.assertEqual(names(min_length=45, min_sites=4), ["BigRigs", "Unmeasured"])
        self.assertEqual(names(min_length=40, min_sites=11), ["Unmeasured"])
        self.assertEqual(templates.fitting(catalog[0], 30), 8)
        path = self.tmp / "l.txt"
        templates.write_list(path, catalog, min_length=30, min_sites=2)
        text = path.read_text()
        self.assertIn("(10 sites, 8 fit 30 ft, max 45 ft)", text)
        self.assertIn("(10 sites, 1 fit 30 ft, max 40 ft)", text)  # OneLong
        self.assertIn("at least 2 bookable site(s); at least one site fitting 30 ft", text.splitlines()[0])
        self.assertIn("without site lengths", text)

    def test_many_sites_one_long_is_in_single_site_is_out(self):
        catalog = [_cg("us", "1", "HundredOneLong", 37.0, -119.0, 100) | {"lengths": {45: 1, 20: 99}},
                   _cg("us", "2", "SingleLong", 37.0, -119.0, 1) | {"lengths": {45: 1}}]
        self.assertEqual([c["name"] for c in templates.select(catalog, min_sites=2, min_length=40)],
                         ["HundredOneLong"])

    def test_lengths_roundtrip(self):
        catalog = [_cg("us", "1", "A", 1.0, 1.0, 3) | {"lengths": {40: 2, 35: 1}},
                   _cg("us", "2", "B", 1.0, 1.0, 0) | {"lengths": {}},
                   _cg("ca", "3", "C", 1.0, 1.0, None) | {"lengths": None}]
        path = self.tmp / "c.csv"
        templates.write_catalog(path, catalog)
        self.assertIn("40x2;35x1", path.read_text())
        back = {c["id"]: c["lengths"] for c in templates.read_catalog(path)}
        self.assertEqual(back, {"1": {40: 2, 35: 1}, "2": {}, "3": None})

    def test_campgrounds_without_catalog_is_error(self):
        code, logs = run_cli("campgrounds", "--catalog", self.tmp, "--near", "93720")
        self.assertEqual(code, 2)
        self.assertIn("campgrounds.csv", logs[-1])

    def test_near_never_touches_network_without_drive(self):
        run_cli("templates", "--local", "--out", self.tmp)
        code, logs = run_cli("campgrounds", "--catalog", self.tmp, "--near", "93720")  # socket guard would trip
        self.assertEqual(code, 0, logs)
