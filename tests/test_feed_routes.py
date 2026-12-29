"""Feed routes (core/routes.py): hubd keeps, as it folds, the rows an event puts into another session's feed, next to
its state; a rotation carries them, so a feed reads after it as it read before, without a hole. When the kept rows
start over (another row format or language) the feed reads below that point as on main, its own share whole, and
`hub doctor` says so."""
import tests  # noqa: F401 — ignore the machine's settings
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import history, i18n, journal, modcli, scrub, views
try:
    from core import routes
except ImportError:   # an older core: the file loads and each test fails on the missing module
    routes = None
from core.daemon import Hub
from tests.test_snapshot import NullHost

OWNER = {"channel": "web", "owner": True}


class Base(unittest.TestCase):
    def setUp(self):
        if routes is None:
            raise ImportError("cannot import name 'routes' from 'core'")
        self.dir = tempfile.mkdtemp(prefix="routes-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.path = os.path.join(self.dir, "journal.jsonl")

    def hub(self):
        return Hub(self.dir, NullHost(), registry_dir=self.dir)

    def cold(self):
        r = views.Reader()
        r.feed_all(journal.read(self.path))
        return r

    def start(self, hub, name):
        hub.record("session.requested", name, {"session_id": "s-" + name, "cwd": "/" + name, **OWNER})
        hub.record("session.started", name, {})

    def say(self, hub, name, *texts):
        for text in texts:
            hub.record("message.received", None, {"to": name, "text": text, **OWNER})

    def file(self, hub, name, path):
        """A row in name's feed that is not name's own event (journal.session_of is None)."""
        hub.record("owner.file", None, {"path": path, "caption": "x", "channel": "session", "owner": False,
                                        "sender": name})

    def busy(self, hub, n, name="b"):
        if name not in hub.state["sessions"]:
            self.start(hub, name)
        for _ in range(n):
            hub.record("turn.started", name, {"marker": None})
            hub.record("turn.stopped", name, {})

    def rotated(self, hub, times=1):
        for _ in range(times):
            hub = self.hub()   # a restart before each: the routes come back from the snapshot or the state file
            self.assertTrue(hub.rotate(hub.state))
        return hub

    @staticmethod
    def shown(r, name):
        return [it.get("text") or it.get("path") for it in r.timelines.get(name, [])]

    def assert_no_hole(self, before, after, name):
        rows = lambda r: [it["seq"] for it in r.timelines.get(name, [])]  # noqa: E731
        self.assertTrue(rows(after))
        self.assertEqual(rows(after), [s for s in rows(before) if s >= rows(after)[0]])


@mock.patch.object(journal, "PER_SESSION", 2)
@mock.patch.object(journal, "KEEP", 1)
class Floors(Base):
    def test_the_example_of_the_review_reads_the_share_and_gives_the_rest_from_the_archive(self):
        # review: p's own #10, #20, #30, #40, a kept foreign row #15, a share of 2: #20 is the last own event not
        # carried, lo is above it — the feed is [30, 40] through two rotations, "older" gives #20 and #15
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w10")
        self.file(hub, "p", "/tmp/15.png")
        self.say(hub, "p", "w20", "w30", "w40")
        self.busy(hub, 3)
        hub = self.rotated(hub, 2)
        live = self.cold().timelines["p"]
        self.assertEqual(self.shown(self.cold(), "p"), ["w30", "w40"])
        h = history.History(self.dir)
        h.build_all()
        page = h.older("p", live[0]["seq"], 1000, live, build=False)
        got = [it.get("text") or it.get("path") for it in page["items"]]
        self.assertEqual(got[-3:], ["w10", "/tmp/15.png", "w20"])

    def test_a_kept_row_inside_the_share_reads_in_its_place_through_two_rotations(self):
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1", "w2")
        self.file(hub, "p", "/tmp/in.png")
        self.say(hub, "p", "w3")
        self.busy(hub, 3)
        before = self.cold()
        hub = self.rotated(hub, 2)
        self.assertEqual(self.shown(self.cold(), "p"), ["w2", "/tmp/in.png", "w3"])
        self.assert_no_hole(before, self.cold(), "p")

    def test_an_agents_steps_after_the_share_do_not_raise_its_floor(self):
        # journal.agent_steps are no share events: a step after the share left behind would cut the share
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1", "w2", "w3")
        hub.record("turn.started", "p", {"marker": None})
        hub.record("turn.tool", "p", {"tool": "Bash", "id": "t1", "input": {"command": "ls"}})
        hub.record("turn.stopped", "p", {})
        self.busy(hub, 3)
        before = self.cold()
        self.rotated(hub)
        after = self.cold()
        self.assert_no_hole(before, after, "p")

    @mock.patch.object(journal, "PER_SESSION", 3)
    @mock.patch.object(routes, "ROWS", 1)
    def test_a_row_pushed_out_of_the_kept_ones_raises_the_feeds_floor_above_it(self):
        # a feed keeps ROWS foreign rows: the newer file pushes the older one out — inside the share of 3 (w2, w3, w4)
        # the feed starts above it, shorter than the share, without a hole
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1", "w2")
        self.file(hub, "p", "/tmp/old.png")
        self.say(hub, "p", "w3")
        self.file(hub, "p", "/tmp/new.png")
        self.say(hub, "p", "w4")
        self.busy(hub, 3)
        before = self.cold()
        self.rotated(hub, 2)
        after = self.cold()
        self.assertEqual(self.shown(after, "p"), ["w3", "/tmp/new.png", "w4"])
        self.assert_no_hole(before, after, "p")


@mock.patch.object(journal, "PER_SESSION", 2)
@mock.patch.object(journal, "KEEP", 1)
class Reset(Base):
    def test_a_reset_reads_the_feed_below_it_as_on_main_and_keeps_its_own_share(self):
        # owner decision (review round 2): after the kept rows start over, [lo, full) reads as main — a foreign row
        # of an event not carried is lost there, as on main; the own share is whole, the rows after the reset are kept
        # p's own w1..w5, the share of 2 is w4, w5: lo is above w3. The file before the reset lies in [lo, full) —
        # not kept, its event not carried; the file after it is kept
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1", "w2", "w3")
        self.file(hub, "p", "/tmp/before-reset.png")
        with mock.patch.object(history, "PARSE", history.PARSE + 1):   # another row format: the next event resets
            self.say(hub, "p", "w4")
            self.file(hub, "p", "/tmp/after-reset.png")
            self.say(hub, "p", "w5")
            self.busy(hub, 3)
            fr = hub.feeds[routes.KEY]
            self.assertEqual(fr["resets"]["parse"][0], 1)
            hub.snapshot("stop")   # the restart takes the routes from it, the reset with them
            before = self.cold()
            self.rotated(hub)
            after = self.cold()
            on_main = self.as_on_main()
        own = lambda r: [t for t in self.shown(r, "p") if t.startswith("w")]  # noqa: E731
        self.assertEqual(own(after), ["w4", "w5"])
        self.assertEqual(own(after), own(on_main))   # the own share as on main, not shorter
        self.assertNotIn("/tmp/before-reset.png", self.shown(after, "p"))   # lost as on main
        self.assertEqual(self.shown(after, "p"), ["w4", "/tmp/after-reset.png", "w5"])
        self.assertIn("/tmp/before-reset.png", self.shown(before, "p"))
        (row,) = routes.doctor_rows(fr)
        self.assertEqual(row, ("ok", i18n.t("cli.doctor.what_feeds"), i18n.t("cli.doctor.feed_resets")))

    def as_on_main(self):
        """The rotation as a core without feed routes reads it (as main): the "rotate-start" snapshot without them."""
        path = os.path.join(self.dir, "main.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            for e in journal.read(self.path):
                if e["type"] == "core.snapshot" and (e.get("data") or {}).get("why") == "rotate-start":
                    e = {**e, "data": {k: v for k, v in e["data"].items()
                                       if k not in routes.HEAD}}
                f.write(json.dumps(e) + "\n")
        r = views.Reader()
        r.feed_all(journal.read(path))
        return r

    def test_hub_doctor_says_the_rows_started_over(self):
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1")
        with mock.patch.object(history, "PARSE", history.PARSE + 1):
            self.say(hub, "p", "w2")
        hub.save_state()
        feeds = {}
        journal.load_state(self.dir, feeds=feeds)
        self.assertEqual(len(routes.doctor_rows(feeds[routes.KEY])), 1)
        rows = modcli.checks(self.dir, [sys.executable, "-c", "pass"])   # the command itself reads the saved routes
        self.assertEqual([r[0] for r in rows if r[1] == i18n.t("cli.doctor.what_feeds")], ["ok"])

    def test_a_row_that_fails_to_be_made_costs_only_its_event(self):
        hub = self.hub()
        self.start(hub, "p")
        real = views._items

        def items(st, ev):
            if ev["type"] == "owner.file":
                raise ValueError("a broken row")
            return real(st, ev)
        with mock.patch.object(views, "_items", items), mock.patch("builtins.print") as said:
            self.file(hub, "p", "/tmp/x.png")
        self.assertIn("a broken row", said.call_args[0][0])   # the log keeps the fault: hub doctor tells no details
        self.say(hub, "p", "w1")
        self.assertIsNone(hub.state.get("_rejected"))
        fr = hub.feeds[routes.KEY]
        self.assertEqual(len(fr["broken"]), 1)
        self.assertEqual(len(routes.doctor_rows(fr)), 1)
        self.assertIn("w1", self.shown(self.cold(), "p"))


@mock.patch.object(journal, "PER_SESSION", 2)
@mock.patch.object(journal, "KEEP", 1)
class Kept(Base):
    def quiet(self):
        """A quiet feed q: a row routed to it, its own words long before the tail."""
        hub = self.hub()
        self.start(hub, "q")
        self.file(hub, "q", "/tmp/routed.png")
        self.say(hub, "q", "hi")
        self.busy(hub, 5)
        return hub

    def test_the_routes_survive_a_snapshot_the_state_file_and_a_restart(self):
        for saved in (True, False):
            with self.subTest(state_file=saved):
                self.setUp()
                hub = self.quiet()
                hub.snapshot("stop")
                hub.save_state()
                if not saved:
                    os.unlink(os.path.join(self.dir, journal.STATE_FILE))
                hub = self.hub()
                self.assertEqual([r[1] for r in hub.feeds[routes.KEY]["rows"]], ["q"])
                self.rotated(hub)
                self.assertEqual(self.shown(self.cold(), "q"), ["/tmp/routed.png", "hi"])

    def test_a_row_without_its_event_reads_once_through_a_restart_without_the_state_file_and_a_rotation(self):
        hub = self.rotated(self.quiet())   # q's routed row is carried without its event (alone)
        self.busy(hub, 3)
        hub.save_state()
        os.unlink(os.path.join(self.dir, journal.STATE_FILE))
        self.rotated(hub)
        self.assertEqual(self.shown(self.cold(), "q"), ["/tmp/routed.png", "hi"])

    def test_the_rows_are_out_of_the_state_the_reader_folds(self):
        # the state hubd folds is the reader's: the routes are next to it, in the snapshot's own field
        hub = self.quiet()
        hub.snapshot("stop")
        self.assertNotIn(routes.KEY, hub.state)
        snap = [e for e in journal.read(self.path) if e["type"] == "core.snapshot"][-1]
        self.assertIn("routes", snap["data"])
        self.assertNotIn(routes.KEY, snap["data"]["state"])

    def test_a_scrub_drops_the_kept_rows(self):
        hub = self.quiet()
        hub.snapshot("stop")
        snap = [e for e in journal.read(self.path) if e["type"] == "core.snapshot"][-1]
        self.assertIn("routes", snap["data"])
        self.assertNotIn("routes", scrub.clean(json.loads(json.dumps(snap)))["data"])

    def test_a_scrubbed_carry_reads_its_feeds_as_on_main(self):
        # a scrub drops a carry's kept rows and floors (core/scrub.py): the feeds read as main reads the carry, each
        # one's own share whole
        hub = self.rotated(self.quiet())
        self.busy(hub, 1)
        before, evs = self.cold(), self.events()
        with open(self.path, "w", encoding="utf-8") as f:
            for e in evs:
                f.write(json.dumps(scrub.clean(e) or e) + "\n")
        after, on_main = self.cold(), Reset.as_on_main(self)
        for name in ("q", "b"):
            self.assertEqual(self.shown(after, name), self.shown(on_main, name))
        self.assertIn("hi", self.shown(after, "q"))
        self.assertEqual(self.shown(after, "b"), self.shown(before, "b"))

    def events(self):
        evs = journal.read(self.path)
        self.assertEqual(evs[0]["data"]["why"], "rotate-start")
        self.assertIn("lo", evs[0]["data"])
        return evs


@mock.patch.object(journal, "PER_SESSION", 2)
@mock.patch.object(journal, "KEEP", 1)
class Read(Base):
    """How a reader takes a carry it cannot fold as hubd did."""

    def test_a_carry_of_another_language_reads_as_an_older_core(self):
        # review round 4: a reader outside a session's process (no HUB_SESSION) in another language than the carry's
        # dropped the rows of every live feed down to the "rotate" snapshot, until the next rotation
        self.addCleanup(i18n.use, i18n.current())
        with mock.patch.dict(os.environ):
            os.environ.pop("HUB_SESSION", None)
            i18n.use("ru")
            hub = self.rotated(self.quiet())
            self.busy(hub, 1)
            i18n.use("en")
            after, on_main = self.cold(), Reset.as_on_main(self)
        self.assertIn("hi", self.shown(after, "q"))
        for name in ("q", "b"):
            self.assertEqual(self.shown(after, name), self.shown(on_main, name))

    def test_a_kept_row_goes_into_its_feed_when_the_base_refuses_its_event(self):
        # review round 4: the reader folds a carried event on the carry's older base; when the base refuses it the
        # row hubd kept for it was not placed - a hole in the live feed
        self.rotated(self.quiet())
        seq = next(e["seq"] for e in journal.read(self.path) if e["type"] == "owner.file")
        reduce = views.reducer.reduce

        def refusing(state, event, known=None):
            got = reduce(state, event, known)
            return (state, [], "refused here") if event["seq"] == seq else got
        with mock.patch.object(views.reducer, "reduce", refusing):
            after = self.cold()
        self.assertEqual(self.shown(after, "q"), ["/tmp/routed.png", "hi"])

    def quiet(self):
        return Kept.quiet(self)

    @mock.patch.object(routes, "ROWS", 2)
    def test_a_renamed_feed_counts_its_kept_rows_under_its_new_name(self):
        # review round 4: the rename moved the feed's counts to the new name while its kept rows kept the old one, so
        # the newest rows went first and, with none under the new name, every later event of the feed broke
        hub = self.hub()
        self.start(hub, "q")
        for i in range(3):
            self.file(hub, "q", f"/tmp/a{i}.png")
        hub.record("session.renamed", "q", {"to": "q2", **OWNER})
        self.assertIn("q2", hub.state["sessions"])
        for i in range(3):
            self.file(hub, "q2", f"/tmp/b{i}.png")
        fr = hub.feeds[routes.KEY]
        self.assertEqual(fr["broken"], [])
        self.assertEqual([r[2]["path"] for r in fr["rows"]], ["/tmp/b1.png", "/tmp/b2.png"])
        self.assertEqual(fr["feeds"]["q2"]["n"], 2)


class Doctor(Base):
    def test_hub_doctor_has_no_feed_line_without_resets(self):
        self.assertEqual(routes.doctor_rows(routes.fresh(1)), [])
        self.assertEqual(routes.doctor_rows(None), [])

    def in_language(self, hub, lang, text):
        """The hub's language changes: the next event resets the kept rows."""
        with mock.patch.object(routes, "_lang", lambda: lang):
            self.say(hub, "p", text)
            hub.save_state()

    def rotate(self, hub, lang):
        """The rotation as hubd does it on the fly, and the state file it saves after."""
        with mock.patch.object(routes, "_lang", lambda: lang):
            hub.journal_settings = lambda: {}
            hub.too_big = lambda size: True
            hub.rotate_if_big()
        self.assertTrue(journal.archives(self.dir))
        return hub.feeds[routes.KEY]

    def test_hub_doctor_tells_a_reset_until_the_next_rotation_and_a_new_one_again(self):
        hub = self.hub()
        self.start(hub, "p")
        self.say(hub, "p", "w1")
        self.in_language(hub, "de", "w2")
        self.assertEqual(len(routes.doctor(self.dir)), 1)
        hub.feeds[routes.KEY]["broken"] = [hub.state["seq"]]
        fr = self.rotate(hub, "de")
        self.assertEqual((fr["resets"], fr["broken"]), ({}, []))   # the state file is cleaned too
        self.assertEqual(routes.doctor(self.dir), [])
        self.in_language(hub, "fr", "w3")
        self.assertEqual(len(routes.doctor(self.dir)), 1)

    def test_the_counts_an_older_core_left_through_a_rotation_are_not_told(self):
        hub = self.hub()
        self.start(hub, "p")
        self.in_language(hub, "de", "w1")
        old = json.loads(json.dumps(hub.feeds[routes.KEY]))
        self.assertTrue(old["resets"])
        fr = self.rotate(hub, "de")
        fr.update(resets=old["resets"], broken=[old["resets"]["lang"][1]])   # as an older core carried them on
        hub.save_state()
        self.assertEqual(routes.doctor(self.dir), [])
        fr["broken"].append(hub.state["seq"] + 1)
        self.say(hub, "p", "w2")   # an event of this journal whose rows failed
        hub.save_state()
        self.assertEqual(len(routes.doctor(self.dir)), 1)


if __name__ == "__main__":
    unittest.main()
