"""`hub send` and `hub session wake` tell the sender that the letter wakes its own sleeping executor past its limit:
the letter goes at once as before (the same fact), only one line more is printed."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock

from core import executors, spool
from tests import test_minihub
from tests.test_minihub import OWNER
from tests.waiting import until

HUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
LINE = "this wakes maps: 2 executors will be working, your limit is 1; next time wait for one to finish (hub status)"


class Case(test_minihub.Delegating):
    places = 1

    def setUp(self):
        super().setUp()
        self.parallel(self.places)
        self.task_of_maps = self.executor("maps")

    def executor(self, name):
        """name, raised by notes, handed in its task and still idle: the task's id."""
        self.assertIsNone(self.run_task(name))
        self.start(name)
        return self.executor_done(name)[0]["id"]

    def parked(self):
        self.assertIsNone(self.ev("session.parked", "maps", channel="core"))
        self.assertEqual(self.st["sessions"]["maps"]["state"], "parked")

    def asleep(self):
        self.ev("session.ended", "maps", reason="logout")
        self.assertEqual(self.st["sessions"]["maps"]["state"], "asleep")

    def busy_place(self, name="tiles"):
        """One more executor of notes at work: with one place, none is left."""
        self.assertIsNone(self.run_task(name))
        self.start(name)

    def folder_of_journal(self):
        tmp = tempfile.mkdtemp(prefix="wake-note-")
        self.addCleanup(self.drop, tmp)
        with open(os.path.join(tmp, "journal.jsonl"), "w", encoding="utf-8") as f:
            for e in self.events:
                f.write(json.dumps(e) + "\n")
        return tmp

    def drop(self, tmp):
        import platforms
        platforms.current.rmtree(tmp)

    def cli(self, *args, me="notes", folder=None, wait="0"):
        tmp = folder or self.folder_of_journal()
        env = {**os.environ, "HUB_STATE_DIR": tmp, "HUB_CLI_WAIT": wait}
        env.pop("HUB_SESSION", None)
        if me:
            env["HUB_SESSION"] = me
        r = subprocess.run([sys.executable, HUB, *args], env=env, capture_output=True, text=True, encoding="utf-8")
        return r, [e for _, e in spool.take(os.path.join(tmp, "spool"))]

    def says(self, *args, me="notes", line=LINE):
        """The command prints the line once; the facts it sends."""
        r, got = self.cli(*args, me=me)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.count(line), 1, r.stdout)
        return r, got

    def silent(self, *args, me="notes"):
        r, got = self.cli(*args, me=me)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("this wakes", r.stdout)
        self.assertNotIn("Traceback", r.stderr)
        return r, got

    def letter(self, got):
        """The one fact sent, without the label of this call."""
        (ev,) = got
        return ev["type"], {k: v for k, v in ev["data"].items() if k != "req"}


class Full(Case):
    def setUp(self):
        super().setUp()
        self.parked()
        self.busy_place()

    def test_a_letter_to_a_parked_executor_says_the_limit_is_passed_and_goes_as_before(self):
        _, got = self.says("send", "maps", "look again")
        self.assertEqual(self.letter(got), ("message.received", {
            "to": "maps", "text": "look again", "channel": "session", "owner": False, "sender": "notes"}))
        self.assertIsNone(self.ev(got[0]["type"], got[0]["entity"], **got[0]["data"]))
        self.assertEqual(self.st["messages"][f"m{self.seq}"]["session"], "maps")   # delivered to it, not queued
        self.assertNotIn("maps", self.st.get("runs") or {})

    def test_a_rework_of_its_task_says_it_too(self):
        _, got = self.says("session", "wake", "maps", "--about", self.task_of_maps, "fix the review")
        self.assertEqual(self.letter(got), ("message.received", {
            "to": "maps", "text": "fix the review", "wake": True, "about": self.task_of_maps, "channel": "session",
            "owner": False, "sender": "notes"}))
        self.assertIsNone(self.ev(got[0]["type"], got[0]["entity"], **got[0]["data"]))
        self.assertEqual(self.st["messages"][f"m{self.seq}"]["session"], "maps")

    def test_a_wake_with_no_words_says_it_too(self):
        _, got = self.says("session", "wake", "maps")
        self.assertEqual((got[0]["type"], got[0]["entity"]), ("session.wake_requested", "maps"))
        self.assertIsNone(self.ev(got[0]["type"], got[0]["entity"], **got[0]["data"]))
        self.assertEqual(self.st["sessions"]["maps"]["state"], "starting")   # at once, past the queue

    def test_an_addition_with_the_number_of_the_task_says_it_too(self):
        self.says("send", "maps", "--about", self.task_of_maps, "also the docs")


    def test_a_broken_settings_file_does_not_take_the_line_away(self):
        """hubd goes on by its earlier settings; the line needs only the hub's name from them."""
        tmp = self.folder_of_journal()
        with open(os.path.join(tmp, "hub.json"), "w", encoding="utf-8") as f:
            f.write("{,")
        with mock.patch.dict(os.environ, {"HUB_CONFIG": os.path.join(tmp, "hub.json")}):
            r, _ = self.cli("send", "maps", "look again", folder=tmp)
        self.assertEqual((r.returncode, r.stdout.count(LINE)), (0, 1), r.stderr)


class Asleep(Case):
    def test_a_letter_to_an_asleep_executor_says_it(self):
        self.asleep()
        self.busy_place()
        self.says("send", "maps", "look again")

    def test_a_request_already_let_up_holds_its_place(self):
        self.parked()
        self.assertIsNone(self.run_task("tiles"))
        self.assertEqual(self.state_of("tiles"), "ready")
        self.says("send", "maps", "look again")


class Silent(Case):
    def test_a_free_place(self):
        self.parked()
        self.silent("send", "maps", "look again")
        self.silent("session", "wake", "maps", "--about", self.task_of_maps, "fix the review")

    def test_an_executor_that_takes_its_place_already(self):
        self.silent("send", "maps", "look again")   # idle: the one place is its own
        self.ev("turn.started", "maps", marker=None)
        self.busy_place()   # over the limit already, and this letter adds nobody
        self.silent("send", "maps", "look again")
        self.silent("session", "wake", "maps", "--about", self.task_of_maps, "fix the review")

    def test_one_that_handed_in_goes_through_the_queue_of_the_core(self):
        self.ev("session.stop_requested", "maps", **OWNER)
        self.assertTrue(executors.dormant(self.st["sessions"]["maps"]))
        self.busy_place()
        self.silent("session", "wake", "maps", "--about", self.task_of_maps, "fix the review")
        self.silent("send", "maps", "look again")

    def test_the_owner_the_hub_and_another_session(self):
        self.parked()
        self.busy_place()
        for me in (None, "hub", "api-x"):
            self.silent("send", "maps", "look again", me=me)
            self.silent("send", "maps", "--about", self.task_of_maps, "look again", me=me)
            self.silent("session", "wake", "maps", "--about", self.task_of_maps, "look again", me=me)
            self.silent("session", "wake", "maps", me=me)

    def test_for_information(self):
        self.parked()
        self.busy_place()
        self.silent("send", "maps", "--fyi", "CI is green")

    def test_a_session_that_is_not_its_executor(self):
        self.parked()
        self.busy_place()
        self.silent("send", "api-x", "look again")

    def test_a_state_without_the_fields_of_today(self):
        old = {"aliases": {}, "sessions": {"notes": {"name": "notes", "state": "idle"}, "maps": {
            "name": "maps", "state": "parked", "role": "executor", "raised_by": "notes"}}}   # no requests, no settings
        self.assertFalse(executors.over_limit(old, {"to": "maps", "sender": "notes"}))
        self.assertFalse(executors.over_limit(old, {"sender": "notes"}))
        self.assertFalse(executors.over_limit({"aliases": {}, "sessions": {}}, {"to": "maps"}))


class Unreadable(Case):
    """The line is only a word to the sender: a state that cannot be read must not keep the letter from leaving."""

    def test_the_letter_leaves_without_the_line(self):
        tmp = tempfile.mkdtemp(prefix="wake-note-")
        self.addCleanup(self.drop, tmp)
        os.mkdir(os.path.join(tmp, "journal.jsonl"))   # opening a folder fails on every system
        r, got = self.cli("session", "wake", "maps", "--about", self.task_of_maps, "fix the review", folder=tmp)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("this wakes", r.stdout)
        self.assertEqual(self.letter(got)[1]["text"], "fix the review")


class MorePlaces(Case):
    places = 3

    def test_the_line_counts_the_places_taken(self):
        self.parked()
        for name in ("tiles", "docs-1"):
            self.busy_place(name)
        self.silent("send", "maps", "look again")   # one of three is free
        self.busy_place("docs-2")
        self.says("send", "maps", "look again", line="this wakes maps: 4 executors will be working, your limit is 3;")


class Recorded(Case):
    """The core answers within the wait: the line comes after "accepted", and not at all for a refused letter."""

    def answered(self, refused=None):
        self.parked()
        self.busy_place()
        tmp = self.folder_of_journal()
        inbox = os.path.join(tmp, "spool")

        def core():
            taken = until(lambda: [e for _, e in spool.take(inbox)], timeout=60)
            ev = {"seq": self.seq + 1, "ts": 2000, "type": taken[0]["type"], "entity": None, "data": taken[0]["data"]}
            lines = [ev] + ([{"seq": ev["seq"] + 1, "ts": 2000, "type": "core.rejected", "entity": None,
                              "data": {"of": ev["seq"], "reason": refused}}] if refused else [])
            with open(os.path.join(tmp, "journal.jsonl"), "a", encoding="utf-8") as f:
                f.write("".join(json.dumps(e) + "\n" for e in lines))

        thread = threading.Thread(target=core)
        thread.start()
        r, _ = self.cli("send", "maps", "look again", folder=tmp, wait="60")
        thread.join()
        return r

    def test_accepted(self):
        r = self.answered()
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertIn(f"#{self.seq + 1}", lines[0])
        self.assertEqual(lines[1:2], [LINE])

    def test_refused(self):
        r = self.answered(refused="no")
        self.assertNotEqual(r.returncode, 0)
        self.assertNotIn("this wakes", r.stdout)


if __name__ == "__main__":
    unittest.main()
