"""12-28: "Files" opened for seconds, up to a minute after a quiet half an hour. Every request, a script of the page too, read
the core's journal on under one lock, folding what had come and copying the whole state. The journal is followed by one
thread now (modules/files/corestate.py); a request reads the view it left and waits for the fold only when it acts."""
import tests  # noqa: F401 — ignore this machine's settings
import http.client
import json
import os
import posixpath
import re
import tempfile
import threading
import time
import unittest
from unittest import mock

import platforms
from core import journal, reducer, spool, startsnap, tailfold
from modules.files import corestate
from modules.files import server as files_server
from modules.files.server import Files

OWN = {"channel": "cli", "owner": True}


class Follow(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="follow-"))
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.proj = os.path.join(self.dir, "maps")
        os.makedirs(self.proj)
        with open(os.path.join(self.proj, "plan.md"), "w") as f:
            f.write("# Plan\n")
        self.path = os.path.join(self.dir, "journal.jsonl")
        self.j = journal.Journal(self.path)
        self.session("maps", self.proj)
        self.cfg = {"projects": {"maps": {"path": self.proj}}}
        self.files = Files(config=lambda: self.cfg, state_dir=self.dir)
        self.server = self.files.serve(port=0)
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def session(self, name, cwd):
        self.j.append("session.requested", name, {"cwd": cwd, "session_id": "s-" + name, **OWN})
        self.j.append("session.started", name, {"session_id": "s-" + name})

    def follow(self):
        """The reading thread, as main() starts it."""
        self.files.core.start()
        self.addCleanup(self.files.core.stop)

    def ask(self, method, path, body=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.server_address[1], timeout=60)
        self.addCleanup(c.close)
        c.request(method, path, json.dumps(body) if body else None, {"X-Hub": "1"})
        r = c.getresponse()
        return r.status, r.read()

    def slow_fold(self, each=60.0):
        """Every event takes `each` seconds to fold, or until the returned event is set: a hub whose journal grew by a lot."""
        go, real, began = threading.Event(), tailfold.step, threading.Event()

        def step(*a, **kw):
            began.set()
            go.wait(each)
            return real(*a, **kw)
        patch = mock.patch.object(tailfold, "step", step)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(go.set)
        return go, began

    def periodic(self, **mark):
        """The core's snapshot in the course of its work, as Hub.snapshot writes it; mark - its code (startsnap.mark)."""
        return self.j.append("core.snapshot", None,
                             {"why": "periodic", **mark, "state": reducer.replay(journal.read(self.path))})

    def until(self, what, limit=20):
        end = time.monotonic() + limit
        while not what() and time.monotonic() < end:
            time.sleep(0.01)
        self.assertTrue(what())

    def test_a_request_does_not_wait_for_the_fold(self):
        self.follow()
        self.assertEqual(self.ask("GET", "/")[0], 200)
        go, began = self.slow_fold()
        self.session("tiles", self.dir)
        self.assertTrue(began.wait(20))   # the thread is in the middle of it
        for path in ("/", "/i18n.json", "/api/list?root=maps", "/api/read?root=maps&path=plan.md",
                     "/raw?root=maps&path=plan.md", "/api/sessions?path=", "/api/comments?root=maps&path=plan.md",
                     "/open?path=" + self.proj + "/plan.md&session=nobody"):
            self.assertIn(self.ask("GET", path)[0], (200, 302), path)
        self.assertNotIn("tiles", self.files.core.view["sessions"])   # answered while that event was being folded
        go.set()
        self.until(lambda: "tiles" in self.files.core.view["sessions"])

    def test_the_requests_before_the_first_view_wait_only_for_the_state_file(self):
        journal.save_state(self.dir, reducer.replay(journal.read(self.path)))
        self.session("tiles", self.dir)
        go, began = self.slow_fold()
        self.follow()
        self.assertTrue(began.wait(20))
        self.assertEqual([s["name"] for s in json.loads(self.ask("GET", "/api/sessions?path=")[1])], ["maps"])

    def test_access_is_by_the_settings_of_now_while_the_thread_is_behind(self):
        """A folder taken out of the settings and a refused sign-in are closed at once: neither is read from the state."""
        self.follow()
        self.assertEqual(self.ask("GET", "/raw?root=maps&path=plan.md")[0], 200)
        go, began = self.slow_fold()
        self.session("tiles", self.dir)
        self.assertTrue(began.wait(20))
        self.cfg = {"projects": {}}
        self.assertEqual(self.ask("GET", "/raw?root=maps&path=plan.md")[0], 404)
        self.assertEqual(self.ask("GET", "/api/list?root=maps")[0], 404)
        self.cfg = {"projects": {"maps": {"path": self.proj}}}
        with mock.patch.object(files_server.access, "allowed", return_value=False):
            self.assertEqual(self.ask("GET", "/raw?root=maps&path=plan.md")[0], 403)

    def test_an_action_waits_for_what_the_core_knows_now(self):
        """A comment to a session removed a moment ago: the view still has it, the comment waits for the fold and is refused;
        a thread that does not get there refuses it too."""
        self.j.append("session.ended", "maps", {})
        self.follow()
        self.ask("GET", "/")
        self.assertEqual(self.files.core.now(20)["sessions"]["maps"]["state"], "asleep")
        go, began = self.slow_fold()
        self.j.append("session.remove_requested", "maps", {**OWN})
        self.assertTrue(began.wait(20))
        self.assertNotEqual(self.files.state(stale_ok=True)["sessions"]["maps"]["state"], "removed")
        body = {"session": "maps", "root": "maps", "path": "plan.md", "quote": "Plan", "text": "why?"}
        with mock.patch.object(files_server, "ACT_WAIT", 0.05):
            self.assertEqual(self.ask("POST", "/api/comment", body)[0], 503)
        got = []
        t = threading.Thread(target=lambda: got.append(self.ask("POST", "/api/comment", body)[0]))
        t.start()
        go.set()
        t.join(30)
        self.assertEqual(got, [400])
        self.assertEqual(list(spool.take(os.path.join(self.dir, "spool"))), [])   # nothing went to the core

    def test_the_state_is_not_copied(self):
        self.follow()
        self.ask("GET", "/")
        with mock.patch.object(reducer, "copy_state", side_effect=AssertionError("a copy")) as copied:
            self.session("tiles", self.dir)
            self.assertIn("tiles", self.files.core.now(20)["sessions"])
        self.assertEqual(copied.call_count, 0)

    def test_a_journal_read_in_parts_gives_the_state_of_the_whole(self):
        """The verdict of a part's last event is on the first line of the next one."""
        for i in range(30):
            self.session(f"n{i}", self.dir)
            ev = self.j.append("session.renamed", f"n{i}", {"to": f"m{i}", **OWN})
            if i % 3 == 0:
                self.j.append("core.rejected", None, {"of": ev["seq"], "reason": "no"})
        want = reducer.replay(journal.read(self.path))
        for size in (1, 200, 700):
            with self.subTest(size=size), mock.patch.object(corestate, "BATCH", size):
                core = Files(config=lambda: self.cfg, state_dir=self.dir).core
                core.read()
                self.assertEqual(core._state, want)
                self.assertEqual(core.view, corestate.view_of(want))

    def test_the_cores_own_periodic_snapshot_is_not_parsed(self):
        """Tens of MB in one line that say what is folded here already: parsing it stops every request."""
        self.follow()
        core = self.files.core
        core.now(20)
        with mock.patch.object(corestate, "from_snapshot", side_effect=corestate.from_snapshot) as taken:
            self.periodic(**startsnap.mark())
            self.session("tiles", self.dir)
            self.assertEqual(sorted(core.now(20)["sessions"]), ["maps", "tiles"])
            self.assertEqual(taken.call_count, 0)
            # by the core before an update or after it, whose fold may differ, or by one that does not say: its state is taken
            for n, mark in enumerate(({"code": "0" * 16}, {}), 1):
                self.periodic(**mark)
                self.assertIsNotNone(core.now(20))
                self.assertEqual(taken.call_count, n, mark)
        self.j.append("core.snapshot", None, {"why": "stop", "state": reducer.replay(journal.read(self.path))})
        with mock.patch.object(corestate, "from_snapshot", side_effect=corestate.from_snapshot) as taken:
            self.assertIsNotNone(core.now(20))   # another core may have written it
        self.assertEqual(taken.call_count, 1)

    def test_the_mark_of_the_code_is_taken_before_the_code_is_loaded(self):
        """An update into the folder while the process starts: the mark would be of the new code, the fold of the old."""
        with open(os.path.join(os.path.dirname(os.path.dirname(tests.__file__)), "bin", "hub-files"), encoding="utf-8") as f:
            text = f.read()
        self.assertLess(text.index("startsnap.loading()"), text.index("from modules.files.server import"))

    def test_a_periodic_snapshot_at_the_end_of_the_journal_starts_nothing_anew(self):
        self.follow()
        core = self.files.core
        core.now(20)
        with mock.patch.object(core, "_begin", side_effect=AssertionError("anew")):
            ev = self.periodic(**startsnap.mark())
            self.assertEqual(core.now(20)["seq"], ev["seq"])
            self.session("tiles", self.dir)
            self.assertEqual(sorted(core.now(20)["sessions"]), ["maps", "tiles"])

    def test_the_journal_is_not_held_open_while_it_is_folded(self):
        """On Windows hubd could not start the journal anew meanwhile."""
        opened, held, real = [], [], tailfold.step

        def track(*a, **kw):
            opened.append(open(*a, **kw))
            return opened[-1]

        def step(*a, **kw):
            held.append([f.name for f in opened if not f.closed])
            return real(*a, **kw)
        with mock.patch.object(corestate, "open", track, create=True), mock.patch.object(tailfold, "step", step):
            self.files.core.read()
        self.assertEqual(held, [[], []])

    def test_a_journal_started_anew_in_the_middle_of_a_read(self):
        core, real = self.files.core, tailfold.step
        with mock.patch.object(corestate, "CHUNK", 8), mock.patch.object(corestate, "BATCH", 8):
            def step(*a, **kw):
                patch.stop()
                os.replace(self.path, self.path + ".old")
                self.j = journal.Journal(self.path)
                self.session("tiles", self.dir)
                return real(*a, **kw)
            patch = mock.patch.object(tailfold, "step", step)
            patch.start()
            core.read()
        self.assertEqual(sorted(core.view["sessions"]), ["tiles"])

    def test_reading_anew_does_not_put_an_old_answer_into_the_thread_of_now(self):
        """The journal begins in the middle of a turn of the session (after a rotation): its result has no start there."""
        os.unlink(self.path)
        self.j = journal.Journal(self.path)
        self.j.append("turn.result", "maps", {"text": "an old answer"})
        self.session("maps", self.proj)
        status, _ = self.ask("POST", "/api/comment", {"session": "maps", "root": "maps", "path": "plan.md", "quote": "Plan",
                                                      "text": "why?"})
        self.assertEqual(status, 202)
        ((path, ev),) = spool.take(os.path.join(self.dir, "spool"))
        os.unlink(path)
        sent = self.j.append(ev["type"], None, ev["data"])
        self.j.append("turn.started", "maps", {"marker": f"m{sent['seq']}", "prompt_head": "x"})
        self.files.core.read()
        self.files.core._state = None   # as after a failed read
        self.files.core.read()
        self.j.append("turn.result", "maps", {"text": "because"})
        self.files.core.read()
        (thread,) = json.loads(self.ask("GET", "/api/comments?root=maps&path=plan.md")[1])
        self.assertEqual([m["text"] for m in thread["messages"]], ["why?", "because"])

    def test_a_failed_read_is_tried_again(self):
        self.follow()
        self.ask("GET", "/")
        with mock.patch.object(corestate, "RETRY", 0.02), mock.patch("sys.stderr"):
            real = tailfold.step
            with mock.patch.object(tailfold, "step", side_effect=[MemoryError()]):
                self.session("tiles", self.dir)
                self.until(lambda: self.files.core._state is None)
                self.assertEqual(self.ask("GET", "/")[0], 200)   # by the earlier view
            self.assertIs(tailfold.step, real)
            self.until(lambda: "tiles" in self.files.core.view["sessions"])

    def test_the_pause_after_a_failure_is_the_same_each_time_and_a_request_does_not_cut_it(self):
        """It grew to a minute, longer than an action waits for the reading."""
        core, real, pauses = self.files.core, self.files.core._turn.wait_for, []
        core._asked = 1   # an action asked before the first try

        def wait_for(done, timeout=None):
            if threading.current_thread() is not core._thread:
                return real(done, timeout)
            core._asked += 1   # and one more in the pause
            pauses.append((timeout, done()))
            core._over = len(pauses) == 8
        with mock.patch.object(core, "read", side_effect=OSError("busy")), mock.patch("sys.stderr"), \
                mock.patch.object(core._turn, "wait_for", wait_for):
            self.follow()
            core._thread.join(20)
        self.assertEqual(pauses, [(corestate.RETRY, False)] * 8)
        self.assertLess(corestate.RETRY * 2, files_server.ACT_WAIT)

    def test_an_action_during_a_failure_is_answered_by_a_later_try(self):
        core, real, tries = self.files.core, self.files.core.read, []

        def read():
            tries.append(core._asked)
            if len(tries) < 3 or not core._asked:
                raise OSError("busy")
            real()
        with mock.patch.object(corestate, "RETRY", 0.02), mock.patch("sys.stderr"), mock.patch.object(core, "read", read):
            self.follow()
            self.until(lambda: tries)
            view = core.now(20)
        self.assertIsNotNone(view)
        self.assertEqual(sorted(view["sessions"]), ["maps"])

    def test_the_language_is_not_asked_while_the_thread_files_are_locked(self):
        """Without the reading thread the language reads the journal, and whoever reads it waits for the lock of the thread
        files to put a reply there: the two requests waited for each other for good."""
        status, _ = self.files.comment({"session": "maps", "root": "maps", "path": "plan.md", "quote": "Plan",
                                        "text": "why?"}, lang="en")
        self.assertEqual(status, 202)
        ((path, ev),) = spool.take(os.path.join(self.dir, "spool"))
        os.unlink(path)
        body = {"root": "maps", "path": "plan.md", "thread": "none", "text": "and?"}
        for n, act in enumerate(("/api/comment", "/api/comment/resolve")):
            with self.subTest(act=act):
                read = []

                def lang(*a, **kw):
                    """Another request reads a reply out of the journal meanwhile."""
                    if not read:
                        sent = self.j.append(ev["type"], None, ev["data"])
                        self.j.append("turn.started", "maps", {"marker": f"m{sent['seq']}", "prompt_head": "x"})
                        self.j.append("turn.result", "maps", {"text": f"because {n}"})
                        other = threading.Thread(target=self.files.core.read, daemon=True)
                        other.start()
                        other.join(5)
                        read.append(not other.is_alive())
                    return "en"
                with mock.patch.object(self.files, "lang", lang):
                    self.assertEqual(self.ask("POST", act, body)[0], 400)
                self.assertEqual(read, [True])
                self.files.core.read()   # the other one has finished by now, on the old code too
        (kept,) = self.files.threads("maps", "plan.md", lang="en")[1]
        self.assertEqual([m["text"] for m in kept["messages"]], ["why?", "because 0", "because 1"])

    def test_the_journals_first_number_is_read_without_its_first_line(self):
        """After a rotation that line is the whole state."""
        with open(self.path, "rb") as f:
            want = json.loads(f.readline())["seq"]
        with mock.patch.object(journal.json, "loads", side_effect=AssertionError("parsed")):
            self.assertEqual(journal._first_seq(self.path), want)
        other = os.path.join(self.dir, "other.jsonl")
        with open(other, "w") as f:
            f.write('{"ts": 1, "seq": 7}\n')   # not as the journal writes it
        self.assertEqual(journal._first_seq(other), 7)


class FirstScreen(unittest.TestCase):
    def test_the_page_announces_every_module_its_script_imports(self):
        """An import the head does not name is found only after its parent has come: a round trip more before the file."""
        read = lambda *p: open(os.path.join(*p), encoding="utf-8").read()  # noqa: E731, SIM115
        page = read(files_server.STATIC, "index.html")
        need, queue = set(), ["/static/files.js"]
        while queue:
            url = queue.pop()
            if url in need:
                continue
            need.add(url)
            base = os.path.join(files_server.WEB, "static") if url.startswith("/web/") else files_server.STATIC
            for name in re.findall(r"""^(?:import|export)\b[^;"']*["']([./][^"']+\.js)["']""",
                                   read(base, *url.split("/")[2:]), re.M):
                queue.append(posixpath.normpath(posixpath.join(posixpath.dirname(url), name)))
        self.assertGreater(len(need), 10)
        self.assertEqual(sorted(re.findall(r'rel="modulepreload" href="([^"]+)"', page)), sorted(need))


if __name__ == "__main__":
    unittest.main()
