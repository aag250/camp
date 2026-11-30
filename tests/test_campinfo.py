import csv
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from campinfo import cli, geo, sources, templates
from campinfo.http import Client, HttpError
from campinfo.mock_server import FIXTURES, MockServer
from campinfo.model import read_campground_ids, read_list_file

ROOT = Path(__file__).resolve().parent.parent
EXAMPLES = ROOT / "examples"
IDS = ["232805", "10124502", "234039"]


def run_cli(*argv):
    logs = []
    code = cli.main([str(a) for a in argv], log=logs.append)
    return code, logs


def read_rows(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class TmpDirTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def write(self, name, text):
        path = self.tmp / name
        path.write_text(text)
        return path


class TestListFiles(TmpDirTest):
    def test_comments_blanks_and_duplicates(self):
        p = self.write("a.txt", "# header\n\nDriveway Length\n  Max Vehicle Length  # note\n# Shade\nDriveway Length\n")
        self.assertEqual(read_list_file(p), ["Driveway Length", "Max Vehicle Length"])

    def test_campground_ids_take_first_token(self):
        p = self.write("c.txt", "232805    # CA  MONO HOT SPRINGS\n234039 MANZANITA\n")
        self.assertEqual(read_campground_ids(p), ["232805", "234039"])

    def test_non_numeric_id_rejected(self):
        with self.assertRaises(ValueError):
            read_campground_ids(self.write("c.txt", "Mono Hot Springs\n"))


class TestClient(unittest.TestCase):
    def test_delay_between_requests(self):
        now = [0.0]
        slept = []

        def sleep(s):
            slept.append(s)
            now[0] += s

        with MockServer() as m:
            c = Client(delay=3.0, sleep=sleep, clock=lambda: now[0])
            for _ in range(3):
                c.get_json(f"{m.url}/api/search/campsites", {"fq": "asset_id:232805", "size": 1})
        self.assertEqual(slept, [3.0, 3.0])  # no wait before the first request
        self.assertEqual(c.request_count, 3)

    def test_retries_on_429_then_succeeds(self):
        with MockServer() as m:
            m.state.fail_next = [429, 503]
            c = Client(delay=0, sleep=lambda s: None, log=lambda msg: None)
            data = c.get_json(f"{m.url}/api/search/campsites", {"fq": "asset_id:232805", "size": 500})
        self.assertEqual(data["total"], 23)
        self.assertEqual(c.request_count, 3)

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


class TestSources(unittest.TestCase):
    def setUp(self):
        self.mock = MockServer(valid_keys={"good-key"}).__enter__()
        self.client = Client(delay=0)

    def tearDown(self):
        self.mock.__exit__(None, None, None)

    def test_json_api_paginates(self):
        with mock.patch.object(sources, "PAGE_SIZE", 50):
            sites = sources.JsonApiSource(self.client, self.mock.url).campsites("234039")
        self.assertEqual(len(sites), 170)
        self.assertEqual(len({s.campsite_id for s in sites}), 170)
        self.assertEqual(self.client.request_count, 4)  # 50+50+50+20

    def test_ridb_paginates(self):
        with mock.patch.object(sources, "PAGE_SIZE", 50):
            sites = sources.RidbSource(self.client, "good-key", self.mock.url).campsites("234039")
        self.assertEqual(len(sites), 180)
        self.assertEqual(sites[0].campground_name, "MANZANITA LAKE")
        self.assertEqual(self.client.request_count, 1 + 4)  # facility + 4 pages

    def test_ridb_bad_key_is_401(self):
        with self.assertRaises(HttpError) as cm:
            sources.RidbSource(self.client, "wrong", self.mock.url).campsites("234039")
        self.assertEqual(cm.exception.status, 401)

    def test_ridb_requires_key(self):
        with self.assertRaises(sources.SourceError):
            sources.RidbSource(self.client, None, self.mock.url)

    def test_unknown_campground_is_empty_not_error(self):
        self.assertEqual(sources.JsonApiSource(self.client, self.mock.url).campsites("999999999"), [])
        self.assertEqual(sources.RidbSource(self.client, "good-key", self.mock.url).campsites("999999999"), [])

    def test_sources_agree_on_trailer_fields(self):
        fields = ["Driveway Length", "Max Vehicle Length", "Driveway Entry", "Equipment: Trailer",
                  "is equipment mandatory"]
        for cg in IDS:
            j = {s.campsite_id: s for s in sources.JsonApiSource(self.client, self.mock.url).campsites(cg)}
            r = {s.campsite_id: s for s in sources.RidbSource(self.client, "good-key", self.mock.url).campsites(cg)
                 if s.type != "MANAGEMENT"}
            self.assertEqual(set(j), set(r), cg)
            for cid in j:
                for f in fields:
                    self.assertEqual(j[cid].get(f).casefold(), r[cid].get(f).casefold(), (cg, cid, f))

    def test_known_values(self):
        sites = {s.site: s for s in sources.JsonApiSource(self.client, self.mock.url).campsites("234039")}
        a03 = sites["A03"]
        self.assertEqual(a03.get("Driveway Length"), "95")
        self.assertEqual(a03.get("driveway entry"), "Pull-Through")
        self.assertEqual(a03.get("Equipment: Trailer"), "40")
        self.assertEqual(a03.get("No Such Attribute"), "")


class TestFetchCli(TmpDirTest):
    def fetch(self, source, *extra):
        out = self.tmp / f"out_{source}"
        code, logs = run_cli("fetch", EXAMPLES / "campgrounds.txt", EXAMPLES / "trailer_attributes.txt",
                             "--local", "--source", source, "--out", out, *extra)
        return code, logs, out

    def test_json_end_to_end(self):
        code, logs, out = self.fetch("json")
        self.assertEqual(code, 0, logs)
        files = sorted(p.name for p in out.iterdir())
        self.assertEqual(files, ["10124502_azalea_campground.csv", "232805_mono_hot_springs.csv",
                                 "234039_manzanita_lake.csv", "all_campsites.csv"])
        rows = read_rows(out / "all_campsites.csv")
        self.assertEqual(len(rows), 23 + 102 + 170)
        header = list(rows[0])
        self.assertEqual(header[:6], ["campground_id", "campground", "site", "loop", "type", "Driveway Length"])
        self.assertEqual(header[-2:], ["campsite_id", "url"])
        a03 = next(r for r in rows if r["campground_id"] == "234039" and r["site"] == "A03")
        self.assertEqual((a03["Driveway Length"], a03["Driveway Entry"]), ("95", "Pull-Through"))
        self.assertTrue(a03["url"].endswith("/campsites/7125"))

    def test_ridb_end_to_end_excludes_management(self):
        code, logs, out = self.fetch("ridb")
        self.assertEqual(code, 0, logs)
        rows = read_rows(out / "all_campsites.csv")
        self.assertEqual(len(rows), 23 + 102 + 170)
        self.assertNotIn("MANAGEMENT", {r["type"] for r in rows})

    def test_ridb_include_management(self):
        code, logs, out = self.fetch("ridb", "--include-management")
        self.assertEqual(len(read_rows(out / "all_campsites.csv")), 23 + 111 + 180)

    def test_sites_sorted_naturally(self):
        _, _, out = self.fetch("json")
        sites = [r["site"] for r in read_rows(out / "232805_mono_hot_springs.csv")]
        self.assertEqual(sites, sorted(sites, key=int))

    def test_unknown_campground_reported(self):
        cgs = self.write("cg.txt", "232805\n999999999\n")
        code, logs = run_cli("fetch", cgs, EXAMPLES / "trailer_attributes.txt", "--local", "--out", self.tmp / "o")
        self.assertEqual(code, 0)
        self.assertTrue(any("999999999" in l and "no campsites" in l for l in logs), logs)
        self.assertEqual(len(read_rows(self.tmp / "o" / "all_campsites.csv")), 23)

    def test_all_commented_campgrounds_is_error(self):
        cgs = self.write("cg.txt", "# 232805\n")
        with self.assertRaises(SystemExit):
            run_cli("fetch", cgs, EXAMPLES / "trailer_attributes.txt", "--local")

    def test_local_ignores_delay(self):
        with mock.patch("campinfo.cli.Client", wraps=Client) as c:
            self.fetch("json", "--delay", "30")
        self.assertEqual(c.call_args.kwargs["delay"], 0.0)

    def test_remote_delay_has_floor(self):
        """Don't touch the network: stop right after the Client is built."""
        with mock.patch("campinfo.cli.Client", side_effect=RuntimeError("stop")) as c:
            with self.assertRaises(RuntimeError):
                run_cli("fetch", EXAMPLES / "campgrounds.txt", EXAMPLES / "trailer_attributes.txt",
                        "--delay", "0.1", "--out", self.tmp / "o")
        self.assertEqual(c.call_args.kwargs["delay"], cli.MIN_REMOTE_DELAY)


class TestTemplates(TmpDirTest):
    def test_generate_local(self):
        code, logs = run_cli("templates", "--local", "--out", self.tmp)
        self.assertEqual(code, 0, logs)
        attrs = (self.tmp / "attributes.txt").read_text()
        camps = (self.tmp / "campgrounds.txt").read_text()

        # everything is commented out
        self.assertEqual(read_list_file(self.tmp / "attributes.txt"), [])
        self.assertEqual(read_list_file(self.tmp / "campgrounds.txt"), [])

        # uncommenting yields usable entries
        uncommented = self.write("u.txt", "\n".join(l[2:] for l in camps.splitlines() if l.startswith("# 2") or l.startswith("# 1")))
        self.assertEqual(sorted(read_campground_ids(uncommented)), sorted(IDS))
        self.assertIn("MANZANITA LAKE  (180 sites)", camps)
        self.assertNotIn("Visitor Center", camps)

        # trailer section first, case-insensitive dedupe, equipment pseudo-attributes
        self.assertLess(attrs.index("# Driveway Length"), attrs.index("# ---- Everything else"))
        self.assertIn("# Equipment: Trailer", attrs)
        self.assertEqual(attrs.casefold().count("# is equipment mandatory"), 1)

    def test_committed_templates_cover_fixture_attributes(self):
        """Every attribute seen in the fixtures has a line in the committed template."""
        template = {l[2:].split("#")[0].strip().casefold()
                    for l in (ROOT / "templates" / "attributes.txt").read_text().splitlines() if l.startswith("# ")}
        seen = set()
        for cg in IDS:
            for s in json.loads((FIXTURES / "json_api" / f"{cg}.json").read_text())["campsites"]:
                seen |= {a["attribute_name"].casefold() for a in s["attributes"]}
        self.assertEqual(seen - template, set())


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
        # LAX to JFK is about 2,475 miles great-circle
        self.assertAlmostEqual(geo.miles((33.9425, -118.4081), (40.6398, -73.7789)), 2475, delta=10)
        self.assertEqual(geo.miles((40, -120), (40, -120)), 0)

    def test_state_names_normalized(self):
        self.assertEqual(templates.state_code("CALIFORNIA"), "CA")
        self.assertEqual(templates.state_code(" new  york "), "NY")
        self.assertEqual(templates.state_code("or"), "OR")


class TestNear(TmpDirTest):
    def near_lines(self, path):
        return [l for l in path.read_text().splitlines() if " mi  " in l]

    def test_near_local_sorted_by_distance(self):
        # Fresno area: Azalea (45 mi) < Mono Hot Springs (52 mi) < Manzanita Lake (~250 mi)
        code, logs = run_cli("templates", "--local", "--out", self.tmp, "--near", "93720")
        self.assertEqual(code, 0, logs)
        lines = self.near_lines(self.tmp / "campgrounds_near_93720.txt")
        ids = [l[2:].split()[0] for l in lines]
        self.assertEqual(ids, ["10124502", "232805", "234039"])
        miles = [int(l.split("#")[2].split("mi")[0]) for l in lines]
        self.assertEqual(miles, sorted(miles))
        self.assertTrue(200 < miles[-1] < 300, miles)
        # uncommented, the near file is a valid campground list
        self.assertEqual(read_campground_ids(self.write("u.txt", "\n".join(l[2:] for l in lines))), ids)

    def test_max_miles(self):
        run_cli("templates", "--local", "--out", self.tmp, "--near", "93720", "--max-miles", "100")
        ids = [l[2:].split()[0] for l in self.near_lines(self.tmp / "campgrounds_near_93720.txt")]
        self.assertEqual(ids, ["10124502", "232805"])

    def test_min_sites(self):
        catalog = [
            {"id": "1", "name": "Big", "state": "CA", "lat": 37.0, "lon": -119.0, "sites": 50},
            {"id": "2", "name": "Walkup", "state": "CA", "lat": 37.0, "lon": -119.01, "sites": 0},
            {"id": "3", "name": "NoCoords", "state": "CA", "lat": None, "lon": None, "sites": 5},
            {"id": "4", "name": "NoCoordsFar", "state": "NY", "lat": None, "lon": None, "sites": 5},
        ]
        path = self.tmp / "n.txt"
        listed, unknown = templates.write_near(path, catalog, (37.0, -119.0), "test", max_miles=10, min_sites=1)
        self.assertEqual((listed, unknown), (1, 1))
        text = path.read_text()
        self.assertIn("Big", text)
        self.assertNotIn("Walkup", text)
        self.assertIn("NoCoords ", text)        # same state as in-range results
        self.assertNotIn("NoCoordsFar", text)   # other state, counted in the footer instead
        self.assertIn("1 more campgrounds without coordinates", text)

    def test_near_uses_saved_catalog_without_network(self):
        run_cli("templates", "--local", "--out", self.tmp)
        (self.tmp / "campgrounds_near_93720.txt").unlink(missing_ok=True)
        # no --local / --zip: must not download (the socket guard would fail the test if it tried)
        code, logs = run_cli("templates", "--out", self.tmp, "--near", "93720")
        self.assertEqual(code, 0, logs)
        self.assertEqual(len(self.near_lines(self.tmp / "campgrounds_near_93720.txt")), 3)

    def test_near_without_catalog_is_error(self):
        code, logs = run_cli("templates", "--out", self.tmp, "--near", "93720")
        self.assertEqual(code, 2)
        self.assertIn("campgrounds.csv", logs[-1])

    def test_committed_catalog_has_coordinates_and_codes(self):
        catalog = templates.read_catalog(ROOT / "templates" / templates.CATALOG_NAME)
        self.assertGreater(len(catalog), 5000)
        self.assertTrue(all(len(c["state"]) in (0, 2) for c in catalog))
        mono = next(c for c in catalog if c["id"] == "232805")
        self.assertAlmostEqual(mono["lat"], 37.33, places=1)


if __name__ == "__main__":
    unittest.main()
