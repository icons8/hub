"""The runs of the schedule over a span of days (core/schedspan.py, GET /api/schedule/runs) — the calendar's data."""
import tests  # noqa: F401 — hide the machine's settings (~/.config/hub-core), see tests/__init__.py
import datetime
import json
import time
import unittest
from unittest import mock
from zoneinfo import ZoneInfo

from core import schedspan, schedule
from tests.fakes import tz
from tests.test_web import WebTest

TZ = "Europe/Paris"
DAY = 86400


def ts(text):
    return datetime.datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=ZoneInfo(TZ)).timestamp()


def job(jid="maps-1", state="active", created="2026-01-01 00:00", **spec):
    spec = {k: ts(v) if k in ("at", "start", "until") and isinstance(v, str) else v for k, v in spec.items()}
    kind = next(k for k in ("at", "cron", "every") if k in spec)
    return {"id": jid, "state": state, "kind": kind, "session": "maps", "prompt": "Check the tiles", "until": None,
            "created": ts(created), **spec}


@tz.need
class Span(unittest.TestCase):
    NOW = "2026-12-30 12:40"   # Wednesday

    def rows(self, jobs, first, last, now=None):
        out = schedspan.rows(jobs, first, last, TZ, ts(now or self.NOW))
        return {r["id"]: r for r in out["jobs"]}

    def times(self, row):
        fmt = lambda t: datetime.datetime.fromtimestamp(t, ZoneInfo(TZ)).strftime("%H:%M")  # noqa: E731
        return {d: [fmt(t) for t in slots] for d, slots in row["days"].items()}

    def test_the_kind_goes_by_the_busiest_day(self):
        for spec, want in (({"at": self.NOW}, "date"), ({"cron": "0 9 * * *"}, "daily"), ({"cron": "0 9 * * 1-5"}, "daily"),
                           ({"cron": "0 9 * * 1-4"}, "date"), ({"cron": "0 9 * * 1"}, "date"), ({"cron": "0 9 1 * *"}, "date"),
                           ({"cron": "0 9 1-7 * *"}, "date"), ({"cron": "0 9 * 1-3 *"}, "date"), ({"cron": "0 9,13,18 * * *"}, "daily"),
                           ({"cron": "0 9,12,15,18 * * *"}, "often"), ({"cron": "*/10 * * * *"}, "often"),
                           ({"cron": "0 9-17 * * 1"}, "often"), ({"every": 300}, "often"), ({"every": 6 * 3600}, "often"),
                           ({"every": 7 * 3600}, "often"), ({"every": 8 * 3600}, "daily"), ({"every": DAY}, "daily"),
                           ({"every": 2 * DAY}, "date"), ({"every": 7 * DAY}, "date")):
            self.assertEqual(schedspan.kind(job(**spec)), want, spec)

    def test_a_week_across_the_new_year_with_a_term(self):
        got = self.rows([job("maps-1", cron="30 9 * * 1,5"), job("maps-2", at="2027-01-02 23:59"),
                         job("maps-3", cron="0 8 * * *", until="2027-01-01 23:59"),
                         job("maps-4", every=2 * DAY, start="2026-12-31 07:15"), job("maps-5", at="2027-01-04 00:00")],
                        "2026-12-28", "2027-01-03")
        self.assertEqual(self.times(got["maps-1"]), {"2027-01-01": ["09:30"]})   # Monday is past: a repeat has no history
        self.assertEqual(self.times(got["maps-2"]), {"2027-01-02": ["23:59"]})
        self.assertEqual(self.times(got["maps-3"]), {"2026-12-30": ["08:00"], "2026-12-31": ["08:00"], "2027-01-01": ["08:00"]})
        self.assertEqual(got["maps-3"]["after"], [])
        self.assertEqual(self.times(got["maps-4"]), {"2026-12-31": ["07:15"], "2027-01-02": ["07:15"]})
        self.assertNotIn("maps-5", got)   # the next day's first moment is the next day's

    def test_todays_passed_runs_start_with_the_job(self):
        got = self.rows([job("old", cron="0 8,14 * * *"), job("new", cron="0 8,14 * * *", created="2026-12-30 10:00"),
                         job("late", cron="0 8 * * *", created="2026-12-30 10:00")], "2026-12-30", "2026-12-30")
        self.assertEqual(self.times(got["old"]), {"2026-12-30": ["08:00", "14:00"]})
        self.assertEqual(self.times(got["new"]), {"2026-12-30": ["14:00"]})
        self.assertNotIn("late", got)

    def test_what_the_calendar_leaves_out(self):
        wait = {"prompt": "[waiting for reply] the tiles. Check now", "at": "2026-12-30 13:00"}
        jobs = [job("fired", state="done", at="2026-12-29 10:00", last_slot=ts("2026-12-29 10:00")),
                job("paused", state="paused", cron="0 9 * * *"), job("ended", state="expired", cron="0 9 * * *"),
                job("gone", state="removed", at="2026-12-30 15:00"), job("maps-wait-ab12-1", wait="the tiles", **wait),
                job("never", cron="0 9 30 2 *")]
        st = {"schedule": {j["id"]: j for j in jobs}, "owner": {"tz": TZ}}
        kept, zone = schedspan.picked(st)
        self.assertEqual(([j["id"] for j in kept], zone), (["fired", "never"], TZ))
        got = self.rows(kept, "2026-12-28", "2027-01-03")
        self.assertEqual(self.times(got["fired"]), {"2026-12-29": ["10:00"]})
        self.assertNotIn("never", got)

    def test_days_of_23_and_25_hours(self):
        spring = self.rows([job("hourly", cron="0 * * * *"), job("night", cron="30 2 * * *"), job("late", cron="30 23 * * *")],
                           "2027-03-27", "2027-03-29", now="2027-03-26 12:00")
        self.assertEqual(self.times(spring["late"]), {f"2027-03-{d}": ["23:30"] for d in (27, 28, 29)})
        self.assertEqual(self.times(spring["hourly"]), {f"2027-03-{d}": ["00:00"] for d in (27, 28, 29)})
        self.assertEqual(self.times(spring["night"])["2027-03-28"], ["03:30"])   # as the clock fires it: past the gap
        edges = [schedspan.midnight(datetime.date(2027, 3, 28), TZ), schedspan.midnight(datetime.date(2027, 3, 29), TZ)]
        self.assertEqual(edges[1] - edges[0], 23 * 3600)
        autumn = self.rows([job("night", cron="30 2 * * *"), job("thrice", every=8 * 3600, start="2026-10-24 00:00")],
                           "2026-10-25", "2026-10-25", now="2026-10-24 12:00")
        self.assertEqual(self.times(autumn["night"]), {"2026-10-25": ["02:30"]})   # once, not on both passes
        self.assertEqual(self.times(autumn["thrice"]), {"2026-10-25": ["00:00", "07:00", "15:00", "23:00"]})   # the 25-hour day

    def test_often_gives_the_first_run_of_a_day_and_five_after_the_first(self):
        got = self.rows([job("ten", cron="*/10 9-10 * * *"), job("day", cron="0 9 * * *")], "2027-01-01", "2027-01-02")
        self.assertEqual(self.times(got["ten"]), {"2027-01-01": ["09:00"], "2027-01-02": ["09:00"]})
        self.assertEqual(got["ten"]["after"], [ts(f"2027-01-01 09:{m}0") for m in range(1, 6)])
        self.assertEqual(got["day"]["after"], [ts(f"2027-01-0{d} 09:00") for d in range(3, 8)])

    def test_the_first_run_ahead_is_the_jobs_next(self):
        now = ts(self.NOW)
        jobs = [job(f"maps-{i}", **s) for i, s in enumerate((
            {"cron": "15 10 * * 1-5"}, {"cron": "0 9 1 * 1"}, {"cron": "0 */7 * * *"}, {"every": DAY, "start": "2026-12-20 18:05"},
            {"every": 3 * DAY, "start": "2027-01-02 06:00"}, {"at": "2026-12-31 05:30"}, {"cron": "45 12 * * *", "until": "2026-12-30 12:44"}))]
        got = self.rows(jobs, "2026-12-30", "2027-01-09")
        for j in jobs:
            row = got.get(j["id"])
            slots = [] if row is None else sorted({*(s for d in row["days"].values() for s in d), *row["after"]})
            ahead = next((s for s in slots if s > now), None)
            if row and row["kind"] == "often":   # today's row is its first run of the day: the page takes `next` itself
                continue
            self.assertEqual(ahead, schedule.next_due(j, now, TZ), j)

    def test_limits(self):
        for first, last in (("2026-12-30", "2026-12-29"), ("2026-12-01", "2027-01-12"), ("", ""), ("2026-02-30", "2026-03-01"),
                            ("20261230", "20261230"), ("1999-12-31", "2000-01-01"), ("9999-12-31", "9999-12-31")):
            with self.assertRaises(schedspan.Bad, msg=(first, last)):
                schedspan.span(first, last)
        self.assertEqual(len(schedspan.span("2026-12-01", "2027-01-11")), 42)
        with mock.patch.object(schedspan, "MAX_SLOTS", 5):
            got = self.rows([job(f"maps-{i}", cron="0 9,13,18 * * *") for i in range(3)], "2027-01-01", "2027-01-02")
        self.assertEqual([len(r["days"]["2027-01-01"]) for r in got.values()], [3, 1, 1])


class Route(WebTest):
    def test_the_route(self):
        self.seed()
        at = round(time.time()) + 3600
        self.j.append("schedule.set", "maps-1", {"at": at, "session": "a", "prompt": "Check the tiles", "channel": "cli", "owner": True})
        self.j.append("schedule.set", "maps-2", {"every": "1d", "session": "a", "prompt": "Look at the map", "channel": "cli", "owner": True})
        self.settle()
        day = lambda t: datetime.datetime.fromtimestamp(t, datetime.timezone.utc).date()  # noqa: E731
        first, last = day(at - DAY), day(at + DAY)
        status, body = self.req("GET", f"/api/schedule/runs?from={first}&to={last}")
        got = json.loads(body)
        self.assertEqual(status, 200)
        self.assertEqual({j["id"]: j["kind"] for j in got["jobs"]}, {"maps-1": "date", "maps-2": "daily"})
        self.assertEqual([s for d in got["jobs"][0]["days"].values() for s in d], [at])
        for wrong in ("", f"?from={last}&to={first}", "?from=2026-01-01&to=2027-01-01", "?from=today&to=today"):
            self.assertEqual(self.req("GET", "/api/schedule/runs" + wrong)[0], 400, wrong)


def load_tests(loader, standard, pattern):
    """Only its own tests: a WebTest subclass would otherwise run all of WebTest's too (they run in their own module)."""
    own = sorted(n for n in vars(Route) if n.startswith("test_"))
    return unittest.TestSuite([loader.loadTestsFromTestCase(Span), *(Route(n) for n in own)])


if __name__ == "__main__":
    unittest.main()
