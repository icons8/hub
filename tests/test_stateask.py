"""The read commands take from the running hubd only what they show (core/stateask.py): neither the state file nor the
journal is read; without hubd, with an older one or a silent one they read the files and print the same."""
import contextlib
import io
import json
import os
import sys
import tempfile
import threading
import types
import unittest
from unittest import mock

import platforms
from core import i18n, journal, reducer
from tests import cliprobe, winsafe

try:
    from core import stateask
except ImportError:   # the code before it: the tests below fail on what the commands read
    stateask = None


class Commands(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.st, cls.names = cliprobe.fleet()

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="stateask-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        env = mock.patch.dict(os.environ)
        env.start()
        self.addCleanup(env.stop)
        os.environ.pop("HUB_SESSION", None)
        st = self.st = json.loads(json.dumps({k: v for k, v in type(self).st.items() if not k.startswith("_")}))
        first = st["delegations"][self.names["parent"]]
        # the kinds of tasks and sessions the commands tell apart
        for i, state in enumerate(("working", "waiting-owner", "stopped", "replied", "done", "archived", "archived")):
            did = f"d{900 + i}"
            st["delegations"][did] = {**first, "id": did, "session": "maps", "state": state, "words": f"task {i}\nmore",
                                      "for": "q7" if i % 2 else None, "since": first["since"] + i}
        st["delegations"]["d910"] = {**first, "id": "d910", "session": "geo", "for_session": "maps", "parent": "d900",
                                     "minihub": True, "state": "working"}
        st["sessions"]["gone"] = {**st["sessions"]["geo"], "name": "gone", "state": "removed"}
        st["owner"] = {**(st.get("owner") or {}), "lang": "en"}
        with open(os.path.join(self.dir, "journal.jsonl"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"seq": st["seq"], "ts": 1.0, "type": "noop", "entity": None, "data": {}}) + "\n")
        journal.save_state(self.dir, st)
        self.hub = cliprobe.load(self.dir)
        self.reads = []
        real = journal.read_state_file
        patch = mock.patch.object(journal, "read_state_file", lambda d: self.reads.append(d) or real(d))
        patch.start()
        self.addCleanup(patch.stop)
        if stateask:
            self.addCleanup(i18n.offer, None)

    def serve(self):
        """What hubd does between its ticks, on a thread of the test."""
        if not stateask:
            return
        hub = types.SimpleNamespace(state_dir=self.dir, state=self.st, stopping=[])
        up = threading.Event()

        def run():
            while not hub.stopping:
                stateask.rest(hub, 0.01, 1)
                up.set()
        thread = threading.Thread(target=run)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(hub.stopping.append, True)
        self.assertTrue(up.wait(30))
        return hub

    def run_hub(self, *argv, me=None):
        out = io.StringIO()
        self.hub.ME = me
        self.reads.clear()
        with mock.patch.object(sys, "argv", ["hub", *argv]), contextlib.redirect_stdout(out):
            try:
                self.hub.main(list(argv))
            except SystemExit as e:
                out.write(f"exit {e.code}\n")
        return out.getvalue()

    LINES = [(["task", "list"], None), (["task", "list", "--all"], None), (["status"], None), (["status", "--all"], None),
             (["task", "show"], "maps"), (["task", "show"], None), (["task", "show", "nobody"], "maps"),
             *((["task", "show", ref], me) for ref in ("maps", "geo", "gone", "d900", "d902", "d904", "d905", "d910")
               for me in (None, "maps", "geo")), (["task", "show", "d900", "--full"], "maps"),
             (["task", "note", "progress"], "maps"), (["task", "note", "progress"], "gone")]

    def test_the_output_is_the_same_from_hubd_and_from_the_files_and_hubd_answers_without_reading_them(self):
        with mock.patch.object(self.hub, "put", lambda *a, **k: None), \
                mock.patch.object(self.hub.time, "time", lambda now=self.hub.time.time(): now):
            before = [self.run_hub(*argv, me=me) for argv, me in self.LINES]
        self.assertTrue(all(before))
        self.serve()
        with mock.patch.object(self.hub, "put", lambda *a, **k: None):
            for (argv, me), was in zip(self.LINES, before):
                with self.subTest(argv=argv, me=me):
                    self.assertEqual(self.run_hub(*argv, me=me), was)
                    self.assertEqual(self.reads, [])

    def test_outside_a_session_the_state_file_is_read_once(self):
        # the language of the output was read from the state file by itself: tens of MB parsed a second time
        os.environ.pop("HUB_LANG")
        for argv in (["task", "list"], ["status"], ["task", "show", "d900"]):
            with self.subTest(argv=argv), mock.patch.object(i18n, "_current", None):
                self.hub._i18n.offer(None) if stateask else None
                self.run_hub(*argv)
                self.assertEqual(len(self.reads), 1)

    def test_an_unknown_session_is_told_without_the_files(self):
        self.serve()
        self.run_hub("show", "maps")   # the page's state is folded and kept; from here on `show` reads the new events only
        self.assertIn("nobody", self.run_hub("show", "nobody"))
        self.assertEqual(self.reads, [])
        self.run_hub("show", "maps")
        self.assertEqual(self.reads, [])

    def records(self):
        """A journal with what `hub show` prints: rows of the sessions, a message, a task, cards open, answered and closed
        by words; the state of hubd is what the core folds of it, and `d1` is also the name of a session."""
        from core import tail
        path = os.path.join(self.dir, "journal.jsonl")
        os.unlink(path)
        j = self.j = journal.Journal(path)
        j.append("core.snapshot", None, {"state": self.st, "why": "rotate"})
        refs = []
        for name in ("maps", "geo"):
            j.append("session.said", name, {"text": f"a reply of {name}"})
            refs.append(f"m{j.append('message.received', None, {'to': name, 'text': f'a word to {name}', 'owner': True})['seq']}")
            for i in range(3):
                ev = j.append("permission.requested", name, {
                    "request_id": f"{name}-{i}", "tool": "AskUserQuestion",
                    "input": {"questions": [{"header": "Tiles", "question": f"Which {i}?", "options": [{"label": "A"}]}]}})
                refs.append(f"q{ev['seq']}")
            j.append("permission.answered", name, {"request_id": f"{name}-1", "behavior": "allow", "answers": {"Which 1?": "A"},
                                                   "owner": True})
        ev = j.append("delegation.created", None, {"session": "geo", "sender": "maps", "context": "draw the tiles"})
        refs += [f"d{ev['seq']}", "m9999", f"q{ev['seq']}", f"d{ev['seq'] - 1}"]
        self.st = reducer.replay(journal.read(path))
        journal.save_state(self.dir, self.st)
        self.loads = []
        for name in ("cached", "_fresh", "_adopt"):
            real = getattr(tail, name)
            patch = mock.patch.object(tail, name, lambda *a, _n=name, _r=real, **k: self.loads.append(_n) or _r(*a, **k))
            patch.start()
            self.addCleanup(patch.stop)
        return refs

    def test_show_is_the_same_from_hubd_and_from_the_files(self):
        refs = self.records()
        lines = [["show", "maps"], ["show", "maps", "-n", "2"], ["show", "geo", "--full"], ["show", "gone"], ["show", "nobody"],
                 *(["show", ref] for ref in refs), ["show", refs[0], "--full"]]
        now = self.hub.time.time()
        with mock.patch("time.time", lambda: now):
            before = [self.run_hub(*argv) for argv in lines]
        self.assertIn("a reply of maps", before[0])
        self.assertIn("a word to maps", before[5])
        self.serve()
        for argv, was in zip(lines, before):
            with self.subTest(argv=argv):
                self.assertEqual(self.run_hub(*argv), was)

    def test_show_of_a_record_loads_neither_the_feeds_nor_the_state(self):
        refs = self.records()
        self.serve()
        for ref in refs:
            with self.subTest(ref=ref):
                self.loads.clear()
                self.run_hub("show", ref)
                self.assertEqual((self.loads, self.reads), ([], []))

    def test_a_message_whose_journal_line_is_gone_is_shown_from_the_state(self):
        """A hub moved without its archives: the message is in the state and its line is in no file."""
        refs = self.records()
        path = os.path.join(self.dir, "journal.jsonl")
        with open(path, "w", encoding="utf-8") as f:
            f.write(json.dumps({"seq": self.st["seq"] + 1, "ts": 1.0, "type": "core.snapshot", "entity": None,
                                "data": {"state": self.st, "why": "rotate"}}) + "\n")
        self.st = reducer.replay(journal.read(path))
        journal.save_state(self.dir, self.st)
        before = [self.run_hub("show", ref) for ref in refs]
        self.assertIn("a word to maps", before[0])
        self.serve()
        self.loads.clear()
        self.reads.clear()
        self.assertEqual([self.run_hub("show", ref) for ref in refs], before)
        self.assertEqual((self.loads, self.reads), ([], []))

    def test_show_of_a_session_does_not_take_the_state_again_while_hubd_tells_it(self):
        self.records()
        self.serve()
        self.run_hub("show", "maps")
        self.loads.clear()
        real = self.hub.time.time
        self.j.append("session.said", "maps", {"text": "a later reply"})
        journal.save_state(self.dir, {**self.st, "seq": self.st["seq"] + 1})   # the core wrote it since
        # past ADOPT_EVERY, for the saved reader only: hubd's mark stays fresh
        with mock.patch("core.tail.time", types.SimpleNamespace(time=lambda: real() + 900, monotonic=self.hub.time.monotonic)):
            self.assertIn("a later reply", self.run_hub("show", "maps"))
        self.assertEqual((self.loads, self.reads), (["cached"], []))

    def test_a_session_named_like_a_record_is_shown_as_the_session(self):
        self.records()
        self.st["sessions"]["d5"] = {**self.st["sessions"]["geo"], "name": "d5"}
        journal.save_state(self.dir, self.st)
        was = self.run_hub("show", "d5")
        self.serve()
        self.assertEqual(self.run_hub("show", "d5"), was)


class Asking(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="stateask-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.hub = types.SimpleNamespace(state_dir=self.dir, state=reducer.empty(), stopping=[])
        self.folder = os.path.join(self.dir, stateask.FOLDER)

    def up(self):
        stateask.rest(self.hub, 0.0, 1)

    def asked(self, *a, **k):
        """ask() whose wait lets hubd look once."""
        with mock.patch.object(stateask.time, "sleep", lambda s: self.looked()):
            return stateask.ask(self.dir, *a, **k)

    def looked(self):
        stateask.answers(self.hub).look(self.hub.state)

    def left(self):
        return sorted(os.listdir(self.folder))

    def test_no_fresh_mark_no_question(self):
        self.assertIsNone(stateask.ask(self.dir, "list"))          # an older hubd: no folder
        self.up()
        mark = os.path.join(self.folder, stateask.MARK)
        os.utime(mark, (1000, 1000))                               # stopped, or busy in a long step
        self.assertIsNone(stateask.ask(self.dir, "list"))
        self.assertEqual(self.left(), [stateask.MARK])
        os.utime(mark)
        with open(mark, "w", encoding="utf-8") as f:
            f.write("another format")
        self.assertIsNone(stateask.ask(self.dir, "list"))
        self.assertEqual(self.left(), [stateask.MARK])

    def test_a_silent_hubd_is_not_waited_for_longer_than_the_wait(self):
        self.up()
        with mock.patch.object(stateask, "WAIT", 0.05):
            self.assertIsNone(stateask.ask(self.dir, "list"))
        self.assertEqual(self.left(), [stateask.MARK])             # its question is taken back

    def test_a_question_hubd_does_not_know_is_no_answer_and_no_trouble(self):
        self.up()
        for want, args in (("nothing-such", {}), ("list", {"flag": 1}), ("task", {"ref": ["d1"]})):
            with self.subTest(want=want):
                self.assertIsNone(self.asked(want, **args))
        self.assertIsNotNone(self.asked("list"))
        self.assertEqual(self.left(), [stateask.MARK])

    def test_a_stopped_hubd_takes_its_mark_away(self):
        self.up()
        self.hub.stopping.append(True)
        self.up()
        self.assertEqual(self.left(), [])

    def test_what_nobody_took_is_removed(self):
        self.up()
        for name in ("0" * 16 + ".a", "1" * 16 + ".q.tmp"):
            with open(os.path.join(self.folder, name), "w", encoding="utf-8") as f:
                f.write("{}")
            os.utime(os.path.join(self.folder, name), (1000, 1000))
        asks = stateask.answers(self.hub)
        asks.touched = -1e9
        self.looked()
        self.assertEqual(self.left(), [stateask.MARK])

    def planted(self, name):
        """A file outside the folder and a link to it under name inside."""
        victim = os.path.join(self.dir, "victim")
        with open(victim, "w", encoding="utf-8") as f:
            f.write("mine")
        os.makedirs(self.folder, exist_ok=True)
        winsafe.symlink(self, victim, os.path.join(self.folder, name))
        return victim

    def test_a_link_planted_for_the_answer_is_not_written_through(self):
        victim = self.planted("a" * 16 + ".a.tmp")
        self.up()
        with open(os.path.join(self.folder, "a" * 16 + ".q"), "w", encoding="utf-8") as f:
            json.dump({"want": "lang", "args": {}}, f)
        self.looked()
        with open(victim, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")
        with open(os.path.join(self.folder, "a" * 16 + ".a"), encoding="utf-8") as f:
            self.assertIn("ui_lang_default", json.load(f))

    def test_a_link_planted_for_the_mark_is_not_written_through(self):
        victim = self.planted(stateask.MARK)
        self.up()
        with open(victim, encoding="utf-8") as f:
            self.assertEqual(f.read(), "mine")
        self.assertFalse(os.path.islink(os.path.join(self.folder, stateask.MARK)))

    def ends(self, do, pipes):
        """What do() returned; blocked in open() on a pipe — a failure, not a test that hangs."""
        got = []
        thread = threading.Thread(target=lambda: got.append(do()), daemon=True)
        thread.start()
        thread.join(10)
        blocked = thread.is_alive()
        while thread.is_alive():   # let it out: a writer that comes and goes
            for pipe in pipes:
                with contextlib.suppress(OSError):
                    os.close(os.open(pipe, os.O_WRONLY | os.O_NONBLOCK))
            thread.join(0.05)
        self.assertFalse(blocked, "blocked on a pipe")
        self.assertTrue(got, "it raised")
        return got[0]

    def not_a_request(self, plant):
        """plant(path) leaves something named like a request: hubd removes it without an answer and answers the next one."""
        self.up()
        path = os.path.join(self.folder, "a" * 16 + ".q")
        plant(path)
        self.ends(lambda: self.looked() or True, [path])
        self.assertEqual(self.left(), [stateask.MARK])
        self.assertIsNotNone(self.asked("lang"))
        self.assertEqual(self.left(), [stateask.MARK])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes")
    def test_a_pipe_named_like_a_request_does_not_stop_hubd(self):
        self.not_a_request(lambda path: os.mkfifo(path))   # portable: skipped where there are no named pipes

    def test_a_request_that_is_not_utf8_does_not_stop_hubd(self):
        def plant(path):
            with open(path, "wb") as f:
                f.write(b'{"want": "lang", "args": {"\xff": 1}}')
        self.not_a_request(plant)

    def test_an_oversized_request_is_not_answered(self):
        def plant(path):   # a good question but for its size
            with open(path, "w", encoding="utf-8") as f:
                f.write(json.dumps({"want": "lang", "args": {}}) + " " * 100_000)
        self.not_a_request(plant)

    @unittest.skipUnless(hasattr(os, "O_NOFOLLOW"), "links are followed there")
    def test_a_link_named_like_a_request_is_not_read(self):
        def plant(path):
            with open(os.path.join(self.dir, "outside"), "w", encoding="utf-8") as f:
                json.dump({"want": "lang", "args": {}}, f)
            winsafe.symlink(self, f.name, path)
        self.not_a_request(plant)
        self.assertTrue(os.path.exists(os.path.join(self.dir, "outside")))

    @unittest.skipUnless(os.utime in os.supports_follow_symlinks, "links are followed there")
    def test_a_link_put_in_place_of_the_mark_is_not_touched_through(self):
        self.up()
        os.remove(os.path.join(self.folder, stateask.MARK))
        victim = self.planted(stateask.MARK)
        os.utime(victim, (1000, 1000))
        stateask.answers(self.hub).touched = -1e9
        self.looked()
        self.assertEqual(os.stat(victim).st_mtime, 1000)   # portable: the test set this time

    def test_a_dangling_link_nobody_took_is_removed(self):
        self.up()
        path = os.path.join(self.folder, "0" * 16 + ".a")
        winsafe.symlink(self, os.path.join(self.dir, "nowhere"), path)
        asks = stateask.answers(self.hub)
        asks.touched = -1e9
        with mock.patch.object(stateask, "OLD", -1e9):
            self.looked()
        self.assertEqual(self.left(), [stateask.MARK])

    @unittest.skipUnless(hasattr(os, "mkfifo"), "no named pipes")
    def test_a_pipe_in_place_of_the_mark_or_the_answer_does_not_hold_the_command(self):
        self.up()
        mark = os.path.join(self.folder, stateask.MARK)
        answers = []

        def pipe_for_an_answer(_seconds):
            for name in self.left():
                if name.endswith(".q") and not answers:
                    answers.append(os.path.join(self.folder, name[:-2] + ".a"))
                    os.mkfifo(answers[0])   # portable: skipped where there are no named pipes
        with mock.patch.object(stateask.time, "sleep", pipe_for_an_answer):
            self.assertIsNone(self.ends(lambda: stateask.ask(self.dir, "lang"), answers))
        self.assertTrue(answers)
        os.remove(mark)
        os.mkfifo(mark)   # portable: skipped where there are no named pipes
        self.assertIsNone(self.ends(lambda: stateask.ask(self.dir, "lang"), [mark]))

    def test_a_question_that_cannot_be_sent_is_not_asked(self):
        self.up()
        for name in ("\udcff", "x" * 100_000):   # an argument that is not UTF-8; one over the size of a request
            with self.subTest(name=name[:1]), mock.patch.object(stateask, "WAIT", 0.05):
                slept = []
                with mock.patch.object(stateask.time, "sleep", slept.append):
                    self.assertIsNone(stateask.ask(self.dir, "session", name=name))
                self.assertEqual(slept, [])
        self.assertEqual(self.left(), [stateask.MARK])

    def test_an_answer_that_is_not_utf8_does_not_stop_hubd(self):
        self.up()
        path = os.path.join(self.folder, "a" * 16)
        with open(path + ".q", "w", encoding="utf-8") as f:
            json.dump({"want": "list", "args": {}}, f)
        with mock.patch.dict(stateask.WANTS, {"list": lambda st: {"words": "\ud800"}}):
            self.looked()
        with open(path + ".a", encoding="utf-8") as f:
            self.assertIsNone(json.load(f))                        # that command reads the files
        os.remove(path + ".a")
        self.assertIsNotNone(self.asked("lang"))
        self.assertEqual(self.left(), [stateask.MARK])

    def test_the_same_question_in_one_look_is_made_once(self):
        self.up()
        for i in range(3):
            with open(os.path.join(self.folder, f"{i:016x}.q"), "w", encoding="utf-8") as f:
                json.dump({"want": "list", "args": {}}, f)
        made = []
        with mock.patch.dict(stateask.WANTS, {"list": lambda st: made.append(1) or {}}):
            self.looked()
        self.assertEqual(made, [1])
        self.assertEqual(len([n for n in self.left() if n.endswith(".a")]), 3)

    def test_a_key_that_was_left_out_is_read_from_the_files_not_taken_for_empty(self):
        self.up()
        self.hub.state["news"] = {"a": 1}
        with open(os.path.join(self.dir, "journal.jsonl"), "w", encoding="utf-8"):
            pass
        with mock.patch.object(stateask.time, "sleep", lambda s: self.looked()), \
                mock.patch.object(journal, "load_state", return_value={**reducer.empty(), "news": {"a": 1}}) as files:
            st = stateask.current(self.dir, "status")
            self.addCleanup(i18n.offer, None)
            self.assertEqual(st["sessions"], {})
            files.assert_not_called()
            self.assertEqual(st.get("news"), {"a": 1})
            self.assertIn("news", st)
            files.assert_called_once()

    def test_hubd_answers_between_the_steps_of_a_tick(self):
        self.up()
        said = []
        with mock.patch.object(stateask, "PACE", 0.0), mock.patch.object(stateask.Answers, "look",
                                                                        lambda a, st, pace=0.0: said.append("look")):
            for step in stateask.between(self.hub, (lambda: said.append("one"), lambda: said.append("two"))):
                step()
        self.assertEqual(said, ["look", "one", "look", "two"])


if __name__ == "__main__":
    unittest.main()
