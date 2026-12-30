"""hub.json `fyi_when_free` (off by default): an "FYI" goes to a free session by itself, as the owner's "Send now" on
its "FYI" rows does (core/fyifree.py). Without the key it lay at a free session until the owner pressed the button or
someone wrote to the session; with it, a free session gets it at once, a busy one when its turn has ended and nothing
else waits in its queue, and one asleep is not woken."""
import tests  # noqa: F401 — ignore this machine's settings
import unittest
import unittest.mock

from core import forms, fyifree, reducer

OWNER = {"channel": "web", "owner": True}
MAPS = {"channel": "session", "owner": False, "sender": "maps"}
WORK = {"b1": {"id": "b1", "kind": "bash", "title": "sleep 600", "since": 1000}}   # a background command


class Base(unittest.TestCase):
    ON = True
    CORE = {fyifree.MARK: 1}

    def setUp(self):
        self.st, self.seq, self.acts, self.log = reducer.empty(), 0, [], []
        self.ev("core.started", None, pid=1, i18n=1, **self.CORE)
        if self.ON:
            self.ev("owner.settings", None, timezone="UTC", fyi_when_free=True)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        self.ev("session.requested", "devops", cwd="/k", session_id="s-d", role="agent", about="DevOps", **OWNER)
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", role="agent", about="Maps", **OWNER)
        for n in ("hub", "devops", "maps"):
            self.ev("session.started", n)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        e = {"seq": self.seq, "ts": 1000 + self.seq, "type": type, "entity": entity, "data": data}
        self.log.append(e)
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        return why

    def tick(self):
        """Any accepted event: the fold runs its after-event passes (the queue pump, fyifree.give)."""
        self.assertIsNone(self.ev("release.watch", None))

    def typed(self, mid):
        return [a for a in self.acts if a["do"] == "type" and a["message"] == mid]

    def send(self, text, who=MAPS, to="devops", **extra):
        why = self.ev("message.received", None, to=to, text=text, **who, **extra)
        self.assertIsNone(why)
        return self.st["messages"][f"m{self.seq}"]["id"]

    def msg(self, mid):
        return self.st["messages"][mid]   # the fold returns a new state on every event: read it afresh

    def notes(self, st=None):
        return [m for m in (st or self.st)["messages"].values() if m.get("fyi_free")]

    def start_turn(self, name="devops"):
        mid = self.send("look into the deploy", who=OWNER, to=name)
        self.ev("turn.started", name, marker=mid, prompt_head="…")
        self.assertEqual(self.st["sessions"][name]["state"], "busy")
        return mid

    def end_turn(self, name="devops"):
        self.ev("turn.result", name, text="done")
        self.ev("turn.stopped", name)


class WhenFree(Base):
    def test_a_free_session_gets_it_at_once(self):
        fyi = self.send("task 12 went to review", fyi=True)
        (note,) = self.notes()
        self.assertEqual((note["session"], note.get("fyi_now"), forms.is_core(note)), ("devops", True, True))
        (typed,) = self.typed(note["id"])
        self.assertIn(fyifree.NOTE, typed["text"])
        self.assertIn("task 12 went to review", typed["text"])
        self.assertEqual(self.msg(fyi)["with"], note["id"])
        self.ev("turn.started", "devops", marker=note["id"], prompt_head="…")
        self.assertEqual(self.msg(fyi)["state"], "delivered")
        self.assertNotIn("turn_service", self.st["sessions"]["devops"])   # as "Send now": its result is the owner's
        self.end_turn()
        self.assertEqual(len(self.notes()), 1)   # nothing left aside: no second note

    def test_mid_turn_it_waits_for_the_end_of_the_turn(self):
        self.start_turn()
        fyi = self.send("task 12 went to review", fyi=True)
        self.assertEqual((self.msg(fyi)["state"], self.notes()), ("aside", []))
        self.ev("turn.result", "devops", text="done")
        if self.st["sessions"]["devops"]["state"] == "busy":
            self.assertEqual(self.notes(), [])
            self.ev("turn.stopped", "devops")
        (note,) = self.notes()
        (typed,) = self.typed(note["id"])
        self.assertIn("task 12 went to review", typed["text"])

    def test_an_ordinary_message_in_the_queue_carries_it(self):
        self.start_turn()
        fyi = self.send("task 12 went to review", fyi=True)
        task = self.send("and renew the certificate", who=OWNER)
        self.assertEqual(self.msg(task)["state"], "queued")
        self.end_turn()
        self.assertEqual(self.notes(), [])
        (typed,) = self.typed(task)
        self.assertIn("task 12 went to review", typed["text"])
        self.assertEqual(self.msg(fyi)["with"], task)

    def test_a_sleeping_or_parked_session_is_not_woken(self):
        for state in ("parked", "asleep", "retired", "dialog", "starting"):
            with self.subTest(state=state):
                self.setUp()
                self.ev("session.parked", "devops", channel="core")
                self.st["sessions"]["devops"]["state"] = state
                self.acts.clear()
                fyi = self.send("task 12 went to review", fyi=True)
                self.assertEqual([n for n in self.notes() if n["session"] == "devops"], [])
                self.assertEqual([a for a in self.acts if a.get("session") == "devops"
                                  and a["do"] in ("spawn", "type")], [])
                self.assertEqual(self.st["sessions"]["devops"]["state"], state)
                if state != "retired":   # one handed in passes it to whoever raised it (here the hub), as before
                    self.assertEqual((self.msg(fyi)["state"], self.msg(fyi)["session"]), ("aside", "devops"))

    def test_woken_by_a_message_it_rides_with_that_one(self):
        self.ev("session.parked", "devops", channel="core")
        fyi = self.send("task 12 went to review", fyi=True)
        task = self.send("renew the certificate", who=OWNER)
        self.ev("session.started", "devops")
        self.assertEqual(self.notes(), [])
        (typed,) = self.typed(task)
        self.assertIn("task 12 went to review", typed["text"])
        self.assertEqual(self.msg(fyi)["with"], task)

    def test_not_to_a_stopped_one_or_one_with_an_unread_line(self):
        for mark in ({"stopped": {"ts": 1, "by": "owner"}}, {"stdin_unread": True}, {"closing": "ready"}):
            with self.subTest(mark=mark):
                self.setUp()
                self.st["sessions"]["devops"].update(mark)
                self.send("task 12 went to review", fyi=True)
                self.assertEqual(self.notes(), [])

    def test_once_also_when_the_journal_is_folded_again(self):
        fyi = self.send("task 12 went to review", fyi=True)
        self.send("and the key is rotated", fyi=True, to="maps", who={**MAPS, "sender": "devops"})
        self.ev("session.started", "devops")   # the process came up again (a restart) before the note was read
        self.ev("turn.started", "devops", marker=self.notes()[0]["id"], prompt_head="…")
        self.end_turn()
        self.ev("turn.started", "maps", marker=[n for n in self.notes() if n["session"] == "maps"][0]["id"],
                prompt_head="…")
        self.end_turn("maps")
        self.assertEqual(sorted(n["session"] for n in self.notes()), ["devops", "maps"])
        self.assertEqual(self.msg(fyi)["state"], "delivered")
        st = reducer.empty()
        for e in self.log:   # the core restarted: it folds its journal anew
            st, _acts, _why = reducer.reduce(st, e)
        self.assertEqual(sorted(n["id"] for n in self.notes(st)), sorted(n["id"] for n in self.notes()))
        self.assertEqual(st["messages"], self.st["messages"])

    def test_a_typing_given_up_does_not_make_a_note_again_and_again(self):
        self.send("task 12 went to review", fyi=True)
        (note,) = self.notes()
        while self.msg(note["id"])["state"] == "typing":   # the process does not read its stdin: every attempt fails
            self.ev("timer.fired", note["id"], attempt=self.msg(note["id"])["attempt"])
        self.assertEqual(self.msg(note["id"])["state"], "failed")
        self.tick()
        self.tick()
        self.assertEqual(len(self.notes()), 1)   # its next ordinary message carries the "FYI"
        task = self.send("renew the certificate", who=OWNER)
        self.assertIn("task 12 went to review", self.typed(task)[0]["text"])

    def test_moved_to_the_raiser_of_an_executor_that_handed_in_it_goes_in_the_same_event(self):
        # the queue pump moves an "FYI" of an executor asleep on purpose to whoever raised it: that one, free, gets it
        # in this event, not at some later unrelated one
        self.start_turn("maps")
        self.ev("message.received", None, to="maps", text="the key is rotated", fyi=True, channel="session",
                owner=False, sender="hub")
        fyi = f"m{self.seq}"
        self.st["sessions"]["maps"].update(state="retired", raised_by="devops", role="executor")
        self.acts.clear()
        self.tick()
        self.assertEqual(self.msg(fyi)["session"], "devops")
        (note,) = self.notes()
        self.assertEqual(note["session"], "devops")
        (typed,) = self.typed(note["id"])
        self.assertIn("the key is rotated", typed["text"])

    def test_not_when_its_next_line_would_relaunch_it(self):
        # a reset browser, another account, with no background work: the line would first restart the process (release and
        # --resume)
        for mark in ({"browser_stale": True}, {"account": True}):
            with self.subTest(mark=mark):
                got = []
                for on in (True, False):   # the same actions as with the switch off: no relaunch of its own
                    self.ON = on
                    self.setUp()
                    with unittest.mock.patch.object(reducer, "_account_stale",
                                                    lambda st, sess, a=mark.get("account"): bool(a)):
                        self.st["sessions"]["devops"].update({k: v for k, v in mark.items() if k != "account"})
                        self.acts.clear()
                        fyi = self.send("task 12 went to review", fyi=True)
                        self.ev("message.received", None, to="maps", text="unrelated", channel="web", owner=True)
                    self.assertEqual((self.notes(), self.msg(fyi)["state"]), ([], "aside"))
                    got.append([a for a in self.acts if a.get("session") == "devops"])
                self.assertEqual(got[0], got[1])
        self.ON = True

    def waiting(self, **mark):
        """devops is free, its background command runs and its relaunch waits for it."""
        self.setUp()
        self.st["sessions"]["devops"].update(mark, background=dict(WORK))
        self.acts.clear()

    def did(self, *what):
        return [a["do"] for a in self.acts if a.get("session") == "devops" and a["do"] in what]

    def test_a_relaunch_waiting_for_the_background_does_not_hold_it(self):
        # new tools, a mini-hub change, a reset browser: the relaunch waits for the background work, hours at times, and
        # so did the "FYI"; it goes to the process that runs, which keeps its work, and the relaunch comes after it
        for mark in ({"dirty": True}, {"respawn_minihub": True}, {"browser_stale": True}):
            with self.subTest(mark=mark):
                self.waiting(**mark)
                fyi = self.send("task 12 went to review", fyi=True)
                (note,) = self.notes()
                self.assertEqual((len(self.typed(note["id"])), self.did("release", "spawn")), (1, []))
                self.ev("turn.started", "devops", marker=note["id"], prompt_head="…")
                self.end_turn()
                self.tick()
                self.assertEqual((self.msg(fyi)["state"], len(self.notes()), self.did("release", "spawn")),
                                 ("delivered", 1, []))
                self.assertEqual(list(self.st["sessions"]["devops"]["background"]), ["b1"])
                self.ev("session.background", "devops", tasks=[])
                self.tick()
                if "browser_stale" not in mark:   # a reset browser waits for a message, as before
                    self.assertEqual(self.did("release")[:1], ["release"])
                self.assertEqual(len(self.notes()), 1)

    def test_the_owners_send_now_does_not_cut_the_background_either(self):
        for mark in ({"dirty": True}, {"respawn_minihub": True}, {"browser_stale": True}):
            with self.subTest(mark=mark):
                self.ON = False
                self.waiting(**mark)
                fyi = self.send("task 12 went to review", fyi=True)
                self.assertIsNone(self.ev("message.fyi_now", "devops", **OWNER))
                self.assertIsNone(self.ev("message.fyi_now", "devops", **OWNER))   # pressed twice: one note
                (note,) = [m for m in self.st["messages"].values() if m.get("fyi_now")]
                self.assertEqual((self.msg(fyi)["with"], len(self.typed(note["id"])), self.did("release", "spawn")),
                                 (note["id"], 1, []))
                self.assertEqual(list(self.st["sessions"]["devops"]["background"]), ["b1"])
        self.ON = True

    def test_an_ordinary_message_relaunches_as_before(self):
        self.waiting(dirty=True)
        self.send("renew the certificate", who=OWNER)
        self.assertEqual(self.did("release", "spawn"), ["release", "spawn"])

    def test_what_was_asked_for_by_name_is_not_held_by_the_note(self):
        self.waiting(dirty=True, respawn_now=True)   # hub session reload, a revoked tool: at once, whatever runs
        self.send("task 12 went to review", fyi=True)
        self.assertEqual((self.did("release", "spawn"), self.notes()), (["release", "spawn"], []))

    def test_a_journal_of_an_earlier_core_folds_as_it_did(self):
        for core in ({}, {fyifree.MARK: 1}):
            with self.subTest(core=core):
                self.CORE = core
                self.waiting(dirty=True)
                self.ev("core.started", None, pid=2, i18n=1)   # an earlier core, also one rolled back to
                self.send("task 12 went to review", fyi=True)
                self.assertEqual(self.notes(), [])
                self.ev("message.fyi_now", "devops", **OWNER)
                self.assertEqual(self.did("release", "spawn"), ["release", "spawn"])
        # a snapshot an earlier core wrote after this one: the field is there, of another start
        self.CORE = {fyifree.MARK: 1}
        self.setUp()
        self.st["started_seq"] += 1
        self.assertFalse(fyifree.no_relaunch(self.st))

    def test_on_the_old_account_while_its_background_runs_it_goes(self):
        # _pump types on the old account without a relaunch then: so does the note
        with unittest.mock.patch.object(reducer, "_account_stale", lambda st, sess: True), \
                unittest.mock.patch.object(reducer.restart, "working", lambda sess, ts: True), \
                unittest.mock.patch.object(reducer, "_account_refuses", lambda st, sess, ts: False):
            self.send("task 12 went to review", fyi=True)
            (note,) = self.notes()
            self.assertEqual(len(self.typed(note["id"])), 1)
            self.assertEqual([a for a in self.acts if a.get("session") == "devops" and a["do"] == "release"], [])

    def test_the_cores_own_note_rides_along_but_starts_no_turn(self):
        # "the core fast-forwarded your folder" and the like: 43 of 73 such turns in a week of a hub's journal
        core = reducer.new_message(self.st, "m900", "devops", "the core fast-forwarded your folder", 1100,
                                   origin=forms.ORIGIN_CORE, fyi=True)["id"]
        self.tick()
        self.assertEqual((self.msg(core)["state"], self.notes()), ("aside", []))
        self.send("task 12 went to review", fyi=True)
        (note,) = self.notes()
        (typed,) = self.typed(note["id"])
        self.assertIn("fast-forwarded your folder", typed["text"])
        self.assertEqual(self.msg(core)["with"], note["id"])

    def test_the_turn_counts_as_raised_by_the_hub(self):
        self.send("task 12 went to review", fyi=True)
        (note,) = self.notes()
        self.assertEqual(forms.turn_cause(note), forms.OTHER)
        self.assertIsNone(forms.turn_cause({**note, "fyi_free": False}))   # the owner's "Send now": his turn


class Off(Base):
    ON = False

    def test_off_by_default_it_waits_for_the_next_message(self):
        fyi = self.send("task 12 went to review", fyi=True)
        self.assertEqual((self.msg(fyi)["state"], self.notes(), self.typed(fyi)), ("aside", [], []))
        self.assertNotIn(fyifree.KEY, self.st["owner"])
        self.start_turn()
        self.end_turn()
        self.assertEqual(self.notes(), [])

    def test_turned_off_again_it_stops(self):
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=True)
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=False)
        self.assertNotIn(fyifree.KEY, self.st["owner"])
        self.send("task 12 went to review", fyi=True)
        self.assertEqual(self.notes(), [])
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free="yes")   # only true turns it on
        self.assertNotIn(fyifree.KEY, self.st["owner"])

    def test_turned_on_later_a_free_session_gets_what_waits(self):
        self.send("task 12 went to review", fyi=True)
        self.ev("owner.settings", None, timezone="UTC", fyi_when_free=True)
        (note,) = self.notes()
        self.assertEqual(len(self.typed(note["id"])), 1)


class Switch(unittest.TestCase):
    """The key reaches the state only as set (a hub that never set it keeps its journal as it was), and the Settings
    page writes it."""

    def hub(self, cfg):
        import platforms
        import tempfile
        from core.daemon import Hub
        state, registry = tempfile.mkdtemp(prefix="fyi-"), tempfile.mkdtemp()
        for path in (state, registry):
            self.addCleanup(platforms.current.rmtree, path)
        h = Hub(state, type("H", (), {"alive": lambda s, n: True})(), registry_dir=registry)
        h.read_config = lambda: cfg
        h.load_catalog()
        return h

    def test_off_by_default_and_nothing_in_the_journal(self):
        h = self.hub({})
        self.assertNotIn(fyifree.KEY, h.state["owner"])
        self.assertFalse(fyifree.on(h.state))
        from core import catalog
        self.assertIs(catalog.DEFAULTS[fyifree.KEY], False)

    def test_the_key_turns_it_on_and_off(self):
        cfg = {fyifree.KEY: True}
        h = self.hub(cfg)
        self.assertTrue(fyifree.on(h.state))
        cfg[fyifree.KEY] = False
        h.load_catalog()
        self.assertFalse(fyifree.on(h.state))
        self.assertNotIn(fyifree.KEY, h.state["owner"])

    def test_a_value_that_is_not_true_is_off(self):
        self.assertFalse(fyifree.on(self.hub({fyifree.KEY: "yes"}).state))

    def test_the_settings_row(self):
        from modules.web import settings
        self.assertEqual(settings.validate(fyifree.KEY, True), (True, None))
        self.assertIsNotNone(settings.validate(fyifree.KEY, "yes")[1])
        row = {r["key"]: r for r in settings.view({}, {})}[fyifree.KEY]
        self.assertIs(row["value"], False)
        cfg = {}
        settings.put(cfg, fyifree.KEY, True)
        self.assertEqual(cfg, {fyifree.KEY: True})   # a top-level key: the core reads it (Hub.load_catalog)


if __name__ == "__main__":
    unittest.main()
