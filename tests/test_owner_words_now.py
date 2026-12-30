"""hub.json `owner_first`: the owner's words to a busy session go into its turn at once, by a rule, with no model asked
about them (it rated them low and they lay for minutes), and before whatever else the watchdog asks its model in the
same pass."""
import tests  # noqa: F401 — keeps the machine's settings out
import json
import os
import tempfile
import time
import unittest

import platforms
from core import forms, hold, reducer, spool
from modules.watch import hiswords, watch

OWNER = {"channel": "web", "owner": True}
TEXT = "the second page should look like the first one, and move the button to the left " * 3


class Base(unittest.TestCase):
    CFG = {}
    FIRST = True

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="his-words-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.seq, self.st, self.acts, self.asked = 0, reducer.empty(), [], []
        if self.FIRST:
            self.ev("owner.settings", None, timezone="UTC", owner_first=True)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        self.ev("session.requested", "a", cwd="/w", session_id="s-a", **OWNER)
        for name in ("hub", "a"):
            self.ev("session.started", name)
            self.ev("turn.started", name, marker=None, prompt_head="long work")

    def ev(self, type, entity=None, **data):
        """One event: folded here and written to the journal the watchdog reads."""
        self.seq += 1
        e = {"seq": self.seq, "ts": 100 + self.seq, "type": type, "entity": entity, "data": data}
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        with open(os.path.join(self.dir, "journal.jsonl"), "ab") as f:
            f.write(json.dumps(e).encode() + b"\n")
        return why

    def his(self, text=TEXT, to="hub", **extra):
        self.ev("message.received", None, to=to, text=text, **{**OWNER, **extra})
        return f"m{self.seq}"

    def report(self, text="a report", to="hub"):
        self.ev("message.received", None, to=to, text=text, channel="session", owner=False, sender="a")
        return f"m{self.seq}"

    def watcher(self, urgent="count", **kw):
        def count(text):
            self.asked.append(text)
            return 0.1
        return watch.Watcher(self.dir, self.CFG, ask=lambda t: {"trouble": False, "kind": "ok"}, needs=None,
                             urgent=count if urgent == "count" else urgent, **{"recap": lambda text: "", **kw})

    def box(self):
        return [e for path, e in spool.take(os.path.join(self.dir, "spool")) if not os.unlink(path)]

    def facts(self, *types):
        """What the watchdog put into the mailbox, given to the core as hubd does."""
        got = self.box()
        for e in got:
            if e["type"] in ("message.weighed", "message.inject"):
                self.assertIsNone(self.ev(e["type"], e["entity"], **e["data"]))
        return [(e["type"], e["entity"], e["data"].get("p")) for e in got if e["type"] in types]


class Glued(Base):
    """hub.json owner_glue_seconds: while he may still be writing the next one the watchdog leaves his words to the core."""
    def test_no_insertion_inside_the_window(self):
        self.ev("owner.settings", None, timezone="UTC", owner_first=True, owner_glue_seconds=20)
        mid = self.his()
        w = self.watcher()
        w.inject(time.time())
        self.assertEqual(self.facts("message.inject"), [])
        self.seq += 40   # the window ends on the next event: the core inserts it itself
        self.ev("release.watch", None)
        self.assertEqual(self.st["messages"][mid]["state"], "delivered")
        w.inject(time.time())
        self.assertEqual(self.box(), [])

    def test_a_window_that_ended_at_a_form_is_the_core_s_too(self):
        self.ev("owner.settings", None, timezone="UTC", owner_first=True, owner_glue_seconds=20)
        first, second = self.his(), self.his()
        self.assertIsNone(self.ev("dialog.opened", "hub"))   # the window ends while the session asks with a form
        self.seq += 40
        self.ev("release.watch", None)
        self.assertEqual({self.st["messages"][m]["state"] for m in (first, second)}, {"queued"})
        self.assertIsNone(self.ev("dialog.closed", "hub"))
        w = self.watcher()
        for _ in range(2):
            w.inject(time.time())
            self.facts("message.inject")
        typed, = [a for a in self.acts if a["do"] == "type"]
        self.assertEqual(typed["message"], first)
        self.assertIn(f"\n[hub:{second} ", typed["text"])
        self.assertEqual(self.asked, [])


class Rule(unittest.TestCase):
    def test_whose_words_go_by_the_rule(self):
        st = {"owner": {"owner_first": True}}
        his = ({"origin": forms.ORIGIN_OWNER, "text": TEXT}, {"origin": "", "from": {"kind": "owner"}, "text": TEXT},
               {"origin": "", "from_owner": True, "text": TEXT})
        others = ({"origin": "", "from": {"kind": "core"}, "text": "x"},
                  {"origin": "", "from": {"kind": "session", "name": "b"}, "text": TEXT})
        for m in his:
            self.assertTrue(hiswords.ruled(st, m), m)
            self.assertFalse(hiswords.ruled({"owner": {}}, m), m)
        for m in others:
            self.assertFalse(hiswords.ruled(st, m), m)


class Off(Base):
    """Without the key the watchdog asks the model about the owner's words, as about any others."""
    FIRST = False

    def test_the_model_decides(self):
        mid, w = self.his(), self.watcher()
        w.step(110)
        time.sleep(hold.HOLD_MIN + 0.02)   # the journal's last line waits that long for its verdict
        w.step(111)
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(self.facts("message.weighed", "message.inject"), [("message.weighed", mid, 0.1)])
        self.assertEqual(self.st["messages"][mid]["state"], "queued")

    def test_it_reads_the_journal_as_often_as_before(self):
        w, read = self.watcher(), []
        self.his()
        w.refresh(110)
        w.refresh = lambda now: read.append(now)
        hiswords.push(w, 110)
        self.assertEqual(read, [])
        hiswords.push(w, 110, reread=True)
        self.assertEqual(read, [110])
        self.assertEqual(self.box(), [])


class Pass(Base):
    BOTH = ("message.weighed", "message.inject")

    def test_the_busy_hub_gets_them_mid_turn_with_no_model(self):
        mid = self.his()
        w = self.watcher()
        w.step(110)
        self.assertEqual(self.facts(*self.BOTH), [("message.weighed", mid, 1.0), ("message.inject", mid, 1.0)])
        self.assertEqual(self.asked, [])
        self.assertTrue(self.st["messages"][mid]["injected"])
        (typed,) = [a for a in self.acts if a["do"] == "type"]
        self.assertEqual((typed["session"], typed["message"]), ("hub", mid))
        w.step(111)
        self.assertEqual(self.facts(*self.BOTH), [])   # once

    def test_it_works_without_the_model(self):
        mid, other = self.his(), self.report()
        self.watcher(urgent=None).step(110)
        self.assertEqual(self.facts("message.inject"), [("message.inject", mid, 1.0)])
        self.assertEqual(self.st["messages"][other]["state"], "queued")

    def test_written_while_the_model_reads_a_report_they_go_before_the_next_report(self):
        first, second, his = self.report("one"), self.report("two"), []

        def slow(text):
            if not his:
                his.append(self.his())
            self.asked.append(text)
            return 0.9
        self.watcher(urgent=slow).step(110)
        self.assertEqual([e for _, e, _ in self.facts("message.inject")], [first, his[0], second])
        self.assertEqual(len(self.asked), 2)

    def test_they_do_not_wait_for_the_lines_about_busy_sessions(self):
        """The "what it works on" line is asked per busy session, before the queue: a dozen of them took minutes."""
        self.report(to="a")   # the last line of the journal waits for its verdict: both turns are read before it
        his, seen = [], []

        def slow(text):
            if his:
                seen.append([e["entity"] for e in self.box() if e["type"] == "message.inject"])
            else:
                his.append(self.his())
            return ""
        self.watcher(recap=slow).step(110)
        self.assertEqual(seen, [his])   # in the mailbox by the second session's line

    def test_his_words_requeued_and_waiting_again_are_not_forgotten(self):
        """An insertion the ended turn did not let through must not count as done for the next turn."""
        mid = self.his()
        w = self.watcher()
        w.step(110)
        self.box()   # the fact did not reach the core
        self.ev("turn.result", "hub", text="ok")
        self.assertEqual(self.st["messages"][mid]["state"], "typing")
        self.ev("turn.started", "hub", marker=None, prompt_head="background ended")
        self.ev("timer.fired", mid, attempt=1)
        self.assertEqual(self.st["messages"][mid]["state"], "queued")
        w.step(120)
        time.sleep(hold.HOLD_MIN + 0.02)   # the journal's last line waits that long for its verdict
        w.step(125)
        self.assertEqual(self.facts("message.inject"), [("message.inject", mid, 1.0)])

    def test_switched_off_it_inserts_nothing(self):
        self.his()
        self.CFG = {"off": True}
        self.watcher().step(110)
        self.assertEqual(self.facts(*self.BOTH), [])


if __name__ == "__main__":
    unittest.main()
