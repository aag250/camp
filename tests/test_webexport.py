"""export-web: the static data the web app reads (the data branch's contents)."""
import json
from unittest import mock

from campinfo import cli, webexport
from campinfo.mock_server import FIXTURES

from .helpers import TmpDirTest, run_cli

EXPORT_ZIP = FIXTURES / "recgov" / "ridb_export.zip"


class TestExportWeb(TmpDirTest):
    def export(self, *extra):
        code, logs = run_cli("export-web", "--local", "--out", self.tmp, *extra)
        self.assertEqual(code, 0, logs)
        return logs

    def read(self, path):
        return json.loads((self.tmp / path).read_text())

    def test_layout(self):
        self.export()
        meta = self.read("meta.json")
        self.assertEqual(meta["schema"], webexport.SCHEMA)
        self.assertEqual(set(meta["providers"]), {"us", "ca"})
        self.assertEqual(meta["providers"]["us"]["sites"], 23 + 102 + 170)
        for p in ("us", "ca"):
            cat = self.read(f"{p}/catalog.json")
            self.assertEqual(cat["columns"], webexport.CATALOG_COLUMNS)
            self.assertTrue((self.tmp / p / "sites" / "CA.json").exists())
        self.assertEqual(len(self.read("ca/catalog.json")["rows"]), 514)
        self.assertEqual(self.read("zips/93.json")["93720"], [36.86221, -119.76079])

    def test_site_rows(self):
        self.export()
        us = self.read("us/sites/CA.json")
        self.assertEqual(us["columns"], webexport.SITE_COLUMNS)
        rows = {r[0]: dict(zip(us["columns"], r)) for r in us["campgrounds"]["234039"]}
        a03 = rows["A03"]
        self.assertEqual((a03["Driveway Length"], a03["Max Vehicle Length"], a03["fit"]), (95, 40, 95))
        self.assertEqual(a03["Driveway Entry"], "Pull-Through")
        self.assertEqual(a03["url"], "https://www.recreation.gov/camping/campsites/7125")
        self.assertEqual(len(rows), 170)                          # MANAGEMENT sites excluded
        self.assertEqual(a03["Capacity/Size Rating"], "Single")
        # photo: a path under meta's photoBase (a link only), preview image preferred
        meta = self.read("meta.json")["providers"]
        self.assertEqual(meta["us"]["photoBase"], "https://cdn.recreation.gov/")
        self.assertEqual(meta["ca"]["photoBase"], "https://www.reservecalifornia.com/images/")
        self.assertTrue(a03["photo"].startswith("public/") and a03["photo"].endswith((".webp", ".jpg", ".jpeg", ".png")))
        with_photo = sum(1 for r in rows.values() if r["photo"])
        self.assertGreater(with_photo, len(rows) // 2)
        gf01 = dict(zip(webexport.SITE_COLUMNS, self.read("ca/sites/CA.json")["campgrounds"]["797"][0]))
        self.assertEqual(gf01["photo"], "California/ParkImages/Units/46876.jpg")
        self.assertIsNone(a03["mapX"])                            # recreation.gov: real coordinates instead
        self.assertIn("Capacity/Size Rating", webexport.SITE_COLUMNS)
        ca = self.read("ca/sites/CA.json")["campgrounds"]
        self.assertEqual(len(ca["453"]), 24)                      # non-web-bookable units excluded
        bidwell = dict(zip(webexport.SITE_COLUMNS, ca["797"][0]))
        self.assertEqual((bidwell["Max Vehicle Length"], bidwell["fit"]), (40, 40))
        self.assertIsNone(bidwell["Driveway Length"])

    def test_site_coordinates(self):
        """recreation.gov sites carry their own position (step 3's site map); ReserveCalifornia's are None."""
        self.export()
        us = self.read("us/sites/CA.json")
        lat, lon = us["columns"].index("lat"), us["columns"].index("lon")
        rows = us["campgrounds"]["234039"]
        self.assertTrue(all(isinstance(r[lat], float) and isinstance(r[lon], float) for r in rows))
        self.assertTrue(all(40.5 < r[lat] < 40.56 and -121.6 < r[lon] < -121.54 for r in rows))  # Manzanita Lake
        self.assertGreater(len({(r[lat], r[lon]) for r in rows}), len(rows) * 0.9)              # one point per site
        self.assertTrue(all(len(str(r[lat]).split(".")[1]) <= 5 for r in rows))                 # ~1 m precision
        pos = us["columns"].index("pos")  # null = official position; "est" / "manual" from sitepos
        self.assertTrue(all(r[pos] in (None, "est", "manual") for t in us["campgrounds"].values() for r in t))
        self.assertTrue(all(r[pos] is None for r in rows))
        ca = self.read("ca/sites/CA.json")
        self.assertTrue(all(r[lat] is None and r[lon] is None for t in ca["campgrounds"].values() for r in t))

    def test_catalog_counts_and_lengths(self):
        self.export()
        ca = {r[0]: r for r in self.read("ca/catalog.json")["rows"]}
        ix = {c: i for i, c in enumerate(webexport.CATALOG_COLUMNS)}
        self.assertEqual(ca["797"][ix["sites"]], 31)
        self.assertEqual(ca["797"][ix["lengths"]], [[40, 31]])
        self.assertEqual(ca["1119"][ix["name"]], "Millerton Lake SRA - Rocky Point and Mono Loops (sites 1-37)")
        us = {r[0]: r for r in self.read("us/catalog.json")["rows"]}
        self.assertEqual(us["232805"][ix["lengths"]], [[40, 7], [30, 10], [20, 4], [15, 2]])

    def test_catalog_rv_counts(self):
        """feat-6: rvSites / rvLengths count only sites that may take RVs (same rule as the sites' rv column)."""
        self.export()
        ix = {c: i for i, c in enumerate(webexport.CATALOG_COLUMNS)}
        for p in ("us", "ca"):
            sites = self.read(f"{p}/sites/CA.json")
            rv = webexport.SITE_COLUMNS.index("rv")
            for r in self.read(f"{p}/catalog.json")["rows"]:
                table = sites["campgrounds"].get(str(r[0]))
                if table is None:
                    self.assertIsNone(r[ix["rvSites"]], r[0])
                    continue
                self.assertEqual(r[ix["rvSites"]], sum(1 for s in table if s[rv] != "No"), r[0])
                self.assertLessEqual(sum(n for _, n in r[ix["rvLengths"]]), r[ix["rvSites"]])
        us = {r[0]: r for r in self.read("us/catalog.json")["rows"]}
        self.assertEqual((us["234039"][ix["sites"]], us["234039"][ix["rvSites"]]), (170, 134))  # tent sites left out
        self.assertEqual(us["232805"][ix["rvLengths"]], us["232805"][ix["lengths"]])           # all RV-capable
        ca = {r[0]: r for r in self.read("ca/catalog.json")["rows"]}
        self.assertEqual((ca["453"][ix["rvSites"]], ca["453"][ix["rvLengths"]]), (13, [[18, 12]]))

    def test_refreshing_one_provider_keeps_the_other(self):
        self.export()
        before = self.read("meta.json")["providers"]["us"]
        (self.tmp / "us" / "marker").write_text("x")
        self.export("--providers", "ca")
        meta = self.read("meta.json")
        self.assertEqual(meta["providers"]["us"], before)
        self.assertTrue((self.tmp / "us" / "marker").exists())
        self.export("--providers", "us")
        self.assertFalse((self.tmp / "us" / "marker").exists())  # a provider's folder is replaced whole

    def test_zip_only_us_run_skips_cooldown(self):
        with mock.patch.object(cli, "COOLDOWN_FILE", self.tmp / "cd.json"):
            for _ in range(3):  # no network involved: never refused
                code, logs = run_cli("export-web", "--providers", "us", "--zip", EXPORT_ZIP, "--out", self.tmp / "o")
                self.assertEqual(code, 0, logs)
            self.assertFalse((self.tmp / "cd.json").exists())

    def test_real_run_uses_cooldown(self):
        with mock.patch.object(cli, "COOLDOWN_FILE", self.tmp / "cd.json"), \
                mock.patch("campinfo.cli.Client", side_effect=RuntimeError("stop before any request")):
            with self.assertRaises(RuntimeError):
                run_cli("export-web", "--providers", "ca", "--out", self.tmp / "o")
            code, logs = run_cli("export-web", "--providers", "ca", "--out", self.tmp / "o")
        self.assertEqual(code, 2)
        self.assertIn("cooldown", logs[-1])


class TestRvAllowed(TmpDirTest):
    def test_rules(self):
        from campinfo.rv import rv_allowed
        cases = [
            ("TENT ONLY NONELECTRIC", ["Trailer", "Tent"], "No"),   # type wins over equipment
            ("WALK TO", [], "No"), ("HIKE TO", [], "No"), ("BOAT IN", [], "No"), ("CABIN ELECTRIC", [], "No"),
            ("Tent Only - Walk-In", [], "No"), ("Hike in Campsite", [], "No"), ("Group Day Use", [], "No"),
            ("Environmental Campsite", [], "No"), ("Yurt (4 ppl)", [], "No"), ("GROUP PICNIC AREA", [], "No"),
            ("STANDARD NONELECTRIC", ["Tent", "RV", "Trailer"], "Yes"),
            ("STANDARD NONELECTRIC", ["POP UP", "Tent"], "Yes"),
            ("STANDARD NONELECTRIC", ["Tent", "CAR", "VEHICLE"], "Yes"),  # STANDARD takes RVs regardless
            ("STANDARD NONELECTRIC", [], "Yes"),
            ("Designated Campsite", ["Tent", "CAR"], "No"),   # unclear type: equipment decides
            ("Zone", ["RV"], "Yes"), ("Zone", [], ""),
            ("Primitive Campsite", [], ""), ("Off Road Vehicle Campsite", [], ""),
            ("EQUESTRIAN NONELECTRIC", ["Horse", "Trailer"], "Yes"),
            ("Hook Up (E/W/S) Campsite", [], "Yes"), ("RV ELECTRIC", [], "Yes"),
        ]
        for site_type, equipment, want in cases:
            self.assertEqual(rv_allowed(site_type, equipment), want, (site_type, equipment))

    def test_exported_column(self):
        run_cli("export-web", "--local", "--out", self.tmp)
        us = json.loads((self.tmp / "us" / "sites" / "CA.json").read_text())
        i, t = us["columns"].index("rv"), us["columns"].index("type")
        by_type = {}
        for rows in us["campgrounds"].values():
            for r in rows:
                by_type.setdefault(r[t], set()).add(r[i])
        self.assertEqual(by_type["TENT ONLY NONELECTRIC"], {"No"})
        self.assertIn("Yes", by_type["STANDARD NONELECTRIC"])


class TestNoNonFiniteNumbers(TmpDirTest):
    def test_num_drops_non_finite(self):
        self.assertEqual([webexport._num(v) for v in ("40", "27.5", "NaN", "inf", "-Infinity", "Paved", None)],
                         [40, 27.5, None, None, None, "Paved", None])

    def test_writer_refuses_nan(self):
        with self.assertRaises(ValueError):
            webexport._write(self.tmp / "x.json", {"v": float("nan")})

    def test_exported_files_are_strict_json(self):
        run_cli("export-web", "--local", "--out", self.tmp)
        strict = lambda s: json.loads(s, parse_constant=lambda c: (_ for _ in ()).throw(ValueError(c)))
        for f in self.tmp.rglob("*.json"):
            strict(f.read_text())  # NaN / Infinity would raise


class TestSitePositionsFromOldRecords(TmpDirTest):
    """recreation.gov re-creates some sites under a new id without a position; the old record (now MANAGEMENT)
    keeps it. sites_from_export takes the position from a same-named record when they agree on one point."""

    def test_position_borrowed_only_when_unambiguous(self):
        import csv, io, zipfile
        from campinfo.providers import recgov

        def table(rows):
            out = io.StringIO()
            w = csv.DictWriter(out, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)
            return out.getvalue()

        site = lambda cid, name, typ, lat, lon: {"CampsiteID": cid, "FacilityID": "1", "CampsiteName": name,
                                                 "CampsiteType": typ, "TypeOfUse": "", "Loop": "A",
                                                 "CampsiteAccessible": "", "CampsiteLongitude": lon,
                                                 "CampsiteLatitude": lat, "CreatedDate": "", "LastUpdatedDate": ""}
        path = self.tmp / "x.zip"
        with zipfile.ZipFile(path, "w") as z:
            z.writestr("Facilities_API_v1.csv", table([{"FacilityID": "1", "FacilityName": "Test",
                                                        "FacilityTypeDescription": "Campground"}]))
            z.writestr("Campsites_API_v1.csv", table([
                site("10", "001", "STANDARD NONELECTRIC", "39.1", "-120.1"),     # has its own
                site("11", "002", "STANDARD NONELECTRIC", "0.000000", "0.000000"),  # re-created, no position
                site("90", "002", "MANAGEMENT", "39.2", "-120.2"),               # old record keeps it
                site("12", "003", "STANDARD NONELECTRIC", "0", "0"),
                site("91", "003", "MANAGEMENT", "39.3", "-120.3"),               # two old records disagree:
                site("92", "003", "MANAGEMENT", "39.4", "-120.4"),               # don't guess
                site("13", "004", "STANDARD NONELECTRIC", "", ""),               # nothing to borrow
                site("93", "HOST", "MANAGEMENT", "39.5", "-120.5"),              # a real staff site: kept
            ]))
            z.writestr("CampsiteAttributes_API_v1.csv", "EntityID,EntityType,AttributeID,AttributeName,AttributeValue\n")
            z.writestr("PermittedEquipment_API_v1.csv", "CampsiteID,EquipmentName,MaxLength\n")
        sites = recgov.sites_from_export(path, [])["1"]
        got = {s.site: (s.lat, s.lon) for s in sites if s.bookable}
        self.assertEqual(got, {"001": (39.1, -120.1), "002": (39.2, -120.2), "003": (None, None), "004": (None, None)})
        # old records duplicating a bookable site's name are dropped; other staff sites stay, not bookable
        self.assertEqual([(s.site, s.lat, s.lon) for s in sites if not s.bookable], [("HOST", 39.5, -120.5)])
        # ... and reach the web export as map-only positions
        webexport.export_provider(self.tmp / "out", "us", "t", [{"id": "1", "name": "Test", "state": "CA", "lat": 39,
                                  "lon": -120, "sites": 4, "lengths": {}}], {"1": sites}, recgov.fit_length, "test")
        doc = json.loads((self.tmp / "out" / "us" / "sites" / "CA.json").read_text())
        self.assertEqual(doc["unbookable"], {"1": [["HOST", 39.5, -120.5]]})
        self.assertEqual(len(doc["campgrounds"]["1"]), 4)


class TestReserveCalMaps(TmpDirTest):
    """ReserveCalifornia has no site coordinates; its campground map image + each site's pixel position on it."""

    def test_map_image_and_pixels(self):
        code, logs = run_cli("export-web", "--local", "--providers", "ca", "--out", self.tmp)
        self.assertEqual(code, 0, logs)
        doc = json.loads((self.tmp / "ca" / "sites" / "CA.json").read_text())
        self.assertEqual(doc["maps"]["797"], "California/Facilities/LO_662_Gold_Flat_Campground_GoldFlatCampground.jpg")
        self.assertNotIn("1119", doc["maps"])                     # NoMapImage.jpg: no map
        gf01 = dict(zip(doc["columns"], doc["campgrounds"]["797"][0]))
        self.assertEqual((gf01["site"], gf01["mapX"], gf01["mapY"], gf01["lat"]), ("GF01", 328, 62, None))
        no_map = [dict(zip(doc["columns"], r)) for r in doc["campgrounds"]["1119"]]
        self.assertTrue(no_map and all(r["mapX"] is None for r in no_map))
        # hike / bike sites aren't web-bookable: drawn grey on the map, at their pixels
        self.assertEqual(doc["unbookable"]["453"], [["HB9", None, None, 150, 217], ["HB16", None, None, 134, 404]])


class TestStats(TmpDirTest):
    """meta.json's per-provider coverage stats (Settings > About the data)."""

    def test_stats(self):
        code, logs = run_cli("export-web", "--local", "--out", self.tmp)
        self.assertEqual(code, 0, logs)
        meta = json.loads((self.tmp / "meta.json").read_text())["providers"]
        us, ca = meta["us"]["stats"], meta["ca"]["stats"]
        # every bookable site falls in exactly one position bucket, and one RV verdict
        for p, s in (("us", us), ("ca", ca)):
            self.assertEqual(sum(s["positions"].values()), meta[p]["sites"], p)
            self.assertEqual(sum(s["rv"].values()), meta[p]["sites"], p)
            self.assertEqual(s["campgroundsWithSites"] + s["campgroundsNoSites"], meta[p]["campgrounds"], p)
            self.assertEqual(list(s["missing"]), webexport.STAT_ATTRIBUTES, p)
        self.assertGreater(us["positions"]["official"], 0)
        self.assertEqual(us["positions"]["mapImage"], 0)
        self.assertEqual(ca["positions"]["official"], 0)
        self.assertGreater(ca["positions"]["mapImage"], 0)
        self.assertEqual(ca["campgroundsMapImage"], 2)            # 453 and 797; 1119 has NoMapImage
        self.assertEqual(ca["photos"], meta["ca"]["sites"])        # every CA site has a photo path
        self.assertEqual(ca["missing"]["Max Vehicle Length"], 0)
        self.assertEqual(ca["missing"]["Driveway Length"], meta["ca"]["sites"])  # grid only: no details
