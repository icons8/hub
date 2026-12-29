"""Before any sign-in (a new hub): a task a new session was raised with, and words with a file to the hub, wait for it
through a real restart of hubd (a process of its own, stopped or killed), and go once - signed in to Claude, or on Codex
chosen meanwhile (the page writes the engine and restarts the hub)."""
import tests  # noqa: F401
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
import unittest

import platforms
from core import journal, spool
from tests.fakes import exe
from tests.test_spawn_waits_for_login import claude_script

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
FAKES = os.path.join(ROOT, "tests", "fakes")
OWNER = {"channel": "web", "owner": True}
TASK = "Show what takes up space on this computer"
WORDS = "What is in this file?"


@unittest.skipIf(os.name == "nt", "a script by path without .exe: the stand-in for claude.exe is POSIX here")
class Waits(unittest.TestCase):
    def setUp(self):
        self.root = tempfile.mkdtemp(prefix="firstw-")
        self.addCleanup(platforms.current.rmtree, self.root)
        self.state, self.cfg = os.path.join(self.root, "state"), os.path.join(self.root, "cfg")
        self.home = os.path.join(self.root, "home")
        for d in (self.state, self.cfg, self.home, os.path.join(self.state, "codex")):
            platforms.current.makedirs_private(d)
        self.signed = os.path.join(self.root, "signed")
        self.config({})
        self.proc = None
        self.addCleanup(self.stop)
        claude = exe.script(os.path.join(self.root, "claude"), claude_script(os.path.join(self.root, "runs.jsonl"), self.signed))
        codex = exe.script(os.path.join(self.root, "codex"),
                           f"import runpy, sys\nsys.argv[0] = {FAKES + '/fake_codex.py'!r}\n"
                           f"runpy.run_path({FAKES + '/fake_codex.py'!r}, run_name='__main__')\n")
        self.env = {**{k: v for k, v in os.environ.items() if not k.startswith(("HUB_", "CLAUDE", "ANTHROPIC", "CODEX"))},
                    "HOME": self.home, "HUB_STATE_DIR": self.state, "HUB_CONFIG_DIR": self.cfg, "HUB_CLAUDE": claude,
                    "HUB_CODEX_BIN": codex, "FAKE_TURN_S": "0.1", "PYTHONPATH": ROOT}

    def config(self, more):
        with open(os.path.join(self.cfg, "hub.json"), "w", encoding="utf-8") as f:
            json.dump({"update": {"enabled": False}, "hub": {"enabled": True, "name": "hub"}, "language": "en", **more}, f)

    def up(self):
        log = open(os.path.join(self.root, "hubd.log"), "a", encoding="utf-8")
        self.addCleanup(log.close)
        self.proc = subprocess.Popen([sys.executable, os.path.join(ROOT, "bin", "hubd")], env=self.env, stdout=log,
                                     stderr=subprocess.STDOUT, cwd=self.root)

    def stop(self, sig=signal.SIGTERM):
        if self.proc and self.proc.poll() is None:
            self.proc.send_signal(sig)
            self.proc.wait(30)

    def put(self, type, entity=None, **data):
        spool.put(os.path.join(self.state, "spool"), type, entity, {**data, **OWNER}, src="web")

    def events(self, type=None):
        path = os.path.join(self.state, "journal.jsonl")
        return [e for e in journal.read(path) if type in (None, e["type"])] if os.path.exists(path) else []

    def until(self, pred, timeout=25):
        end = time.time() + timeout
        while time.time() < end:
            if pred():
                return
            time.sleep(0.1)
        with open(os.path.join(self.root, "hubd.log"), encoding="utf-8") as f:
            self.fail("did not wait\n" + f.read()[-3000:] + "\n" + "\n".join(
                f"{e['type']} {e.get('entity')} {str(e['data'])[:160]}" for e in self.events()[-25:]))

    def ask(self):
        """The task of a new session and the words with a file, before any sign-in."""
        self.until(lambda: any(e["data"].get("missing") for e in self.events("core.login_missing")))
        folder = os.path.join(self.state, "workspaces", "disk")
        os.makedirs(folder)
        self.put("session.requested", "disk", in_feed=True, words=True, cwd=folder, session_id="5b0d7a52-0000-4000-8000-000000000001", icon="disk",
                 task=TASK, deliver=True)
        self.file = os.path.join(self.state, "uploads", "plan.txt")
        os.makedirs(os.path.dirname(self.file), exist_ok=True)
        with open(self.file, "w", encoding="utf-8") as f:
            f.write("a plan")
        self.put("message.received", to="hub", text=WORDS, attachments=[{"path": self.file, "name": "plan.txt"}])
        self.until(lambda: len(self.events("message.received")) and "disk" in [e["entity"] for e in self.events("session.requested")])

    def sign_in_codex(self):
        from core import codexcli
        home = codexcli.home_of(self.state)
        os.makedirs(home, exist_ok=True)
        with open(os.path.join(home, "auth.json"), "w", encoding="utf-8") as f:
            json.dump({"auth_mode": "apikey", "OPENAI_API_KEY": "sk-not-real"}, f)

    def said(self, name, words):
        """The turns that began with these words."""
        return [e for e in self.events("turn.started") if e["entity"] == name and words in str(e["data"].get("prompt_head"))]

    def once(self, timeout=25):
        self.until(lambda: self.said("disk", TASK) and self.said("hub", WORDS), timeout)
        self.until(lambda: {"disk", "hub"} <= {e["entity"] for e in self.events("turn.result")}, timeout)   # a second delivery goes before it
        self.assertEqual((len(self.said("disk", TASK)), len(self.said("hub", WORDS))), (1, 1))
        self.assertIn(self.file[:40], str(self.said("hub", WORDS)[0]["data"]))   # with the file, as it was sent
        self.assertTrue(os.path.exists(self.file))
        self.assertFalse([e for e in self.events("session.exited") if e["data"].get("why") != "reconcile"])

    def held(self, starts):
        """This start of hubd has looked at both sessions: no process of theirs, a launch anew that the sign-in holds."""
        def seen():
            mine = [e["seq"] for e in self.events("core.started")][starts:]
            gone = {e["entity"] for e in self.events("session.exited") if mine and e["seq"] > mine[0]}
            return {"disk", "hub"} <= gone
        self.until(seen)

    def idle_before(self):
        self.assertFalse(self.events("session.said") or self.events("turn.started"))
        self.assertFalse([e for e in self.events("host.done") if e["data"].get("result") == "spawned"])

    def test_through_a_restart_and_a_kill_then_claude(self):
        self.up()
        self.ask()
        for sig in (signal.SIGTERM, signal.SIGKILL):
            self.stop(sig)
            starts = len(self.events("core.started"))
            self.up()
            self.held(starts)
            self.idle_before()
        open(self.signed, "w").close()
        self.once()

    def test_codex_chosen_meanwhile(self):
        self.up()
        self.ask()
        self.stop()
        self.config({"host": "codex", "engines": {"default": "codex", "allowed": ["codex"]}})
        starts = len(self.events("core.started"))
        self.up()
        self.held(starts)
        self.idle_before()
        self.sign_in_codex()
        self.once()

    def test_the_real_codex_takes_each_once(self):
        """The codex of this machine with a made-up API behind it (no model): what it was asked, counted at the API."""
        from tests.test_critic_scope import real_codex
        real = real_codex()   # not the tests' guard before it in PATH
        if not real:
            self.skipTest("no codex on this machine")
        from tools import codex_compat
        api = codex_compat.FakeApi()
        self.addCleanup(api.stop)
        self.env["HUB_CODEX_BIN"] = exe.script(os.path.join(self.root, "codex-real"), (   # the flags go after the subcommand
            f"import os, sys\nargv = sys.argv[1:]\nif argv[:1] == ['app-server']:\n    argv[1:1] = {codex_compat.provider(api.url)!r}\n"
            f"os.execv({real!r}, [{real!r}, *argv])\n"))
        self.config({"host": "codex", "engines": {"default": "codex", "allowed": ["codex"]}, "codex": {"model": "gpt-first"}})
        self.up()
        self.ask()
        self.stop()
        starts = len(self.events("core.started"))
        self.up()
        self.held(starts)
        self.assertEqual(api.bodies, [])
        self.sign_in_codex()
        self.once(60)
        first = [json.dumps(b["input"][-1]) for b in api.bodies]   # the last thing said in each request
        self.assertEqual([sum(w in x for x in first) for w in (TASK, WORDS)], [1, 1], first)


if __name__ == "__main__":
    unittest.main()
