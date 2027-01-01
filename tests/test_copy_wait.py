"""An executor's working copy that hangs or takes long: git's input goes through a file and not a pipe
(hosts/gitinput.py), and the wait for another copy of the same repo ends when the repo's queue stands still
(core/copywait.Repo)."""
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
from core import copywait, modrun
from hosts import worktree

CLI = {"channel": "cli", "owner": True}
BIG = 1 << 20   # bytes: more than any pipe holds
# git runs this as an alias, so it reads the very stdin worktree._git gave to git
KIND = "import os, stat, sys; print('file' if stat.S_ISREG(os.fstat(0).st_mode) else 'no file')"
TALKER = f"import sys; sys.stdout.write('o' * {BIG}); sys.stdout.flush(); print(len(sys.stdin.read()))"
SILENT = "import time; time.sleep(60)"
# What a Mac short of memory for pipes does, on any POSIX: select calls the pipe ready, and the write is bigger than the
# room in it. subprocess writes _PIPE_BUF bytes at a time after select; git's output is bigger than its own pipe too
STARVED = """
import subprocess, sys
sys.path.insert(0, sys.argv[1])
from hosts import worktree
subprocess._PIPE_BUF = 1 << 24
sha = worktree._git(sys.argv[2], "hash-object", "-w", sys.argv[3])[1]
code, out, _ = worktree._git(sys.argv[2], "cat-file", "--batch", binary=True, input=(sha + "\\n").encode() * 5000, timeout=5)
print(code, out.count(sha.encode()))
"""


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

    @unittest.skipUnless(hasattr(subprocess, "_PIPE_BUF"), "on Windows a thread writes the input")
    def test_a_pipe_with_no_room_does_not_hang_git(self):
        blob = os.path.join(self.tmp, "blob")
        with open(blob, "w", encoding="utf-8") as f:
            f.write("o" * 4096)
        root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
        r = platforms.current.run([sys.executable, "-c", STARVED, root, self.tmp, blob], 40, capture_output=True, text=True,
                                  start_new_session=True)   # its whole group ends at the timeout, a hung git too
        self.assertEqual(r.stdout.split(), ["0", "5000"], r.stderr)

    def test_a_dev_modules_ignored_files_are_asked_through_a_file(self):
        seen, real = [], platforms.current.run
        with open(os.path.join(self.tmp, ".gitignore"), "w", encoding="utf-8") as f:
            f.write("*.log\n")
        with mock.patch.object(platforms.current, "run", lambda *a, **kw: seen.append(kw) or real(*a, **kw)):
            self.assertEqual(modrun.git_ignored(self.tmp, ["a.log", "α.log", "b.py"]), {"a.log", "α.log"})
        self.assertEqual([("input" in kw, hasattr(kw["stdin"], "fileno")) for kw in seen], [(False, True)])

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

    def told(self):
        return [str(m["text"]) for m in self.h.state["messages"].values() if m.get("to") == "maps"]

    def test_a_copy_does_not_wait_forever_for_another_of_the_repo(self):
        with mock.patch.object(copywait, "WAIT", 0.2):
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

    def test_a_cancelled_request_does_not_hold_the_next_one_past_the_wait(self):
        with mock.patch.object(copywait, "WAIT", 0.2):
            self.ask("maps-1")
            self.h.record("task.run_cancelled", "maps-1", CLI)
            self.ask("maps-2")
            self.assertTrue(self.h.preparing["maps-2"]["done"].wait(10))
        self.go.set()
        self.assertTrue(self.h.preparing["maps-1"]["done"].wait(10))
        self.h.run_tasks()
        self.assertFalse(self.h.preparing)


class Turn(unittest.TestCase):
    """The deadline of the wait on a clock of the test's own: no real waiting."""

    def setUp(self):
        self.now, self.repo = 1000.0, copywait.Repo()
        self.files = []   # the timeouts the file lock was asked with
        clock = types.SimpleNamespace(monotonic=lambda: self.now)
        for patch in (mock.patch.object(copywait, "time", clock), mock.patch.object(worktree, "repo_lock", self.file_lock)):
            patch.start()
            self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def file_lock(self, target, timeout):
        self.files.append(timeout)
        yield

    def wait(self, *steps):
        """A turn asked now while the lock is held; each try at it runs a step (time passes, others move) -> the
        timeouts of the tries. A step that returns True: the lock was given in that try."""
        steps, asked = iter(steps), []

        def acquire(timeout):
            asked.append(timeout)
            return next(steps)()
        self.repo.lock = types.SimpleNamespace(acquire=acquire, release=lambda: None)
        try:
            with self.repo.turn("x"):
                pass
        except TimeoutError:
            asked.append("busy")
        return asked

    def passes(self, seconds, moved=None, got=False):
        def step():
            if moved is not None:
                self.repo.moved = self.now + moved
            self.now += seconds
            return got
        return step

    def test_a_queue_that_moves_is_waited_for_however_long_it_is(self):
        w = copywait.WAIT
        got = self.wait(*[self.passes(w, moved=w - 60) for _ in range(9)], self.passes(5, got=True))
        self.assertEqual(got, [w] + [w - 60] * 9)   # ten waits in a row, hours in all, and no refusal
        self.assertGreaterEqual(w, 2 * worktree.COPY_TIMEOUT)   # and one copy at work is no standstill: its git, then its files

    def test_a_queue_that_stands_still_is_not(self):
        w = copywait.WAIT
        self.assertEqual(self.wait(self.passes(w)), [w, "busy"])
        self.assertEqual(self.wait(self.passes(w, moved=30), self.passes(30)), [w, 30, "busy"])

    def test_a_repo_that_moved_long_ago_gives_the_whole_wait(self):
        self.repo.moved = 1.0   # a fast-forward of the folder holds it now: no copy moved since the morning
        self.assertEqual(self.wait(self.passes(200, got=True)), [copywait.WAIT])

    def test_the_file_lock_gets_what_is_left_of_the_wait(self):
        self.wait(self.passes(200, got=True))
        self.assertEqual(self.files, [copywait.WAIT - 200])

    def test_a_failure_inside_gives_the_repo_back(self):
        with self.assertRaises(OSError), self.repo.turn(None):
            raise OSError("no space")
        self.assertTrue(self.repo.acquire(timeout=0))


if __name__ == "__main__":
    unittest.main()
