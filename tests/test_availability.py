"""Stay dates, availability from both providers, the CLI flags, and the run cooldown."""
import datetime
import json
import unittest
from unittest import mock

from campinfo import availability as av, cli
from campinfo.http import Client
from campinfo.mock_server import MockServer
from campinfo.providers import recgov, reservecal

from .helpers import EXAMPLES, TmpDirTest, read_rows, run_cli

D = datetime.date
STATUSES = {av.AVAILABLE, av.RESERVED, av.WALK_IN, av.NOT_RESERVABLE, av.NOT_YET_RELEASED, av.CLOSED,
            av.UNAVAILABLE, av.LOTTERY}


def soon(days):
    return datetime.date.today() + datetime.timedelta(days=days)


class TestStay(unittest.TestCase):
    def test_nights_exclude_departure_day(self):
        stay = av.parse_stay("2027-06-29", "2027-07-02", today=D(2027, 1, 1))
        self.assertEqual(stay.nights, [D(2027, 6, 29), D(2027, 6, 30), D(2027, 7, 1)])
        self.assertEqual(stay.last_night, D(2027, 7, 1))
        self.assertEqual(stay.months(), [D(2027, 6, 1), D(2027, 7, 1)])

    def test_bad_stays(self):
        today = D(2027, 1, 1)
        for a, d in [("2027-06-12", "2027-06-12"), ("2027-06-12", "2027-06-10"), ("2026-12-01", "2026-12-03"),
                     ("2027-06-01", "2027-07-15"), ("June 12", "2027-06-14")]:
            with self.assertRaises(ValueError, msg=(a, d)):
                av.parse_stay(a, d, today=today)

    def test_summarize(self):
        stay = av.Stay(D(2027, 6, 12), D(2027, 6, 15))
        nights = {D(2027, 6, 12): av.AVAILABLE, D(2027, 6, 13): av.RESERVED, D(2027, 6, 14): av.AVAILABLE}
        self.assertEqual(av.summarize(stay, nights),
                         ("Partial", "2/3", "06-12 Available; 06-13 Reserved; 06-14 Available"))
        self.assertEqual(av.summarize(stay, {d: av.AVAILABLE for d in stay.nights})[0], "Yes")
        self.assertEqual(av.summarize(stay, {})[:2], ("No", "0/3"))  # missing nights count as unavailable

    def test_recgov_status_names(self):
        self.assertEqual([av.recgov_status(c) for c in ("Available", "NYR", "Not Reservable", "Closed", "Open",
                                                        "Not Available", "Weird New Code")],
                         [av.AVAILABLE, av.NOT_YET_RELEASED, av.NOT_RESERVABLE, av.CLOSED, av.WALK_IN,
                          av.UNAVAILABLE, "Weird New Code"])


class TestProviderAvailability(unittest.TestCase):
    def setUp(self):
        self.mock = MockServer().__enter__()
        self.client = Client(delay=0)

    def tearDown(self):
        self.mock.__exit__(None, None, None)

    def month_requests(self):
        return [r for r in self.mock.state.requests if "/availability/" in r]

    def test_recgov_real_capture(self):
        # captured Nov 2026: July 2027 was beyond the booking window
        stay = av.Stay(D(2027, 7, 10), D(2027, 7, 13))
        sites = recgov.RecGov(self.client, self.mock.url).campsites("232805", [], stay)
        statuses = {v for s in sites for v in s.availability.values()}
        self.assertTrue(statuses <= {av.NOT_YET_RELEASED, av.NOT_RESERVABLE, av.CLOSED}, statuses)
        self.assertIn(av.NOT_YET_RELEASED, statuses)
        self.assertTrue(all(set(s.availability) == set(stay.nights) for s in sites))
        self.assertEqual(len(self.month_requests()), 1)

    def test_recgov_off_season_has_no_nights(self):
        # captured Nov 2026: Manzanita Lake (Lassen) in December lists its sites with no nights at all
        stay = av.Stay(D(2026, 12, 12), D(2026, 12, 15))
        sites = recgov.RecGov(self.client, self.mock.url).campsites("234039", [], stay)
        self.assertEqual(len(sites), 170)
        self.assertEqual({v for s in sites for v in s.availability.values()}, set())
        self.assertEqual({av.summarize(stay, s.availability)[0] for s in sites}, {"No"})
        self.assertIn("Unavailable", av.summarize(stay, sites[0].availability)[2])

    def test_recgov_one_request_per_month(self):
        stay = av.Stay(soon(30).replace(day=28), soon(30).replace(day=28) + datetime.timedelta(days=6))
        recgov.RecGov(self.client, self.mock.url).campsites("234039", [], stay)
        self.assertEqual(len(self.month_requests()), 2)

    def test_recgov_ridb_backend_still_gets_availability(self):
        stay = av.Stay(soon(20), soon(22))
        sites = recgov.RecGov(self.client, self.mock.url, backend="ridb", api_key="k").campsites("232805", [], stay)
        self.assertTrue(any(s.availability for s in sites))

    def test_no_stay_no_availability_requests(self):
        sites = recgov.RecGov(self.client, self.mock.url).campsites("232805", [])
        self.assertIsNone(sites[0].availability)
        self.assertEqual(self.month_requests(), [])

    def test_reservecal_real_capture(self):
        # captured Nov 2026: Borrego Palm Canyon, nights Dec 12-14 2026 (grid EndDate = last night)
        stay = av.Stay(D(2026, 12, 12), D(2026, 12, 15))
        rc = reservecal.ReserveCal(self.client, self.mock.url)
        sites = rc.campsites("776", ["Max Vehicle Length"], stay)
        grid = json.loads((self.mock_fixtures() / "776_2026-12-12_2026-12-14.json").read_text())
        units = grid["Facility"]["Units"].values()
        expected_any_free = sum(any(sl["IsFree"] for sl in u["Slices"].values()) for u in units)
        self.assertEqual(expected_any_free, 16)
        self.assertEqual(sum(any(v == av.AVAILABLE for v in s.availability.values()) for s in sites), 16)
        site2 = next(s for s in sites if s.site == "2")
        self.assertEqual(set(site2.availability.values()), {av.RESERVED})
        self.assertTrue(all(set(s.availability) == set(stay.nights) for s in sites))

    def mock_fixtures(self):
        from campinfo.mock_server import FIXTURES
        return FIXTURES / "reservecal" / "availability"

    def test_reservecal_grid_dates(self):
        stay = av.Stay(soon(20), soon(23))
        reservecal.ReserveCal(self.client, self.mock.url).campsites("797", ["Max Vehicle Length"], stay)
        self.assertEqual(self.client.request_count, 4)  # availability comes with the grid: no extra requests

    def test_reservecal_beyond_window_not_yet_released(self):
        stay = av.Stay(soon(200), soon(202))   # mock booking window is 180 days
        sites = reservecal.ReserveCal(self.client, self.mock.url).campsites("797", ["Max Vehicle Length"], stay)
        self.assertEqual({v for s in sites for v in s.availability.values()}, {av.NOT_YET_RELEASED})

    def test_reservecal_walkin_and_statuses(self):
        stay = av.Stay(soon(20), soon(23))
        sites = reservecal.ReserveCal(self.client, self.mock.url).campsites("1119", ["Max Vehicle Length"], stay)
        values = {v for s in sites for v in s.availability.values()}
        self.assertTrue({av.AVAILABLE, av.RESERVED, av.WALK_IN} <= values <= STATUSES, values)


class TestFetchStay(TmpDirTest):
    def fetch(self, *extra, campgrounds=EXAMPLES / "campgrounds_mixed.txt"):
        out = self.tmp / "out"
        code, logs = run_cli("fetch", campgrounds, EXAMPLES / "trailer_attributes.txt", "--local", "--out", out,
                             *extra)
        return code, logs, out

    def test_stay_columns(self):
        code, logs, out = self.fetch("--arrive", soon(20).isoformat(), "--depart", soon(23).isoformat())
        self.assertEqual(code, 0, logs)
        rows = read_rows(out / "all_campsites.csv")
        self.assertEqual(list(rows[0])[-5:], ["available", "nights_free", "nights", "campsite_id", "url"])
        self.assertEqual({r["available"] for r in rows}, {"Yes", "No", "Partial"})
        self.assertTrue(all(r["nights"].count(";") == 2 for r in rows))
        self.assertTrue(any("free all 3 night(s)" in l for l in logs), logs)

    def test_available_only(self):
        code, logs, out = self.fetch("--arrive", soon(20).isoformat(), "--depart", soon(23).isoformat(),
                                     "--available-only")
        rows = read_rows(out / "all_campsites.csv")
        # how many are free depends on the date (the mock varies by night), so check shape, not a count
        self.assertTrue(rows)
        self.assertEqual({r["available"] for r in rows}, {"Yes"})
        self.assertEqual({r["provider"] for r in rows}, {"us", "ca"})
        everything = self.fetch("--arrive", soon(20).isoformat(), "--depart", soon(23).isoformat())[2]
        self.assertLess(len(rows), len(read_rows(everything / "all_campsites.csv")))

    def test_no_stay_no_columns(self):
        _, _, out = self.fetch()
        self.assertNotIn("available", read_rows(out / "all_campsites.csv")[0])

    def test_flag_errors(self):
        for args in (["--arrive", soon(5).isoformat()], ["--available-only"],
                     ["--arrive", "2020-01-01", "--depart", "2020-01-03"]):
            code, logs, _ = self.fetch(*args)
            self.assertEqual(code, 2, args)


class TestCooldown(TmpDirTest):
    def cooldown(self, now):
        return av.Cooldown(self.tmp / "cd.json", clock=lambda: now[0])

    def test_gap_doubles_then_caps(self):
        now = [1000.0]
        gaps = []
        for i in range(10):
            gaps.append(self.cooldown(now).check_and_record())
            now[0] += min(av.Cooldown.BASE * 2 ** i, av.Cooldown.CAP)  # exactly the next required gap
        self.assertEqual(gaps, [0, 30, 60, 120, 240, 480, 960, 1800, 1800, 1800])
        self.assertLess(av.Cooldown.CAP, av.Cooldown.RESET)

    def test_too_soon_is_refused_and_not_recorded(self):
        now = [1000.0]
        self.cooldown(now).check_and_record()
        now[0] += 10
        with self.assertRaises(av.CooldownError) as cm:
            self.cooldown(now).check_and_record()
        self.assertIn("wait 20s more", str(cm.exception))
        now[0] += 20  # refused attempt didn't extend the streak: 30 s after the first run is enough
        self.cooldown(now).check_and_record()

    def test_quiet_hour_resets(self):
        now = [1000.0]
        for step in (0, 30, 60, 120):
            now[0] += step
            self.cooldown(now).check_and_record()
        now[0] += av.Cooldown.RESET
        self.assertEqual(self.cooldown(now).check_and_record(), 0)
        now[0] += 31
        self.assertEqual(self.cooldown(now).check_and_record(), 30)

    def test_corrupt_state_file_is_ignored(self):
        (self.tmp / "cd.json").write_text("not json")
        self.assertEqual(self.cooldown([5.0]).check_and_record(), 0)

    def test_cli_enforces_for_real_runs_only(self):
        args = ["fetch", EXAMPLES / "campgrounds.txt", EXAMPLES / "trailer_attributes.txt", "--out", self.tmp / "o"]
        with mock.patch.object(cli, "COOLDOWN_FILE", self.tmp / "cd.json"), \
                mock.patch("campinfo.cli.Client", side_effect=RuntimeError("stop before any request")):
            with self.assertRaises(RuntimeError):
                run_cli(*args)                      # first real run: allowed (stopped before network)
            code, logs = run_cli(*args)             # immediately again: refused, nothing sent
            self.assertEqual(code, 2)
            self.assertIn("cooldown", logs[-1])
            with self.assertRaises(RuntimeError):
                run_cli(*args, "--ignore-cooldown")  # explicit override goes through
        with mock.patch.object(cli, "COOLDOWN_FILE", self.tmp / "cd.json"):
            for _ in range(3):                      # --local never counts
                code, logs = run_cli(*args, "--local")
                self.assertEqual(code, 0, logs)
