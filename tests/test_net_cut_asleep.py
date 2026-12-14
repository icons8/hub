"""An outage longer than two minutes, a hub's report (09–11.12, a laptop that slept or was carried between networks
with executors at work). Two things left the work standing after the Claude API answered again:

- an executor whose turn the network cut is idle with its task "stopped", so two minutes later the core put it to
  sleep (retired) — and the continuation the core owed it (net_cut) was dropped, since only a working or parked session
  got it. Its lead found each one and woke it by hand. Now the core wakes it with its task, as it does an executor cut
  by a limit when the window resets;
- while the network was down the queue went on starting turns on the lead (the STOPPED notes of those executors, one
  after another): each failed in three minutes and counted against NET_TRIES, which is there for continuations that
  fail while the probe passes. Twelve notes later the lead had none left and nothing continued it. Now only a
  continuation that failed counts."""
import tests  # noqa: F401 - ignore the machine's settings
import json
import unittest

from core import executors, reducer
from tests.test_net_cut import AGAIN, NET, OWNER, Folding, by

CORE = {"channel": "core"}


class Raised(Folding):
    def setUp(self):
        super().setUp()
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")
        self.ev("session.requested", "frontend", cwd="/fe", session_id="s-fe", role="agent", about="Frontend", **OWNER)
        self.ev("session.started", "frontend")

    def raise_one(self, name, raiser="frontend"):
        self.assertIsNone(self.ev("task.run_requested", name, task="fix CI", **by(raiser)))
        for t, e, d in executors.events_for(self.st, name, self.st["runs"][name], cwd="/x", worktree=None):
            self.assertIsNone(self.ev(t, e, **d))
        self.ev("session.started", name)
        (d,) = [d for d in self.st["delegations"].values() if d["session"] == name]
        self.ev("turn.started", name, marker=d["message"])
        return d["id"]

    def cut(self, name, text=NET):
        self.ev("turn.result", name, text=text, is_error=True)
        self.ev("turn.stopped", name)

    def cut_and_retire(self, name, did):
        """The network cut its turn; idle for RETIRE_AFTER with the network still down, the core put it to sleep."""
        self.cut(name)
        self.assertEqual(self.st["delegations"][did]["state"], "stopped")
        self.assertIn((("sleep", name)), executors.retiring(self.st, self.st["sessions"][name]["since"] + executors.RETIRE_AFTER))
        self.assertIsNone(self.ev("session.close_requested", name, retire=True))
        self.assertEqual(self.st["sessions"][name]["state"], "retired")

    def timer(self, name):
        return [t for t in self.timers() if t[1] == reducer.NET_TIMER + name]

    def api_answers(self, name):
        """hubd fires the n: timer once the term is up and the probe gets an answer from the API."""
        (due, key, n), = self.timer(name)
        self.assertIsNone(self.ev("timer.fired", key, ts=due, attempt=n))

    def texts(self, name):
        return [str(m["text"]) for m in self.st["messages"].values() if m["session"] == name]


class Asleep(Raised, unittest.TestCase):
    def test_an_executor_put_to_sleep_during_the_outage_is_woken_with_its_task_when_the_api_answers(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        self.assertEqual(len(self.timer("frontend-ci")), 1, "asleep, the core still owes it the continuation")
        self.api_answers("frontend-ci")
        x = self.st["sessions"]["frontend-ci"]
        self.assertEqual(x["state"], "starting")
        self.assertNotIn("net_cut", x)
        (go,) = self.continuations("frontend-ci")
        self.assertEqual((go["origin"], go.get("for_delegation")), (reducer.forms.ORIGIN_CORE, did))
        self.assertEqual([m[2] for m in go["l10n"]], ["core.msg.net_cut"])   # the owner reads it in his language
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.assertEqual(self.st["delegations"][did]["message"], go["id"])
        self.assertEqual(self.timers(), [])

    def test_it_is_woken_once(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        self.api_answers("frontend-ci")
        self.ev("timer.fired", reducer.NET_TIMER + "frontend-ci", attempt=0)   # a stale timer
        self.assertEqual(len(self.continuations("frontend-ci")), 1)

    def test_the_task_record_says_why_it_was_woken(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        (due, key, n), = self.timer("frontend-ci")
        self.st, acts, _ = reducer.reduce(self.st, {"seq": self.seq + 1, "ts": due, "type": "timer.fired", "entity": key,
                                                    "data": {"attempt": n}})
        (note,) = [str(a["text"]) for a in acts if a.get("do") == "task_note" and a["delegation"] == did]
        self.assertEqual(note, "frontend-ci woken: the network cut its turn, the Claude API answers again")

    def test_one_a_person_stopped_after_the_cut_is_left_asleep(self):
        did = self.raise_one("frontend-ci")
        self.cut("frontend-ci")
        self.assertIsNone(self.ev("session.stop_requested", "frontend-ci", **OWNER))
        x = self.st["sessions"]["frontend-ci"]
        self.assertEqual((x["state"], x["stopped"]["by"]), ("retired", "owner"))
        for t in self.timer("frontend-ci"):   # a timer still listed is a fact with no consequences
            self.ev("timer.fired", t[1], ts=t[0], attempt=t[2])
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "retired")
        self.assertEqual(self.continuations("frontend-ci"), [])
        self.assertEqual(self.timers(), [])
        self.assertEqual(self.st["delegations"][did]["state"], "stopped")

    def test_one_whose_task_was_accepted_meanwhile_is_left_asleep(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        self.st["delegations"][did]["state"] = "done"
        self.api_answers("frontend-ci")
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "retired")
        self.assertEqual(self.continuations("frontend-ci"), [])
        self.assertEqual(self.timers(), [])

    def test_one_its_raiser_woke_first_gets_no_second_continuation(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        self.assertIsNone(self.ev("message.received", None, to="frontend-ci", text="go on", wake=True, about=did,
                                  **by("frontend")))
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "starting")
        self.assertEqual(self.timers(), [])   # a message on its way starts the turn
        self.ev("timer.fired", reducer.NET_TIMER + "frontend-ci", attempt=0)
        self.assertEqual(self.continuations("frontend-ci"), [])

    def test_with_the_raisers_places_taken_it_waits_in_the_queue_and_is_woken_when_one_frees_up(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        live = [f"frontend-{i}" for i in range(executors.LIMIT_SPECIALIST)]
        for n in live:
            self.raise_one(n)
        self.api_answers("frontend-ci")
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "retired")
        run = self.st["runs"]["frontend-ci"]
        self.assertEqual((run["state"], run["by"], run["wake"]["about"]), ("queued", "frontend", did))
        self.assertEqual(self.continuations("frontend-ci"), [])
        self.assertEqual(self.timers(), [])
        self.st = json.loads(json.dumps(self.st))   # reloaded from state.json meanwhile: plain data, no text objects
        self.ev("turn.result", live[0], text="done")
        self.ev("turn.stopped", live[0])
        self.assertIsNone(self.ev("session.close_requested", live[0], retire=True))
        self.assertEqual(executors.promotable(self.st, 1000), ["frontend-ci"])
        self.assertIsNone(self.ev("task.run_ready", "frontend-ci", **CORE, owner=False))
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "starting")
        (go,) = self.continuations("frontend-ci")   # the network's words, not the limit's
        self.assertEqual((go["origin"], go.get("for_delegation")), (reducer.forms.ORIGIN_CORE, did))
        self.assertEqual([m[2] for m in go["l10n"]], ["core.msg.net_cut"])
        self.assertEqual(self.st["delegations"][did]["state"], "working")

    def test_one_the_core_may_not_wake_is_reported_to_whoever_raised_it(self):
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        self.st["owner"]["parallel"] = 0
        self.api_answers("frontend-ci")
        x = self.st["sessions"]["frontend-ci"]
        self.assertEqual(x["state"], "retired")
        self.assertNotIn("net_cut", x)
        (note,) = [t for t in self.texts("frontend") if "stayed asleep" in t]
        self.assertIn("hub session wake frontend-ci", note)
        self.assertIn(did, note)
        self.assertIn("API answers again", note)
        self.assertNotIn("limit", note.lower())

    def test_woken_and_cut_again_it_is_not_woken_for_ever(self):
        # the probe passes and its turns still fail: each wake is a continuation that failed, NET_TRIES of them at most
        did = self.raise_one("frontend-ci")
        self.cut_and_retire("frontend-ci", did)
        wakes = 0
        while self.timer("frontend-ci") and wakes < reducer.NET_TRIES + 5:
            self.api_answers("frontend-ci")
            wakes += 1
            self.ev("session.started", "frontend-ci")
            self.ev("turn.started", "frontend-ci", marker=self.continuations("frontend-ci")[-1]["id"])
            self.cut("frontend-ci")
            self.assertIsNone(self.ev("session.close_requested", "frontend-ci", retire=True))
        self.assertEqual(wakes, reducer.NET_TRIES)   # as many as a session that stays awake gets (tests/test_net_cut.py)

    def test_an_executor_still_awake_continues_as_before(self):
        did = self.raise_one("frontend-ci")
        self.cut("frontend-ci")
        self.api_answers("frontend-ci")
        self.assertEqual(self.st["sessions"]["frontend-ci"]["state"], "idle")
        (go,) = self.continuations("frontend-ci")
        self.assertEqual(go.get("for_delegation"), did)


class QueuedNotes(Folding, unittest.TestCase):
    """The lead's side of the same outage."""

    def setUp(self):
        super().setUp()
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", role="agent", about="Maps", **OWNER)
        self.ev("session.started", "maps")

    def note(self, text="STOPPED d1: maps-ci — the turn broke off with an error"):
        """A message the queue hands the session while the network is down: its turn fails like the one before."""
        self.ev("message.received", None, to="maps", text=text, **CORE)
        self.ev("turn.started", "maps", marker=f"m{self.seq}")
        self.ev("turn.result", "maps", text=NET, is_error=True)

    def test_turns_the_queue_started_during_the_outage_do_not_use_up_the_continuations(self):
        for _ in range(reducer.NET_TRIES + 3):
            self.note()
        self.assertEqual(self.st["sessions"]["maps"]["net_tries"], 1)   # one outage: the first cut's try
        self.assertEqual(len(self.timers()), 1, "the lead is still owed its continuation")
        self.fire()
        self.assertEqual(len(self.continuations("maps")), 1)

    def test_their_pause_does_not_grow(self):
        self.note()
        (first, _, _), = self.timers()
        wait = first - self.st["sessions"]["maps"]["net_cut"]["ts"]
        for _ in range(5):
            self.note()
        (due, _, _), = self.timers()
        self.assertEqual(due - self.st["sessions"]["maps"]["net_cut"]["ts"], wait)

    def test_a_continuation_that_fails_still_counts_and_the_core_gives_up_as_before(self):
        self.note()
        fired = 0
        while self.timers() and fired < reducer.NET_TRIES + 5:
            self.fire()
            fired += 1
            self.ev("turn.started", "maps", marker=self.continuations("maps")[-1]["id"])
            self.ev("turn.result", "maps", text=NET, is_error=True)
            self.note()   # and a queued note fails between every two of them
        self.assertEqual(fired, reducer.NET_TRIES)   # as without the notes (tests/test_net_cut.py)
        self.note()
        self.assertEqual(self.timers(), [])   # given up: a note does not start it again

    def test_a_continuation_read_together_with_a_queued_note_counts(self):
        self.note()
        self.fire()
        go = self.continuations("maps")[-1]["id"]
        self.ev("message.received", None, to="maps", text="one more", **CORE)
        self.ev("turn.started", "maps", marker=f"m{self.seq}", also=[go])
        self.ev("turn.result", "maps", text=NET, is_error=True)
        self.assertEqual(self.st["sessions"]["maps"]["net_tries"], 2)

    def test_after_a_good_turn_the_next_outage_starts_anew(self):
        self.note()
        self.fire()
        self.ev("turn.started", "maps", marker=self.continuations("maps")[-1]["id"])
        self.ev("turn.result", "maps", text="done")
        self.assertNotIn("net_tries", self.st["sessions"]["maps"])
        self.assertNotIn("net_go", self.st["sessions"]["maps"])
        self.note()
        self.assertEqual(self.st["sessions"]["maps"]["net_tries"], 1)
        self.assertEqual(len(self.timers()), 1)


if __name__ == "__main__":
    unittest.main()
