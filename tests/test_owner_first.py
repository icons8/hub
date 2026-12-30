"""hub.json `owner_first` (off by default): the owner's words go first in a session's queue (core/ownerwords.py,
reducer.queue_key). Without the key the queue goes by age and nothing new appears in the state."""
import copy
import json
import unittest

from core import catalog, enginenote, ownerwords, reducer
from tests.test_fyi_when_free import OWNER, Base


class Drain(Base):
    """A busy session: what is typed to it next, turn after turn."""
    ON = False   # fyi_when_free is not what is checked here
    FIRST = True

    def setUp(self):
        super().setUp()
        self.ev("owner.settings", None, timezone="UTC", owner_first=self.FIRST)

    def drain(self, name="devops"):
        """The turns that follow, by the message each one started on."""
        order = []
        for _ in range(30):
            self.end_turn(name)
            now = [m for m in self.st["messages"].values() if m["session"] == name and m["state"] == "typing"]
            if not now:
                return order
            order.append(now[0]["id"])
            self.ev("turn.started", name, marker=now[0]["id"], prompt_head="…")
        self.fail("the queue does not end")


class Queue(Drain):

    def test_his_words_go_before_older_messages_and_keep_their_own_order(self):
        self.start_turn("hub")
        old = [self.send(f"report {i}", to="hub") for i in range(3)]
        first = self.send("a voice message", who=OWNER, to="hub")
        late = self.send("report 4", to="hub")
        second = self.send("and one more thing", who=OWNER, to="hub")
        self.assertEqual(self.drain("hub"), [first, second, *old, late])

    def test_urgent_ones_and_the_engine_note_stay_before_him(self):
        def m(n, **extra):
            return {"id": f"m{n}", "created": n, **extra}
        old, his, urgent, note = m(1), m(2, owner_first=True), m(3, urgent=True), m(4, **{enginenote.AT: 4})
        his_urgent = m(5, owner_first=True, urgent=True)
        order = sorted([old, his, urgent, note, his_urgent], key=reducer.queue_key)
        self.assertEqual([x["id"] for x in order], ["m3", "m4", "m5", "m2", "m1"])

    def test_his_words_are_a_turn_of_their_own(self):
        """Messages of sessions are typed to an agent in one batch; his go alone, before them."""
        self.start_turn()
        old = [self.send(f"report {i}") for i in range(2)]
        his = self.send("do it another way", who=OWNER)
        self.end_turn()
        (typed,) = self.typed(his)
        self.assertNotIn("report", typed["text"])
        self.assertEqual({self.msg(i)["state"] for i in old}, {"queued"})

    def test_nothing_is_lost_over_a_snapshot(self):
        self.start_turn("hub")
        old = [self.send(f"report {i}", to="hub") for i in range(3)]
        his = self.send("a voice message", who=OWNER, to="hub")
        self.st = json.loads(json.dumps(self.st))   # the core restarted on its snapshot
        self.assertEqual(self.drain("hub"), [his, *old])
        self.assertEqual({self.msg(i)["state"] for i in (his, *old)}, {"delivered"})
        self.assertTrue(all(len(self.typed(i)) == 1 for i in (his, *old)))


class Off(Drain):
    """Without the key: as before it."""
    FIRST = False

    def test_the_queue_goes_by_age(self):
        self.start_turn("hub")
        old = [self.send(f"report {i}", to="hub") for i in range(3)]
        his = self.send("a voice message", who=OWNER, to="hub")
        late = self.send("report 4", to="hub")
        self.assertEqual(self.drain("hub"), [*old, his, late])

    def test_nothing_new_in_the_state(self):
        """The same events with owner.settings that never heard of the key, and with it off: one state."""
        self.start_turn("hub")
        self.send("a report", to="hub")
        self.send("a voice message", who=OWNER, to="hub")
        self.send("and one more", who=OWNER, to="hub")
        self.assertIsNone(self.ev("message.inject", f"m{self.seq}", **OWNER))
        self.end_turn("hub")
        bare = reducer.empty()
        for e in copy.deepcopy(self.log):
            e["data"].pop(ownerwords.KEY, None)
            bare = reducer.reduce(bare, e)[0]
        self.assertEqual(self.st, bare)
        for word in ("owner_first", "owner_glue", "glue_due", "batch_files"):
            self.assertNotIn(word, json.dumps(self.st))
        self.assertEqual(ownerwords.timers(self.st), [])


class OnAndOff(Drain):
    FIRST = False

    def turn(self, on):
        self.assertIsNone(self.ev("owner.settings", None, timezone="UTC", owner_first=on))

    def test_turned_on_and_off_with_a_queue(self):
        """What already waits takes its place, and loses it."""
        self.start_turn("hub")
        old = self.send("a report", to="hub")
        his = self.send("a voice message", who=OWNER, to="hub")
        for on, first in ((True, his), (False, old)):
            with self.subTest(on=on):
                self.turn(on)
                queue = [m for m in self.st["messages"].values() if m["state"] == "queued"]
                self.assertEqual(min(queue, key=reducer.queue_key)["id"], first)
        self.assertNotIn("owner_first", json.dumps(self.st))


class Switch(unittest.TestCase):
    """The keys reach the state only as set, and the Settings page writes them."""

    def hub(self, cfg):
        from tests.test_fyi_when_free import Switch as Fyi
        return Fyi.hub(self, cfg)

    def test_off_by_default_and_nothing_in_the_journal(self):
        h = self.hub({})
        for key in (ownerwords.KEY, ownerwords.GLUE):
            self.assertNotIn(key, h.state["owner"])
            self.assertFalse(catalog.DEFAULTS[key])
        want = {}
        self.assertEqual((ownerwords.setting({}, {}, want), want), ((False, 0), {}))

    def test_the_keys_turn_it_on_and_off(self):
        cfg = {"owner_first": True, "owner_glue_seconds": 20}
        h = self.hub(cfg)
        self.assertEqual(ownerwords.kept(h.state["owner"]), (True, 20))
        seq = h.state["seq"]
        h.load_catalog()
        self.assertEqual(h.state["seq"], seq)   # read again, nothing changed: no new fact
        cfg["owner_glue_seconds"] = 0
        h.load_catalog()
        self.assertEqual(ownerwords.kept(h.state["owner"]), (True, 0))
        cfg["owner_first"] = False
        h.load_catalog()
        self.assertFalse({ownerwords.KEY, ownerwords.GLUE} & set(h.state["owner"]))

    def test_the_settings_rows(self):
        from modules.web import settings
        rows = {r["key"]: r for r in settings.view({}, {})}
        self.assertEqual((rows["owner_first"]["value"], rows["owner_glue_seconds"]["value"]), (False, 0))
        self.assertEqual(settings.validate("owner_first", True), (True, None))
        self.assertEqual(settings.validate("owner_glue_seconds", 20), (20, None))
        for bad in (-1, 301, 2.5, "x"):
            self.assertIsNotNone(settings.validate("owner_glue_seconds", bad)[1], bad)
        cfg = {}
        settings.put(cfg, "owner_first", True)
        self.assertEqual(cfg, {"owner_first": True})


del Base   # imported for the classes above: not to be run here once more


if __name__ == "__main__":
    unittest.main()
