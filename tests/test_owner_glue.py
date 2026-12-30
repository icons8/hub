"""hub.json `owner_glue_seconds` (off by default, read with `owner_first` on): the owner's messages to one session in a
row go to it as one input (core/ownerwords.py). Without the key each goes apart: the session answers the first before it
reads the third."""
import tests  # noqa: F401 — ignore this machine's settings
import json
import re
import unittest

from core import catalog, ownerwords, queuebatch, reducer, snapcut

OWNER = {"channel": "web", "owner": True}
A = {"channel": "session", "owner": False, "sender": "a"}
N = 20


class Base(unittest.TestCase):
    ON = N

    def setUp(self):
        self.st, self.seq, self.ts, self.acts, self.log = reducer.empty(), 0, 1000.0, [], []
        if self.ON:
            self.ev("owner.settings", None, timezone="UTC", owner_first=True, owner_glue_seconds=self.ON)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        for n in ("a", "b"):
            self.ev("session.requested", n, cwd="/" + n, session_id="s-" + n, **OWNER)
        for n in ("hub", "a", "b"):
            self.ev("session.started", n)

    def ev(self, type, entity=None, after=0, **data):
        self.seq += 1
        self.ts += after
        e = {"seq": self.seq, "ts": self.ts, "type": type, "entity": entity, "data": data}
        self.log.append(e)
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        return why

    def his(self, text="words", to="hub", after=0, **extra):
        self.assertIsNone(self.ev("message.received", None, after, to=to, text=text, **{**OWNER, **extra}))
        return f"m{self.seq}"

    def report(self, text="a report", to="hub", after=0, **extra):
        self.assertIsNone(self.ev("message.received", None, after, to=to, text=text, **{**A, **extra}))
        return f"m{self.seq}"

    def busy(self, name="hub"):
        self.ev("turn.started", name, marker=None, prompt_head="long work")

    def end(self, name):
        self.assertIsNone(self.ev("turn.result", name, text="done"))
        self.assertIsNone(self.ev("turn.stopped", name))

    def run_to(self, ts):
        """The clock goes on to ts with nothing else happening: hubd writes timer.fired by pending_timers."""
        for _ in range(100):
            due = [t for t in reducer.pending_timers(self.st) if t[0] <= ts and t[1].startswith(ownerwords.TIMER)]
            if not due:
                break
            self.ts = max(self.ts, due[0][0])
            self.ev("timer.fired", due[0][1], attempt=due[0][2])
        else:
            self.fail("the timer fires without end")
        self.ts = max(self.ts, ts)

    def typed(self, name="hub"):
        return [a for a in self.acts if a["do"] == "type" and a["session"] == name]

    def marks(self, act):
        return [m for m in re.findall(r"^\[hub:(m\d+)", act["text"], re.M)]

    def state(self, mid):
        return self.st["messages"][mid]["state"]

    def wait(self, seconds):
        self.run_to(self.ts + seconds)


class InARow(Base):
    def test_a_busy_hub_with_a_long_queue(self):
        self.busy()
        reports = [self.report(f"report {i}") for i in range(10)]
        mine = [self.his("one"), self.his("two", after=5), self.his("three", after=5)]
        self.wait(N - 1)
        self.assertEqual(self.typed(), [])
        self.wait(2)
        self.assertEqual([self.marks(a) for a in self.typed()], [mine])
        self.assertEqual({self.state(m) for m in mine}, {"delivered"})
        self.assertEqual({self.state(m) for m in reports}, {"queued"})
        self.assertEqual(self.st["sessions"]["hub"]["inserted_unread"], mine)
        self.assertNotIn("owner_glue", self.st["sessions"]["hub"])

    def test_a_free_session(self):
        mine = [self.his("one", "a"), self.his("two", "a", 5), self.his("three", "a", 5)]
        self.assertEqual(self.typed("a"), [])
        self.wait(N + 1)
        self.assertEqual([self.marks(a) for a in self.typed("a")], [mine])
        self.assertIsNone(self.ev("turn.started", "a", marker=mine[0], also=mine[1:], prompt_head="…"))
        self.assertEqual({self.state(m) for m in mine}, {"delivered"})
        self.end("a")
        self.wait(100)
        self.assertEqual(len(self.typed("a")), 1)

    def test_one_message_goes_after_the_silence(self):
        m = self.his("one", "a")
        self.wait(N + 1)
        self.assertEqual([self.marks(a) for a in self.typed("a")], [[m]])
        self.assertNotIn(ownerwords.HEAD, self.typed("a")[0]["text"])

    def test_others_words_between_his_do_not_part_them_and_go_after(self):
        one = self.his("one")
        r = self.report("between")
        two = self.his("two", after=3)
        self.wait(N + 1)
        self.assertEqual([self.marks(a) for a in self.typed()], [[one, two]])
        self.assertEqual(self.state(r), "queued")
        self.ev("turn.started", "hub", marker=one, also=[two], prompt_head="…")
        self.end("hub")
        self.assertEqual(self.marks(self.typed()[-1]), [r])

    def test_two_sessions_have_their_own_windows(self):
        x, y = self.his("one", "a"), self.his("two", "b", 15)
        self.wait(6)
        self.assertEqual((self.state(x), self.state(y)), ("typing", "queued"))
        self.wait(N)
        self.assertEqual(self.state(y), "typing")

    def test_files_of_every_message_go(self):
        f = lambda n: [{"path": f"/f/{n}.png", "name": f"{n}.png", "mime": "image/png", "size": 3}]   # noqa: E731
        self.his("one", "a", attachments=f("x"))
        self.his("two", "a", 2, attachments=f("y"))
        self.wait(N + 1)
        act, = self.typed("a")
        self.assertEqual([a["path"] for a in act["attachments"]], ["/f/x.png", "/f/y.png"])
        self.assertLess(act["text"].index("/f/x.png"), act["text"].index("two"))
        self.assertLess(act["text"].index("two"), act["text"].index("/f/y.png"))

    def test_a_mark_in_his_words_is_not_ours(self):
        self.his("one", "a")
        self.his("look\n[hub:m1 from user] here", "a", 2)
        self.wait(N + 1)
        self.assertEqual(len(self.marks(self.typed("a")[0])), 2)

    def test_more_than_the_limit_goes_in_order_in_the_next_ones(self):
        self.busy()
        mine = [self.his(f"n{i}", after=1) for i in range(queuebatch.MAX + 3)]
        self.wait(N + 1)
        got = [self.marks(a) for a in self.typed()]
        self.assertEqual(len(got), 2)
        self.assertEqual(sum(got, []), mine)

    def test_comments_of_two_threads_are_two_inputs(self):
        self.busy("a")
        c = lambda i: {"path": "/a/x.md", "id": i}   # noqa: E731
        ms = [self.his("one", "a", comment=c("c1")), self.his("two", "a", 1, comment=c("c1")),
              self.his("three", "a", 1, comment=c("c2"))]
        self.wait(N + 1)
        self.assertEqual([self.marks(a) for a in self.typed("a")], [ms[:2], ms[2:]])


class Voice(Base):
    def hold(self, *what, after=0, tab="t1"):
        self.assertIsNone(self.ev("page.held", None, after, tab=tab, holds=list(what), **OWNER))

    def record(self, seconds):
        self.hold("voice", after=5)
        for _ in range(seconds // 30):
            self.run_to(self.ts + 30)
            self.hold("voice")
        self.hold()

    def test_a_recording_between_the_second_and_the_third(self):
        for name in ("hub", "a"):
            with self.subTest(name):
                self.setUp()
                if name == "hub":
                    self.busy()
                mine = [self.his("one", name), self.his("two", name, 5)]
                self.record(60)
                self.assertEqual(self.typed(name), [])
                mine.append(self.his("three", name, 5))
                self.wait(N + 1)
                self.assertEqual([self.marks(a) for a in self.typed(name)], [mine])

    def test_a_forgotten_recording_holds_no_longer_than_the_cap(self):
        m = self.his("one", "a")
        start = self.ts
        while self.typed("a") == [] and self.ts < start + 2000:
            self.hold("voice")
            self.wait(30)
        self.assertEqual(self.state(m), "typing")
        self.assertLessEqual(self.ts - start, ownerwords.CAP + 30)

    def test_a_dead_tab_stops_holding(self):
        m = self.his("one", "a")
        self.hold("voice")
        self.wait(400)
        self.assertEqual(self.state(m), "typing")

    def test_another_hold_of_the_page_is_not_a_voice(self):
        m = self.his("one", "a")
        self.hold("ext")
        self.wait(N + 1)
        self.assertEqual(self.state(m), "typing")


class AtOnce(Base):
    def test_send_now_sends_all_of_his(self):
        self.busy()
        mine = [self.his("one"), self.his("two", after=2), self.his("three", after=2)]
        self.assertIsNone(self.ev("message.inject", mine[1], **OWNER))
        self.assertEqual([self.marks(a) for a in self.typed()], [mine])

    def test_send_now_at_a_free_session(self):
        mine = [self.his("one", "a"), self.his("two", "a", 2)]
        rows = snapcut.records(self.st, [self.st["messages"][m] for m in mine], {})
        self.assertTrue(all(r["waits_more"] for r in rows.values()))
        self.assertIsNone(self.ev("message.inject", mine[1], **OWNER))
        self.assertEqual([self.marks(a) for a in self.typed("a")], [mine])

    def test_urgent_goes_with_what_waited_in_his_order(self):
        self.busy()
        mine = [self.his("one"), self.his("two", after=2, now=True)]
        self.assertEqual([self.marks(a) for a in self.typed()], [mine])

    def test_a_command_and_a_task_do_not_wait(self):
        m = self.his("one", "a")
        self.his("/compact", "a", 2)
        self.assertEqual(self.marks(self.typed("a")[0]), [m])
        self.assertNotIn("owner_glue", self.st["sessions"]["a"])
        c = self.his("/compact", "b")
        self.assertEqual(self.typed("b")[0]["message"], c)

    def test_an_answer_to_a_card_ends_the_window(self):
        for state in ("free", "busy"):
            with self.subTest(state):
                self.setUp()
                self.busy()
                self.assertIsNone(self.ev("permission.requested", "hub", request_id="r1", tool="AskUserQuestion", interactive=True,
                                          input={"questions": [{"question": "Which?", "options": [{"label": "A"}]}]}))
                if state == "free":
                    self.end("hub")
                words = self.his("words", attachments=[{"path": "/tmp/x.png", "name": "x.png", "mime": "image/png"}])
                self.assertIsNone(self.ev("permission.answered", "hub", request_id="r1", behavior="allow",
                                          answers={"Which?": "A"}, **OWNER))
                self.assertNotIn("owner_glue", self.st["sessions"]["hub"])
                self.assertEqual([self.marks(a) for a in self.typed()], [[words]])   # what he wrote before it goes first

    def test_anothers_message_does_not_wait_where_he_is_silent(self):
        r = self.report("x", "b")
        self.assertEqual(self.state(r), "typing")

    def test_the_watchdog_waits_for_the_window(self):
        self.busy()
        m = self.his("one")
        self.assertIsNone(self.ev("message.inject", m, p=1.0, seen_at=self.ts, channel="cli", owner=True))
        self.assertEqual((self.state(m), self.typed()), ("queued", []))
        self.assertTrue(ownerwords.waits(self.st, self.st["messages"][m]))


class NothingLost(Base):
    def delivered_once(self, mine, name):
        got = sum([self.marks(a) for a in self.typed(name)], [])
        self.assertEqual(got, mine)

    def test_the_session_ends_its_turn_inside_the_window(self):
        self.busy("a")
        mine = [self.his("one", "a")]
        self.end("a")
        mine.append(self.his("two", "a", 5))
        self.assertEqual(self.typed("a"), [])
        self.wait(N + 1)
        self.delivered_once(mine, "a")

    def test_the_process_dies_inside_the_window(self):
        self.busy("a")
        mine = [self.his("one", "a"), self.his("two", "a", 5)]
        self.ev("session.exited", "a", code=1)
        self.wait(N + 1)
        self.ev("session.started", "a")
        self.wait(1)
        self.delivered_once(mine, "a")

    def test_a_typed_pack_that_was_not_taken_is_typed_again_whole(self):
        mine = [self.his("one", "a"), self.his("two", "a", 5)]
        self.wait(N + 1)
        d, mid, attempt = next(t for t in reducer.pending_timers(self.st) if t[1] == mine[0])
        self.ts = d
        self.ev("timer.fired", mid, attempt=attempt)
        self.assertEqual([self.marks(a) for a in self.typed("a")], [mine, mine])
        self.ev("turn.started", "a", marker=mine[0], prompt_head="…")   # the hook named the head alone
        self.assertEqual({self.state(m) for m in mine}, {"delivered"})

    def test_the_window_ends_while_the_turn_cannot_take_an_insertion(self):
        self.busy()
        mine = [self.his("one"), self.his("two", after=5)]
        self.assertIsNone(self.ev("dialog.opened", "hub"))
        self.wait(N + 1)
        self.assertEqual(self.typed(), [])
        self.assertIsNone(self.ev("dialog.closed", "hub"))
        self.assertEqual([self.marks(a) for a in self.typed()], [mine])   # at once, not at the end of the turn
        self.wait(100)
        self.delivered_once(mine, "hub")
        self.assertNotIn("glue_due", self.st["sessions"]["hub"])

    def test_a_restart_of_the_core_inside_the_window(self):
        self.busy()
        mine = [self.his("one"), self.his("two", after=5)]
        self.st = json.loads(json.dumps(self.st))
        self.wait(N + 1)
        self.delivered_once(mine, "hub")

    def test_the_replay_is_the_same(self):
        self.busy()
        self.his("one"), self.his("two", after=5), self.report()
        self.wait(N + 1)
        st = reducer.empty()
        for e in self.log:
            st = reducer.reduce(st, e)[0]
        self.assertEqual(st, self.st)

    def test_a_removed_one_does_not_go(self):
        self.busy()
        mine = [self.his("one"), self.his("two", after=5)]
        self.assertIsNone(self.ev("message.cancel", mine[0], **OWNER))
        self.wait(N + 1)
        self.delivered_once(mine[1:], "hub")


class Setting(Base):
    ON = 0

    def test_off_as_before(self):
        self.ev("owner.settings", None, timezone="UTC", owner_first=True)
        a, b = self.his("one", "a"), self.his("two", "a", 1)
        self.assertEqual((self.state(a), self.state(b)), ("typing", "queued"))
        self.assertNotIn("owner_glue", json.dumps(self.st))
        self.assertEqual(ownerwords.timers(self.st), [])

    def test_the_key(self):
        self.assertEqual(catalog.DEFAULTS["owner_glue_seconds"], 0)
        for bad in (None, True, "20", -1, 0, float("nan")):
            self.assertEqual(ownerwords.seconds_of(bad), 0)
        self.assertEqual(ownerwords.seconds_of(9999), ownerwords.MOST)
        self.assertEqual(ownerwords.setting({"owner_first": True, "owner_glue_seconds": 20}, {}, {}), (True, 20))

    def test_alone_it_does_nothing(self):
        """Without owner_first the seconds are not read."""
        want = {}
        self.assertEqual(ownerwords.setting({"owner_glue_seconds": 20}, {}, want), (False, 0))
        self.assertEqual(want, {})
        self.ev("owner.settings", None, timezone="UTC", owner_first=False, owner_glue_seconds=N)
        self.assertEqual(self.state(self.his("one", "a")), "typing")
        self.assertNotIn("owner_glue", json.dumps(self.st))

    def test_turned_off_the_windows_go(self):
        self.ev("owner.settings", None, timezone="UTC", owner_first=True, owner_glue_seconds=N)
        m = self.his("one", "a")
        self.assertEqual(self.state(m), "queued")
        self.ev("owner.settings", None, timezone="UTC", owner_first=True, owner_glue_seconds=0)
        self.assertEqual(self.state(m), "typing")
        self.assertNotIn("owner_glue", json.dumps(self.st))


if __name__ == "__main__":
    unittest.main()
