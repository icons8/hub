"""An executor's working copy that hangs or takes long: git's input goes through a file and not a pipe
(hosts/gitinput.py), the wait for another copy of the same repo ends (core/copywait.turn), and whoever asked hears once
that the copy is slow (task.run_slow)."""
import tests  # noqa: F401 — do not see the machine's settings
import contextlib
import os
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import platforms
from core.tools import Rejected
from hosts import worktree

CLI = {"channel": "cli", "owner": True}
BIG = 1 << 20   # bytes: more than any pipe holds
# git runs this as an alias, so it reads the very stdin worktree._git gave to git
KIND = "import os, stat, sys; print('file' if stat.S_ISREG(os.fstat(0).st_mode) else 'no file')"
TALKER = f"import sys; sys.stdout.write('o' * {BIG}); sys.stdout.flush(); print(len(sys.stdin.read()))"
SILENT = "import time; time.sleep(60)"


class Input(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="gitinput-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        subprocess.run(["git", "init", "-q", self.tmp], check=True)

    def git(self, code, **kw):
        """worktree._git whose git runs the Python code."""
        script = os.path.join(self.tmp, "child.py")
        with open(script, "w", encoding="utf-8") as f:
            f.write(code)
        alias = "alias.child=!'{}' '{}'".format(*(p.replace("\\", "/") for p in (sys.executable, script)))
        return worktree._git(self.tmp, "-c", alias, "child", **kw)

    def test_the_input_is_a_file_not_a_pipe(self):
        # a pipe hung only when the kernel had no memory left for pipes, too rough on a machine to bring about here
        self.assertEqual(self.git(KIND, input="x\n")[:2], (0, "file"))
        self.assertEqual(self.git(KIND, input=b"x\n", binary=True)[:2], (0, b"file" + os.linesep.encode()))

    def test_the_include_list_is_a_file_too(self):
        seen = []
        real = platforms.current.run

        def spy(args, timeout, **kw):
            if "check-ignore" in args:
                seen.append((kw.get("input"), hasattr(kw.get("stdin"), "fileno")))
            return real(args, timeout, **kw)
        with open(os.path.join(self.tmp, ".worktreeinclude"), "w", encoding="utf-8") as f:
            f.write("*.env\n")
        with mock.patch.object(platforms.current, "run", spy):
            got = worktree._listed(tempfile.mkdtemp(dir=self.tmp), os.path.join(self.tmp, ".worktreeinclude"), False,
                                   ["a.env", "α.env", "b.txt"])
        self.assertEqual(got, {"a.env", "α.env"})
        self.assertEqual(seen, [(None, True)])

    def test_a_child_that_writes_much_before_it_reads_gets_all_its_input(self):
        code, out, _ = self.git(TALKER, input="i" * BIG)
        self.assertEqual((code, len(out), out[-8:]), (0, BIG + len(str(BIG)), "o" + str(BIG)))

    def test_a_silent_child_ends_at_the_timeout(self):
        with self.assertRaises(subprocess.TimeoutExpired):
            self.git(SILENT, input="i" * BIG, timeout=1, group=True)

    def test_without_an_input_the_call_is_as_it_was(self):
        with mock.patch.object(platforms.current, "run", return_value=types.SimpleNamespace(
                returncode=0, stdout="", stderr="")) as run:
            worktree._git(self.tmp, "status")
        self.assertIsNone(run.call_args.kwargs.get("stdin"))


class Wait(unittest.TestCase):
    def setUp(self):
        from core.daemon import Hub
        self.tmp = tempfile.mkdtemp(prefix="copywait-")
        self.h = h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace())
        h.execute = lambda a: None
        h.PREPARE_WAIT = 0.05
        h.record("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **CLI})
        h.record("session.requested", "maps", {"cwd": self.tmp, "session_id": "s-m", "role": "agent", **CLI})
        h.record("session.started", "maps", {})
        self.go, self.inside = threading.Event(), threading.Event()
        patch = mock.patch("hosts.worktree.prepare", self.prepare)
        patch.start()
        self.addCleanup(patch.stop)
        self.jobs = {}
        self.addCleanup(self.end)   # before the patch goes: a copy that still waits must not make a real one

    def prepare(self, base, name, branch=None, **kw):
        """The first copy stands until go; any after it is made at once."""
        if not self.inside.is_set():
            self.inside.set()
            self.go.wait(30)
        path = os.path.join(base, name)
        return path, {"path": path, "branch": f"task/{name}", "repo": base, "checks": []}, None

    def end(self):
        self.go.set()
        for job in self.jobs.values():
            job["thread"].join(10)

    def ask(self, *names):
        for n in names:
            self.h.record("task.run_requested", n, {"task": "do it", "channel": "session", "owner": False,
                                                    "sender": "maps"})
            self.h.run_tasks()
            job = self.h.preparing.get(n)   # None: made within the tick
            if job:
                self.jobs[n] = job
            self.assertTrue(self.inside.wait(10))   # the first one holds the repo before the second asks
            end = time.monotonic() + 10
            while job and "lock" not in job and time.monotonic() < end:   # and the second one stands at the lock
                time.sleep(0.01)

    def told(self):
        return [str(m["text"]) for m in self.h.state["messages"].values() if m.get("to") == "maps"]

    def test_a_copy_does_not_wait_forever_for_another_of_the_repo(self):
        with mock.patch.object(worktree, "COPY_TIMEOUT", 0.2):
            self.ask("maps-1", "maps-2")
            job = self.h.preparing["maps-2"]
            self.assertTrue(job["done"].wait(10))
            self.assertEqual(job["result"], (None, None, worktree.LOCK_BUSY.format(seconds=0.2)))
            self.h.run_tasks()
        self.assertNotIn("maps-2", self.h.state["runs"])
        self.assertEqual(len([t for t in self.told() if "Could not raise executor maps-2" in t]), 1)
        self.go.set()   # and the lock is free for the next one: the one that gave up left nothing behind
        self.assertTrue(self.h.preparing["maps-1"]["done"].wait(10))
        self.ask("maps-3")
        self.assertTrue("maps-3" in self.h.state["sessions"] or self.h.preparing["maps-3"]["done"].wait(10))

    def test_both_locks_share_one_deadline(self):
        from core import copywait
        lock, asked = threading.Lock(), []

        @contextlib.contextmanager
        def file_lock(target, timeout):
            if target == "x":
                asked.append(timeout)
            yield
        lock.acquire()
        threading.Timer(0.3, lock.release).start()
        with mock.patch.object(worktree, "repo_lock", file_lock), copywait.turn({}, lock, "x", 30):
            pass
        self.assertLessEqual(asked[0], 29.8)   # what the first lock took is gone from the second one's time
        self.assertFalse(lock.locked())

    def test_a_cancelled_request_does_not_hold_the_next_one_past_the_wait(self):
        with mock.patch.object(worktree, "COPY_TIMEOUT", 0.2):
            self.ask("maps-1")
            self.h.record("task.run_cancelled", "maps-1", CLI)
            self.ask("maps-2")
            self.assertTrue(self.h.preparing["maps-2"]["done"].wait(10))
        self.go.set()
        self.assertTrue(self.h.preparing["maps-1"]["done"].wait(10))
        self.h.run_tasks()
        self.assertFalse(self.h.preparing)

    def test_a_slow_copy_is_told_once_with_what_it_waits_for(self):
        self.ask("maps-1", "maps-2")
        self.assertFalse([t for t in self.told() if "is not up yet" in t])   # not slow yet: nothing said
        for job in self.h.preparing.values():
            job["since"] -= 185
        for _ in range(3):
            self.h.run_tasks()
        got = sorted(t for t in self.told() if "is not up yet" in t)
        self.assertEqual(len(got), 2, got)
        self.assertIn("maps-1", got[0])
        self.assertIn("for 3 min — git is still working on it", got[0])
        self.assertIn("for 3 min — the repo is busy with the copy for maps-1", got[1])
        self.assertIn(self.tmp, got[0])
        self.go.set()   # a word, not a refusal: both come up
        for job in list(self.h.preparing.values()):
            self.assertTrue(job["done"].wait(10))
        self.h.run_tasks()
        self.assertLessEqual({"maps-1", "maps-2"}, set(self.h.state["sessions"]))

    def test_a_restart_of_the_core_does_not_say_it_again(self):
        self.ask("maps-1")
        fact = {"channel": "core", "repo": self.tmp, "minutes": 2, "git": True, "holder": None}
        self.h.record("task.run_slow", "maps-1", fact)
        self.h.preparing["maps-1"]["since"] -= 185   # the new process knows nothing of what was said, the request does
        self.h.run_tasks()
        self.h.record("task.run_slow", "maps-1", fact)
        self.assertEqual(len([t for t in self.told() if "is not up yet" in t]), 1)

    def test_only_the_core_says_it(self):
        from core import executors
        with self.assertRaises(Rejected):
            executors.on_slow({"runs": {}, "sessions": {}}, {"src": "cli", "entity": "maps-1"}, {}, {})


if __name__ == "__main__":
    unittest.main()
