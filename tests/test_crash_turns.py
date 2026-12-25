"""A core that crashes soon after every start told a session to continue after each of them (a colleague's hub: 268 crashes
in a night, 238 turns of one session). The turn began on the core's own "the hub stopped and cut off your turn", the next
crash cut it, and the next start told the session again: a model turn per crash, with no work in it. Now a continuation
cut within minutes of its start is not repeated at once: the next one waits in the queue until the core has stood for
cutturn.SETTLE, and the crashes meanwhile add none. A single restart or crash goes as before."""
import tests  # noqa: F401 — keeps the machine's settings out
import copy
import os
import tempfile
import unittest

import platforms
from core import cutturn, daemon, journal, reducer, startsnap
from modules.watch import watch
from tests.test_snapshot import NullHost

OWNER = {"channel": "web", "owner": True}
FROM_A = {"channel": "session", "owner": False, "sender": "a"}


class Hub(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.now, self.actions = reducer.empty(), 0, 1000.0, []
        for name, kind in (("hub", "hub"), ("a", None), ("pe", None)):
            self.ev("session.requested", name, cwd="/w", session_id=f"s-{name}", kind=kind, **OWNER)
            self.ev("session.started", name)

    def ev(self, type, entity=None, **data):
        self.seq, self.now = self.seq + 1, self.now + 1
        self.st, self.actions, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.now, "type": type,
                                                              "entity": entity, "data": data})
        return why

    def to_pe(self, *states):
        return [m for m in self.st["messages"].values()
                if m["session"] == "pe" and (not states or m["state"] in states)]

    def start(self, crash=True):
        """The core's start after a crash (or a restart): its fact, then the lost session and its new process."""
        self.ev("core.started", None, pid=1)
        self.ev("session.exited", "pe", why="reconcile", **({"crash": True} if crash else {}))
        self.ev("session.started", "pe")

    def read(self):
        """The session takes what was typed to it: each is a turn of the model."""
        typed = self.to_pe("typing")
        for m in typed:
            self.ev("turn.started", "pe", marker=m["id"], prompt_head=m["text"][:80])
        return len(typed)

    def stands(self):
        """The core lives on until its timers are due: hubd writes timer.fired by them."""
        for due, name, attempt in reducer.pending_timers(self.st, self.now):
            if name == cutturn.TIMER:
                self.now = max(self.now, due)
                self.ev("timer.fired", name, attempt=attempt, n=attempt)

    def crash_loop(self, times):
        turns = 0
        for _ in range(times):
            self.start()
            turns += self.read()
            self.now += 60
        return turns


class CrashTurns(Hub):
    def test_a_crash_loop_costs_one_turn_not_one_per_start(self):
        self.ev("message.received", None, to="pe", text="draw the map", **OWNER)
        words = self.to_pe("typing")[0]["id"]
        self.read()
        self.assertEqual(self.crash_loop(30), 1)
        (waits,) = self.to_pe("queued")             # the cut work is not forgotten …
        self.assertEqual(waits["re"], words)
        self.stands()                               # … the core has stood: the session is told once
        self.assertEqual([m["id"] for m in self.to_pe("typing")], [waits["id"]])
        self.assertIn("cut off your turn", waits["text"])
        self.assertEqual(self.read(), 1)
        self.ev("turn.stopped", "pe")
        self.ev("turn.result", "pe", text="the map is drawn", turns=1)
        self.assertEqual(self.to_pe("queued", "typing"), [])
        self.assertNotIn(cutturn.TIMER, [name for _, name, _ in reducer.pending_timers(self.st, self.now)])

    def test_every_life_counts_from_its_own_start(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        self.assertEqual([due for due, name, _ in reducer.pending_timers(self.st, self.now) if name == cutturn.TIMER],
                         [self.st["started"] + cutturn.SETTLE])

    def test_the_owners_words_do_not_wait(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(5)
        self.ev("message.received", None, to="pe", text="what is going on?", **OWNER)
        self.assertEqual([m["text"] for m in self.to_pe("typing")], ["what is going on?"])

    def test_work_cut_in_the_loop_is_continued_and_the_waiting_ones_do_not_pile_up(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        for i in range(4):   # a neighbour's letters: each one's turn is cut, and so is its continuation
            self.ev("message.received", None, to="pe", text=f"letter {i}", **FROM_A)
            self.assertEqual(self.read(), 1)
            self.assertEqual(self.crash_loop(3), 1)   # that work was real: told at once, and once
        self.assertEqual(len(self.to_pe("queued")), 1)

    def test_a_waiting_one_for_another_matter_is_its_own(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        self.ev("message.received", None, to="pe", text="draw the map", **OWNER)
        words = self.to_pe("typing")[0]["id"]
        self.read()
        self.crash_loop(3)
        self.assertEqual([m.get("re") for m in self.to_pe("queued")], [None, words])

    def test_a_waiting_one_in_another_chain_is_its_own(self):
        # a neighbour's letter on the owner's request: the result goes where he asked, so the old line does not stand for it
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        self.ev("message.received", None, to="a", text="ask pe for the map", **OWNER)
        (asked,) = [m["id"] for m in self.st["messages"].values() if m["session"] == "a"]
        self.ev("turn.started", "a", marker=asked)
        self.ev("message.received", None, to="pe", text="the map, please", **FROM_A)
        self.read()
        self.crash_loop(3)
        self.assertEqual([m.get("root") for m in self.to_pe("queued")], [None, asked])

    def free_with_one_waiting(self):
        """The core stands for a minute, pe is free after the owner's question, its continuation still waits."""
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        self.ev("message.received", None, to="pe", text="what is going on?", **OWNER)
        self.read()

    def done(self, **result):
        self.ev("turn.stopped", "pe")
        self.ev("turn.result", "pe", **{"text": "all is well", "turns": 1, **result})

    def test_it_does_not_cut_background_work_with_a_relaunch(self):
        self.free_with_one_waiting()
        self.ev("session.background", "pe", tasks=[{"id": "b1", "kind": "bash", "title": "serve the map"}])
        self.done()
        self.st["sessions"]["pe"]["dirty"] = True   # a new tool: the relaunch waits for the background work
        self.ev("owner.seen", "pe", **OWNER)
        self.assertEqual([a["do"] for a in self.actions if a.get("session") == "pe"], [])
        self.assertEqual(list(self.st["sessions"]["pe"]["background"]), ["b1"])

    def test_it_does_not_hold_the_owners_send_now(self):
        self.free_with_one_waiting()
        self.ev("message.received", None, to="pe", text="the tiles moved", fyi=True, **FROM_A)
        self.done()
        self.assertIsNone(self.ev("message.fyi_now", "pe", **OWNER))
        self.assertEqual([m.get("fyi_now") for m in self.to_pe("typing")], [True])

    def test_it_does_not_hold_the_continuation_of_a_turn_the_network_cut(self):
        self.free_with_one_waiting()
        self.done(is_error=True, text="API Error: Unable to connect to API (ConnectionRefused)")
        self.assertIn(reducer.NET_TIMER + "pe", [name for _, name, _ in reducer.pending_timers(self.st, self.now)])
        self.ev("timer.fired", reducer.NET_TIMER + "pe")
        (told,) = self.to_pe("typing")
        self.assertIsNotNone(told["re"])

    def test_the_owners_words_inside_the_continuation_make_it_real_work(self):
        self.ev("turn.started", "pe", marker=None)
        self.start()
        self.read()
        self.ev("message.received", None, to="pe", text="and the legend", now=True, **OWNER)
        (words,) = [m for m in self.to_pe() if m["text"] == "and the legend"]
        self.ev("turn.started", "pe", marker=words["id"])
        self.start()
        self.assertEqual(len(self.to_pe("typing")), 1)

    def test_words_inserted_and_not_reported_by_the_session_are_real_work_too(self):
        for notice in (True, False):   # a notice with no marker came after them, or no turn took them yet
            with self.subTest(notice=notice):
                self.setUp()
                self.ev("turn.started", "pe", marker=None)
                self.start()
                self.read()
                self.ev("message.received", None, to="pe", text="and the legend", now=True, **OWNER)
                if notice:
                    (words,) = [m for m in self.to_pe() if m["text"] == "and the legend"]
                    self.ev("turn.started", "pe", marker=words["id"])
                    self.ev("turn.started", "pe", marker=None)
                self.start()
                self.assertEqual(len(self.to_pe("typing")), 1)
                self.assertEqual([m for m in self.to_pe("queued") if m.get("settle")], [])

    def test_the_owner_sends_the_waiting_one_now(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        (waits,) = self.to_pe("queued")
        self.assertIsNone(self.ev("message.routed", waits["id"], route="now", **OWNER))
        self.assertEqual([m["id"] for m in self.to_pe("typing")], [waits["id"]])

    def test_a_rename_asked_for_in_a_turn_is_not_lost(self):
        self.free_with_one_waiting()
        self.assertIsNone(self.ev("session.renamed", "pe", to="maps", **OWNER))
        self.done()
        self.assertIn("maps", self.st["sessions"])
        self.assertEqual([m["session"] for m in self.st["messages"].values() if m.get("settle") is True], ["maps"])

    def test_background_started_by_the_continuation(self):
        self.ev("turn.started", "pe", marker=None)
        self.start()
        self.read()
        self.ev("session.background", "pe", tasks=[{"id": "b1", "kind": "bash", "title": "serve the map"}])
        self.ev("turn.stopped", "pe")
        self.ev("turn.result", "pe", text="serving again", turns=1)
        self.start()
        self.assertEqual(self.to_pe("typing"), [])
        (waits,) = self.to_pe("queued")
        self.assertIn("serve the map", waits["text"])

    def test_a_single_crash_and_a_single_restart_go_as_before(self):
        for crash in (True, False):
            self.ev("turn.started", "pe", marker=None)
            self.start(crash)
            (told,) = self.to_pe("typing")
            self.assertNotIn("settle", told)
            self.read()
            self.ev("turn.stopped", "pe")
            self.ev("turn.result", "pe", text="done", turns=1)

    def test_a_continuation_that_worked_long_is_continued_at_once(self):
        self.ev("turn.started", "pe", marker=None)
        self.start()
        self.read()
        self.now += cutturn.SETTLE
        self.start()
        self.assertEqual(len(self.to_pe("typing")), 1)

    def test_a_restart_asked_for_is_no_crash(self):
        self.ev("turn.started", "pe", marker=None)
        self.start()
        self.read()
        self.start(crash=False)
        self.assertEqual(len(self.to_pe("typing")), 1)

    def test_the_timer_fires_once_for_a_busy_session(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        self.ev("turn.started", "pe", marker=None)   # it works when the term is up: the line goes after its turn
        self.stands()
        self.assertNotIn(cutturn.TIMER, [name for _, name, _ in reducer.pending_timers(self.st, self.now)])
        self.assertEqual(len(self.to_pe("queued")), 1)
        self.ev("turn.stopped", "pe")
        self.ev("turn.result", "pe", text="done", turns=1)
        self.assertEqual(len(self.to_pe("typing")), 1)

    def test_a_journal_of_an_earlier_core_folds_to_the_same_turns(self):
        # it typed each one at once: the turn on a line that waits here takes it all the same
        self.ev("turn.started", "pe", marker=None)
        for _ in range(4):
            self.start()
            (last,) = self.to_pe("queued", "typing")
            self.ev("turn.started", "pe", marker=last["id"])
        self.assertEqual([m["state"] for m in self.to_pe()], ["delivered"] * 4)
        self.assertNotIn(cutturn.TIMER, [name for _, name, _ in reducer.pending_timers(self.st, self.now)])


class Watchdog(Hub):
    """The watchdog does not take the waiting line for one that got stuck."""

    def said(self, w):
        told = []
        w.emit = lambda name, now, data: told.append(data["kind"])
        w.facts(self.now)
        return told

    def watcher(self):
        w = watch.Watcher.__new__(watch.Watcher)
        w.told, w.cut, w.bugs = {}, {"pe": self.now}, []
        w.core_waits = lambda mid: True
        w.state = self.st
        return w

    def test_no_alarm_while_it_waits_nor_as_it_is_typed(self):
        self.ev("turn.started", "pe", marker=None)
        self.crash_loop(3)
        w = self.watcher()
        self.now = self.st["started"] + cutturn.SETTLE - 5
        w.cut = {"pe": self.now - watch.STALL - 60}
        self.assertEqual(self.said(w), [])
        self.stands()
        w.state = copy.deepcopy(self.st)
        self.assertEqual(self.said(w), [])
        self.now += watch.UNDELIVERED + 5   # typed and nobody took it: that is trouble again
        self.assertIn("undelivered", self.said(w))


class Host(NullHost):
    """Sessions live in the process of hubd: gone with it, up again when the next one raises them."""

    def __init__(self):
        super().__init__()
        self.up, self.typed = set(), []

    def alive(self, name):
        return name in self.up

    def spawn(self, name, *a, **kw):
        self.up.add(name)

    def type(self, name, text, *a, **kw):
        self.typed.append(text)

    def release(self, name, *a, **kw):
        self.up.discard(name)

    kill = release


class Lives(unittest.TestCase):
    """The same with hubd itself: its journal, its start and its timers."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="crashturns-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.now = 1_800_000_000.0
        self.hub = self.life(first=True)
        self.hub.record("session.requested", "pe", {"session_id": "s-pe", "cwd": self.dir, **OWNER})
        self.hub.record("session.started", "pe", {"source": "startup"})
        self.hub.record("message.received", None, {"to": "pe", "text": "draw the map", **OWNER})
        self.read()

    def life(self, first=False):
        """hubd starts over the journal the previous one left; the sessions it raises are up."""
        self.hub = daemon.Hub(self.dir, Host(), registry_dir=self.dir, clock=lambda: self.now)
        self.hub.start()
        if not first:
            self.hub.record("session.started", "pe", {"source": "resume"})
        return self.hub

    def read(self):
        """The session's turns on what was typed to it in this life."""
        typed = [m for m in list(self.hub.state["messages"].values()) if m["session"] == "pe" and m["state"] == "typing"]
        for m in typed:
            self.hub.record("turn.started", "pe", {"marker": m["id"], "prompt_head": m["text"][:80]})
        return len(typed)

    def test_hubd_that_crashes_all_night(self):
        turns = 0
        for _ in range(12):
            self.now += 90
            self.life()
            turns += self.read()
        self.assertEqual(turns, 1)
        self.assertEqual(self.hub.host.typed, [])
        self.now += cutturn.SETTLE - 1
        self.hub.fire_timers()
        self.assertEqual(self.read(), 0)
        self.now += 1
        self.hub.fire_timers()
        self.hub.fire_timers()
        self.assertEqual(len(self.hub.host.typed), 1)
        self.assertEqual(self.read(), 1)
        fired = [e for e in journal.read(os.path.join(self.dir, "journal.jsonl"))
                 if e["type"] == "timer.fired" and e["entity"] == cutturn.TIMER]
        self.assertEqual(len(fired), 1)

    def test_a_crash_right_after_a_snapshot_of_a_running_hubd_is_a_crash(self):
        """The last line was a snapshot, so the start took it for a clean stop: "a hub restart cut off your turn"."""
        unclean = lambda: startsnap.unclean(self.hub.last_head())  # noqa: E731
        for why, crash in (("start", True), ("periodic", True), ("stop", False), ("downgrade", False)):
            with self.subTest(why=why):
                self.hub.snapshot(why)
                self.assertEqual(unclean(), crash)
        state = lambda: {k: v for k, v in self.hub.state.items() if not k.startswith("_")}  # noqa: E731
        for kw, crash in (({"code": {"code": "a" * 16}}, True),   # hubd's own, as it runs
                          ({"code": {"code": "a" * 16}, "compact_previous": True}, True),
                          ({"scrub": True}, False)):   # `hub journal scrub` over a hub that was stopped
            with self.subTest(rotate=kw):
                self.hub.record("owner.seen", "pe", OWNER)
                journal.rotate(self.dir, state(), **kw)
                self.hub.journal = journal.Journal(self.hub.journal.path)
                self.assertEqual(unclean(), crash)
        self.hub.snapshot("periodic")
        self.life()
        (told,) = [m for m in self.hub.state["messages"].values() if m["session"] == "pe" and m["state"] == "typing"]
        self.assertIn("without a clean shutdown", told["text"])


if __name__ == "__main__":
    unittest.main()
