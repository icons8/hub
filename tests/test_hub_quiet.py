"""hub.json `hub_quiet_minutes` (off by default): what asks nothing of the hub waits aside and rides with its next turn
(core/hubquiet.py). A due check of its own `hub wait` and a plain letter that only tells were a turn each, and the
owner's words stood in the queue among them."""
import copy
import json
import unittest

from core import catalog, fyifree, hubquiet, reducer
from tests.fakes import lang
from tests.test_bus_gate import russian
from tests.test_fyi_when_free import MAPS, OWNER, Base as Free

UK = lang.data("letters", "own", "uk")   # the letters only Ukrainian has
TOLD = "Took it, the first part goes at 18:00."
WAIT = "[waiting for reply] the designer's word. Check now. If there is none, end the turn with \"—\"."


class Base(Free):
    MINUTES, FREE = 30, True

    def setUp(self):
        self.ON = False
        super().setUp()
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=self.FREE,
                **({hubquiet.KEY: self.MINUTES} if self.MINUTES else {}))
        self.acts.clear()

    def at(self, ts, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": ts, "type": type, "entity": entity, "data": data})
        self.acts += acts
        self.assertIsNone(why)
        return f"m{self.seq}"

    def letter(self, text=TOLD, who=MAPS, **extra):
        return self.send(text, who=who, to="hub", **extra)

    def wait(self, jid="hub-wait-ab12-1", ts=1200, **spec):
        self.at(ts - 100, "schedule.set", jid, **{"session": "hub", "at": ts, "prompt": WAIT, "wait": "the designer's word",
                                                  "channel": "session", "sender": "hub", **spec})
        return self.at(ts, "schedule.due", jid, slot=ts)

    def state(self, mid):
        return self.msg(mid)["state"]

    def timers(self):
        return [t for t in reducer.pending_timers(self.st) if t[1] == hubquiet.TIMER]


class Letters(Base):
    def test_one_that_only_tells_waits_aside_and_starts_no_turn(self):
        mid = self.letter()
        self.assertEqual((self.state(mid), self.notes(), self.typed(mid)), ("aside", [], []))
        self.tick()
        self.assertEqual(self.notes(), [])

    def test_it_rides_with_the_owners_words(self):
        mid = self.letter()
        word = self.send("what about the tiles", who=OWNER, to="hub")
        (typed,) = self.typed(word)
        self.assertIn(TOLD, typed["text"])
        self.assertEqual(self.msg(mid)["with"], word)

    def test_a_sign_that_the_hub_is_needed_wakes_it(self):
        ru = ("Sborku ne vyshlo sobrat'", "Oshibka v sborke", "Server upal", "Slomal sborku", "Est' bloker", "Stop po vykladke",
              "Otkaz servisa", "Zastrjal na vhode", "Ne mogu vojti", "Nuzhny kljuchi", "Zhdu slova", "Proshu mesto",
              "Reshi sam", "Peredaj sosedu", "Daj dostup", "Perezapusti server", "Postav' plagin", "Slovo vladel'ca",
              "Itog: dve stroki", "Vse gotovo", "Sdal zadachu", "Rabota sdana", "Sdelano", "Zakonchila", "Rezul'tat v papke")
        for text in (*map(russian, ru), "Which one do we take?", "🚨 the disk", "⚠️ the disk",
                     "It failed", "An error came",
                     "I am blocked", "I need a key", "Waiting for you", "Please look", "The result is in", "Done", "Finished",
                     "The snapshot: D:/work/a.png", "The snapshot: /home/x/a.png", "See https://example.com/a"):
            with self.subTest(text=text):
                self.setUp()
                mid = self.letter(text)
                self.assertNotIn(hubquiet.MARK, self.msg(mid))
                self.assertEqual(len(self.typed(mid)), 1)

    def test_an_answer_to_what_the_hub_asked_wakes_it_once(self):
        hub = {"channel": "session", "owner": False, "sender": "hub"}
        self.send("Name the time in one line.", who=hub, to="maps")
        first = self.letter()
        self.assertEqual(self.state(first), "typing")
        self.assertEqual(self.state(self.letter("The second part goes at 19:00.")), "aside")

    def test_more_than_a_plain_letter_is_as_before(self):
        for more in ({"now": True}, {"attachments": [{"path": "/x/a.png"}]}, {"about": "d5"}, {"for": "m5"}, {"channel": "bus"}):
            self.assertEqual(hubquiet.letter(self.st, "hub", {**MAPS, "text": TOLD, **more}, 2000), {}, more)
        self.assertTrue(hubquiet.letter(self.st, "hub", {**MAPS, "text": TOLD}, 2000))
        self.assertEqual(self.state(self.letter(schedule_job="watch")), "typing")
        self.setUp()
        self.assertEqual(self.state(self.send(TOLD, who=OWNER, to="hub")), "typing")

    def test_only_the_hub(self):
        self.assertEqual(self.state(self.send(TOLD, to="devops")), "typing")

    def test_the_hub_that_waits_for_the_owner_is_not_woken(self):
        self.st["sessions"]["hub"]["attention"] = {"text": "a card"}
        self.assertEqual(self.state(self.letter()), "aside")

    def test_a_sleeping_hub_gets_an_ordinary_message(self):
        self.st["sessions"]["hub"]["state"] = "asleep"
        self.assertNotIn(hubquiet.MARK, self.msg(self.letter()))

    def test_a_letter_in_a_language_not_known_here_is_an_ordinary_one(self):
        """Its signs of trouble or a request would not be seen; one or two words tell no language either."""
        uk = russian("Prijnjav, %du dal#, pershu chastinu nad#shlju o 18:00.").replace("#", UK[0]).replace("%", UK[1])
        for text, told in ((TOLD, True), (russian("Vzjal, pervuju chast' otpravlju v 18:00."), True), (uk, False),
                           ("Verstanden, der erste Teil geht um 18:00 Uhr raus.", False),
                           ("了解しました。最初の部分は18時に送ります。", False), ("ok", False), ("", False), (None, False)):
            with self.subTest(text=text):
                self.assertEqual(hubquiet.tells(text), told)


class Waits(Base):
    def test_a_due_wait_of_the_hub_waits_aside_with_its_own_text(self):
        mid = self.wait()
        self.assertEqual((self.state(mid), self.notes()), ("aside", []))
        text = self.msg(mid)["text"]
        self.assertTrue(text.startswith("[⏰ schedule hub-wait-ab12-1]"), text)
        self.assertIn("the designer's word", text)
        self.assertIn("hub wait done ab12", text)
        self.assertNotIn("—", text)   # it rides with the owner's words: "end the turn with a dash" is not for them

    def test_the_next_check_of_the_same_wait_is_not_added(self):
        self.wait()
        self.wait("hub-wait-ab12-2", ts=1400)
        self.assertEqual(len([m for m in self.st["messages"].values() if m.get("schedule")]), 1)

    def test_other_jobs_and_other_sessions_wake_as_before(self):
        for jid, spec in (("evening", {}), ("hub-wait-ab12-1", {"wait": None}), ("devops-wait-ab12-1", {"session": "devops"})):
            with self.subTest(jid=jid):
                self.setUp()
                mid = self.wait(jid, **{k: v for k, v in spec.items()})
                self.assertEqual(self.state(mid), "typing")
                self.assertIn(WAIT, self.msg(mid)["text"])


class Term(Base):
    def test_a_free_hub_gets_all_of_it_in_one_turn_when_the_oldest_waited_the_minutes(self):
        a = self.letter()
        b = self.wait(ts=1500)
        due = self.msg(a)["created"] + 1800
        self.assertEqual(self.timers(), [(due, hubquiet.TIMER, 0)])
        self.at(due, "timer.fired", hubquiet.TIMER, attempt=0)
        (note,) = self.notes()
        (typed,) = self.typed(note["id"])
        self.assertIn(TOLD, typed["text"])
        self.assertIn("the designer's word", typed["text"])
        self.assertEqual((self.msg(a)["with"], self.msg(b)["with"], self.timers()), (note["id"], note["id"], []))

    def test_a_busy_hub_gets_it_after_its_turn_and_the_timer_is_not_set_again(self):
        self.start_turn("hub")
        mid = self.letter()
        self.at(self.msg(mid)["created"] + 1800, "timer.fired", hubquiet.TIMER, attempt=0)
        self.assertEqual((self.notes(), self.timers()), ([], []))
        self.end_turn("hub")
        self.assertEqual(self.msg(mid)["with"], self.notes()[0]["id"])

    def test_an_explicit_fyi_waits_too_and_the_owners_does_not(self):
        mid = self.letter("Please look", fyi=True)
        self.assertEqual((self.notes(), len(self.timers())), ([], 1))
        self.send("by the way", who=OWNER, to="hub", fyi=True)
        self.assertEqual(self.msg(mid)["with"], self.notes()[0]["id"])

    def test_other_sessions_keep_fyi_when_free(self):
        mid = self.send(TOLD, fyi=True)
        self.assertEqual(self.msg(mid)["with"], self.notes()[0]["id"])


class TermWithoutFyiWhenFree(Base):
    FREE = False

    def test_only_what_this_key_put_aside_gets_its_turn(self):
        fyi = self.letter("Please look", fyi=True)
        self.assertEqual(self.timers(), [])
        self.at(9000, "release.watch")
        self.assertEqual((self.notes(), self.state(fyi)), ([], "aside"))
        mid = self.at(9001, "message.received", to="hub", text=TOLD, **MAPS)
        self.at(9001 + 1800, "timer.fired", hubquiet.TIMER, attempt=0)
        self.assertEqual(self.msg(mid)["with"], self.notes()[0]["id"])


class NothingIsLost(Base):
    """What was put aside reaches the hub whatever happens meanwhile."""

    def test_the_hub_fell_asleep_before_the_term(self):
        mid = self.letter()
        self.st["sessions"]["hub"]["state"] = "asleep"
        self.at(self.msg(mid)["created"] + 1800, "timer.fired", hubquiet.TIMER, attempt=0)
        self.assertNotEqual(self.state(mid), "aside")
        self.assertNotIn("fyi", self.msg(mid))
        self.assertEqual(self.timers(), [])

    def test_the_key_turned_off_with_letters_aside(self):
        mid = self.letter()
        self.ev("owner.settings", None, timezone="UTC", **{hubquiet.KEY: 0})
        self.tick()
        self.assertEqual(self.state(mid), "typing")
        self.assertEqual(len(self.typed(mid)), 1)
        self.assertNotIn(hubquiet.MARK, json.dumps(self.st))

    def test_each_reaches_the_hub_once(self):
        """Turns, terms and the owner's words mixed: every letter in one typed input exactly."""
        told = []
        for i in range(12):
            told.append(self.letter(f"Took part {i:02d}x, it goes on at noon."))
            if i % 4 == 1:
                self.start_turn("hub")
            if i % 4 == 3:
                self.end_turn("hub")
        self.at(99999, "timer.fired", hubquiet.TIMER, attempt=0)
        texts = "\n".join(a["text"] for a in self.acts if a.get("text") and a.get("session") == "hub")
        self.assertEqual([texts.count(f"part {i:02d}x") for i in range(12)], [1] * 12)
        self.assertNotIn("aside", [self.state(m) for m in told if not self.msg(m).get("with")])


class Off(Base):
    MINUTES = 0

    def test_without_the_key_nothing_changes(self):
        self.assertEqual(self.state(self.letter()), "typing")
        self.setUp()
        mid = self.wait()
        self.assertEqual(self.state(mid), "typing")
        self.assertIn(WAIT, self.msg(mid)["text"])
        self.assertEqual(self.timers(), [])
        self.assertNotIn(hubquiet.KEY, self.st["owner"])


    def test_the_state_and_the_actions_are_the_same_as_with_no_such_code(self):
        """The same facts with the module's hooks taken out."""
        from unittest import mock
        def run():
            self.setUp()
            self.letter()
            self.wait()
            self.start_turn("hub")
            self.letter("Which one do we take?")
            self.letter("by the way", fyi=True)
            self.end_turn("hub")
            return copy.deepcopy(self.st), copy.deepcopy(self.acts), reducer.pending_timers(self.st)
        with_it = run()
        with mock.patch.multiple(hubquiet, letter=lambda *a: {}, wait=lambda *a: ({}, None), timer=lambda st: [],
                                 configure=lambda *a: None, starts=lambda st, m, ts, free: free):
            self.assertEqual(run(), with_it)
        self.assertNotIn("hub_quiet", json.dumps(with_it[0]))


class Setting(Base):
    def test_minutes_of(self):
        self.assertEqual([hubquiet.minutes_of(v) for v in (None, 0, True, "30", -5, float("nan"), 30, 0.5, 99999)],
                         [0, 0, 0, 0, 0, 0, 30, 0, 1440])

    def test_the_daemon_writes_it_only_if_set_or_set_before(self):
        from tests.test_fyi_when_free import Switch as Fyi
        want = {}
        self.assertEqual((hubquiet.setting({}, {}, want), want), (0, {}))
        cfg = {}
        h = Fyi.hub(self, cfg)
        self.assertNotIn(hubquiet.KEY, h.state["owner"])
        cfg[hubquiet.KEY] = 30
        h.load_catalog()
        self.assertEqual(hubquiet.minutes(h.state), 30)
        seq = h.state["seq"]
        h.load_catalog()
        self.assertEqual(h.state["seq"], seq)   # read again, nothing changed: no new fact
        cfg[hubquiet.KEY] = 0
        h.load_catalog()
        self.assertNotIn(hubquiet.KEY, h.state["owner"])

    def test_the_settings_rows(self):
        from modules.web import settings
        rows = {r["key"]: r for r in settings.view({}, {})}
        self.assertEqual((rows["hub_quiet_minutes"]["value"], rows["queue_service_row"]["value"]), (0, False))
        self.assertEqual(settings.validate("hub_quiet_minutes", 30), (30, None))
        for bad in (-1, 1441, 2.5, "x"):
            self.assertIsNotNone(settings.validate("hub_quiet_minutes", bad)[1], bad)
        self.assertEqual([catalog.DEFAULTS[k] for k in ("hub_quiet_minutes", "queue_service_row")], [0, False])

    def test_switched_off_it_leaves_the_state(self):
        self.ev("owner.settings", None, **{hubquiet.KEY: 0})
        self.assertNotIn(hubquiet.KEY, self.st["owner"])
        self.assertTrue(fyifree.on(self.st))


del Free   # its own tests run in their module


if __name__ == "__main__":
    unittest.main()
