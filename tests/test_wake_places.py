"""The raiser's words to a sleeping executor take a place, as a new request does. An executor asleep after its task was
closed, or parked, rose at once past the raiser's ceiling: three were working, the raiser wrote to a fourth, and four
worked (a replay of a real journal). The words wait in the queue and arrive once; the owner and the hub wake at once."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import executors
from tests import test_minihub
from tests.test_minihub import OWNER, by


class Case(test_minihub.Delegating):
    hub_cli = test_minihub.Review2Cli.hub_cli

    def setUp(self):
        super().setUp()
        self.minihub(3)
        self.ev("core.started", task_about=2)

    def sleeper(self, name="maps-d", state="asleep", close=True):
        """name handed in; its raiser closed the task and it fell asleep the way any message wakes: the task."""
        self.assertIsNone(self.run_task(name))
        self.start(name)
        task = self.executor_done(name)[0]["id"]
        if close:
            self.assertIsNone(self.ev("delegation.done", task, **by("notes")))
        self.st["sessions"][name]["state"] = state
        return task

    def full(self):
        """Three executors of notes in a turn on their tasks: its ceiling."""
        for n in "abc":
            self.assertIsNone(self.run_task(f"maps-{n}"))
            self.start(f"maps-{n}")
            self.ev("turn.started", f"maps-{n}", marker=self.task_of(f"maps-{n}")["message"])
        self.assertEqual(self.places(), 3)

    def task_of(self, name):
        return [d for d in self.st["delegations"].values() if d["session"] == name][-1]

    def places(self):
        return len(executors.live_of(self.st, "notes"))

    def say(self, text="fix the review", who="notes", to="maps-d", **data):
        return self.ev("message.received", to=to, text=text, **data, **(who if isinstance(who, dict) else by(who)))

    def got(self, text="fix the review", name="maps-d"):
        return [m for m in self.st["messages"].values() if m["session"] == name and m["text"] == text]

    def state(self, name="maps-d"):
        return self.st["sessions"][name]["state"]

    def frees(self, name="maps-a"):
        """An executor hands in and falls asleep; the daemon raises what may rise."""
        self.ev("turn.result", name, text="the build is verified, the report is attached")
        self.ev("turn.stopped", name)
        self.assertIsNone(self.ev("session.close_requested", name, retire=True, channel="core", owner=False))
        self.rise()

    def rise(self):
        for name in executors.promotable(self.st):
            self.assertIsNone(self.ev("task.run_ready", name, channel="core", owner=False))


class Ceiling(Case):
    def test_a_rework_of_a_closed_task_waits_for_a_place_and_its_result_comes_once(self):
        task = self.sleeper()
        self.full()
        self.assertIsNone(self.say(wake=True, about=task))
        self.assertEqual((self.state(), self.places(), self.got()), ("asleep", 3, []))
        self.assertEqual(self.st["delegations"][task]["state"], "done")   # not "in work" while it only waits
        self.assertIn("3 working executors", str(self.st["runs"]["maps-d"]["why"]))
        self.rise()
        self.assertEqual(self.state(), "asleep")
        self.frees()
        (msg,) = self.got()
        self.assertEqual((self.places(), "maps-d" in self.st["runs"]), (3, False))
        self.assertEqual(self.st["delegations"][task]["state"], "working")
        since = self.seq
        self.ev("session.started", "maps-d")
        self.turn("maps-d", msg["id"], "the review is fixed, the tests pass")
        self.assertEqual([m.get("task") for m in self.to("notes", since)], [task])
        self.rise()
        self.assertEqual(len(self.got()), 1)

    def test_a_plain_letter_to_an_asleep_or_a_parked_one_waits_too(self):
        for state in ("asleep", "parked"):
            for close in (True, False):
                with self.subTest(state=state, close=close):
                    self.setUp()
                    task = self.sleeper(state=state, close=close)
                    self.full()
                    self.assertIsNone(self.say(attachments=[{"path": "/w/a.png", "name": "a.png"}]))
                    self.assertEqual((self.state(), self.places(), self.got()), (state, 3, []))
                    self.frees()
                    (msg,) = self.got()
                    self.assertEqual(([a["path"] for a in msg["attachments"]], msg["sender"]), (["/w/a.png"], "notes"))
                    self.assertEqual(self.places(), 3)
                    if not close:   # handed in, not closed: the letter's turn continues it, as before
                        since = self.seq
                        self.ev("session.started", "maps-d")
                        self.turn("maps-d", msg["id"], "the review is fixed, the tests pass")
                        self.assertEqual([m.get("task") for m in self.to("notes", since)], [task])

    def test_a_letter_about_an_open_task_keeps_the_task(self):
        self.assertIsNone(self.run_task("maps-d"))
        self.start("maps-d")
        task = self.task_of("maps-d")
        self.st["sessions"]["maps-d"]["state"] = "asleep"   # its process was closed by hand in the middle of the task
        self.full()
        self.assertIsNone(self.say(about=task["id"]))
        self.assertEqual(self.got(), [])
        self.frees()
        (msg,) = self.got()
        self.assertEqual(msg.get("about"), task["id"])
        since = self.seq
        self.ev("session.started", "maps-d")
        self.turn("maps-d", msg["id"], "the review is fixed, the tests pass")
        self.assertEqual([m.get("task") for m in self.to("notes", since)], [task["id"]])

    def test_the_task_of_a_waiting_letter_closed_meanwhile_does_not_lose_the_letter(self):
        self.assertIsNone(self.run_task("maps-d"))
        self.start("maps-d")
        task = self.task_of("maps-d")["id"]
        self.st["sessions"]["maps-d"]["state"] = "asleep"
        self.full()
        self.assertIsNone(self.say(about=task))
        self.assertIsNone(self.ev("delegation.done", task, **by("notes")))
        self.frees()
        self.assertEqual((len(self.got()), self.st["runs"]), (1, {}))

    def test_two_letters_take_one_place_and_the_second_sender_is_told(self):
        self.sleeper()
        self.full()
        self.assertIsNone(self.say())
        self.assertIn("already in the queue", self.say("and the docs"))
        self.assertEqual(list(self.st["runs"]), ["maps-d"])
        self.frees()
        self.assertEqual((len(self.got()), self.got("and the docs")), (1, []))

    def test_a_bare_wake_is_refused_with_the_reason(self):
        self.sleeper()
        self.full()
        self.assertIn("cannot be woken now", self.ev("session.wake_requested", "maps-d", **by("notes")))
        self.assertEqual(self.state(), "asleep")

    def test_a_number_that_is_no_task_is_refused_at_once_not_from_the_queue(self):
        self.sleeper()
        self.full()
        self.assertIsNotNone(self.say(about="d99999"))
        self.assertEqual(self.st["runs"], {})

    def test_the_owners_words_only_the_hub_passes_on_are_refused_at_once_too(self):
        self.sleeper()
        self.full()
        self.assertIsNone(self.ev("message.received", to="notes", text="the owner's words", **OWNER))
        self.assertIsNotNone(self.say(**{"for": f"m{self.seq}"}))
        self.assertEqual((self.st["runs"], self.state()), ({}, "asleep"))


class AsBefore(Case):
    def test_with_a_place_it_wakes_at_once(self):
        task = self.sleeper()
        self.assertIsNone(self.say(wake=True, about=task))
        self.assertEqual((self.state(), len(self.got()), self.st["runs"]), ("starting", 1, {}))

    def test_the_owner_and_the_hub_wake_past_the_ceiling(self):
        for who in (OWNER, "hub"):
            for wake in ({}, {"wake": True}):
                with self.subTest(who=who, wake=wake):
                    self.setUp()
                    task = self.sleeper()
                    self.full()
                    self.assertIsNone(self.say(who=who, **wake, **({"about": task} if wake else {})))
                    self.assertNotIn("maps-d", self.st["runs"])
                    if wake or who == "hub":   # the owner's plain words to an executor go to its mini-hub
                        self.assertEqual(self.state(), "starting")

    def test_an_answer_of_another_session_wakes_it(self):
        self.sleeper(state="parked")
        self.full()
        self.assertIsNone(self.say(who="api-x"))
        self.assertEqual((self.state(), self.st["runs"]), ("starting", {}))

    def test_one_that_holds_a_place_does_not_queue_itself(self):
        self.full()
        for state in ("busy", "idle"):
            self.st["sessions"]["maps-a"]["state"] = state
            self.assertIsNone(self.say(f"more {state}", to="maps-a"))
            self.assertEqual((len(self.got(f"more {state}", "maps-a")), self.st["runs"]), (1, {}))

    def test_a_note_that_wakes_nobody_does_not_queue(self):
        self.sleeper()
        self.full()
        self.assertIsNone(self.say(fyi=True))
        self.assertEqual((self.state(), len(self.got()), self.st["runs"]), ("asleep", 1, {}))


class Told(Case):
    def test_the_sender_reads_that_the_letter_waits(self):
        from core import wakes
        self.sleeper()
        self.full()
        self.assertIsNone(self.say())
        self.assertEqual(wakes.queued_letter(self.st, self.seq), "maps-d")
        self.assertIsNone(wakes.queued_letter(self.st, self.seq - 1))
        import contextlib
        import importlib.machinery
        import importlib.util
        import io
        import os
        from unittest import mock
        path = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
        loader = importlib.machinery.SourceFileLoader("hub_cli_places", path)
        hub = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
        loader.exec_module(hub)
        with mock.patch.object(hub, "current", return_value=self.st), contextlib.redirect_stdout(io.StringIO()) as out:
            hub.busy_note(self.seq)
        self.assertIn("in the queue #1", out.getvalue())
        self.assertIn("hub task cancel maps-d", out.getvalue())


if __name__ == "__main__":
    unittest.main()
