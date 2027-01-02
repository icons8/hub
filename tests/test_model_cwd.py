"""The core's own model calls work in an empty folder of the hub (core/modelcwd): Claude Code lists its folder's files at
the start, and in a temp folder with tens of thousands of entries that cost seconds of processor time per call."""
import tests  # noqa: F401 — do not see the machine's settings, see tests/__init__.py
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ANSWER = json.dumps({"type": "result", "is_error": False, "result": "[]", "structured_output": {"ok": True},
                     "total_cost_usd": 0.0})


class Started(Exception):
    """A long-lived process was about to start: its folder is all these tests need."""


def script(path):
    spec = importlib.util.spec_from_file_location("model_cwd_" + os.path.basename(path)[:4], os.path.join(ROOT, path))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = os.path.realpath(tempfile.mkdtemp(prefix="model-cwd-"))
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.state, self.temp = os.path.join(self.dir, "state"), os.path.join(self.dir, "temp")
        os.makedirs(self.state)
        os.makedirs(self.temp)
        with open(os.path.join(self.temp, "left by another program"), "w") as f:
            f.write("x")
        lexists = os.path.lexists

        def seen(path):   # what lies above this test's root (dotfiles kept in the home folder: a .git) is not its business
            return lexists(path) and (os.path.basename(path) != ".git" or os.path.commonpath([self.dir, path]) == self.dir)
        for patch in (mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state, "HUB_NO_MODEL": ""}),
                      mock.patch.object(tempfile, "tempdir", self.temp), mock.patch.object(os.path, "lexists", seen)):
            patch.start()
            self.addCleanup(patch.stop)


class Calls(Base):
    """Every short call of the core starts in the hub's empty folder, not in the machine's temp one."""

    def setUp(self):
        super().setUp()
        self.cwds = []
        patch = mock.patch("core.realclaude.find", return_value="/x/claude")
        patch.start()
        self.addCleanup(patch.stop)

    def run_(self, cmd, **kw):
        self.cwds.append(kw.get("cwd"))
        return subprocess.CompletedProcess(cmd, 0, ANSWER, "")

    def popen(self, cmd, **kw):
        self.cwds.append(kw.get("cwd"))
        raise Started

    def check(self):
        self.assertEqual(len(self.cwds), 1)
        self.assertEqual(os.listdir(self.cwds[0]), [])
        self.assertEqual(os.path.commonpath([self.state, self.cwds[0]]), self.state)

    def test_the_watcher(self):
        from modules.watch import watch
        with mock.patch("subprocess.run", self.run_):
            watch._claude("text", "prompt", {"type": "object"})
        self.check()

    def test_a_module_s_call(self):
        from core import modelcall
        modelcall.call("p", "", "haiku", None, 10, 10, run=self.run_)
        self.check()

    def test_the_list_of_models(self):
        from core import modellist
        with mock.patch("subprocess.Popen", self.popen), self.assertRaises(Started):
            modellist.fetch_claude()
        self.check()

    def test_voice_control(self):
        from modules.voice import head_claude
        with mock.patch("subprocess.Popen", self.popen), self.assertRaises(Started):
            head_claude._spawn("sonnet", "prompt", None)
        self.check()

    def test_the_core_s_model_on_codex(self):
        from core import codexmodel
        with mock.patch("subprocess.Popen", self.popen), self.assertRaises(Started):
            codexmodel.run(["/x/codex"], "q", "p", None, "m", "low", 5, {})
        self.check()

    def test_codex_works_where_its_caller_says(self):
        from core import codexmodel
        with mock.patch("subprocess.Popen", self.popen), self.assertRaises(Started):
            codexmodel.run(["/x/codex"], "q", "p", None, "m", "low", 5, {}, cwd=self.temp)
        self.assertEqual(self.cwds, [self.temp])

    def test_the_audit_of_stops(self):
        audit = script(os.path.join("modules", "agent_dev", "stops-audit.py"))
        profile = os.path.join(self.dir, "maps.md")
        with open(profile, "w", encoding="utf-8") as f:
            f.write("a line")
        os.makedirs(audit.own_dir("bundle"), exist_ok=True)
        with open(os.path.join(audit.own_dir("bundle"), "index.json"), "w", encoding="utf-8") as f:
            json.dump({"maps": {"mode": "full", "file": profile}}, f)
        audit.extract("sonnet", None, env={}, run=self.run_)
        self.check()

    def test_the_translator(self):
        with mock.patch.object(sys, "path", list(sys.path)):
            translate = script(os.path.join("tools", "translate.py"))
        with mock.patch("subprocess.run", self.run_):
            translate.ask("system", [], {"type": "object"}, "sonnet")
        self.check()


class Folder(Base):
    def folder(self, *args):
        from core import modelcwd
        return modelcwd.folder(*args)

    def test_one_and_the_same(self):
        first = self.folder()
        self.assertEqual(self.folder(), first)
        self.assertEqual(self.folder(self.state), first)
        if os.name == "posix":
            self.assertEqual(os.stat(first).st_mode & 0o777, 0o700)

    def test_removed_it_is_made_again(self):
        os.rmdir(self.folder())
        self.assertTrue(os.path.isdir(self.folder()))

    def test_it_cannot_be_made(self):
        with open(os.path.join(self.state, "cache"), "w") as f:   # a file where its parent should be
            f.write("")
        self.assertEqual(self.folder(), self.temp)

    def test_no_state_folder(self):
        with mock.patch("core.runtime.state_dir", return_value=""):
            self.assertEqual(self.folder(), self.temp)

    def test_a_state_folder_in_a_repository(self):
        os.mkdir(os.path.join(self.dir, ".git"))   # dotfiles kept in the home folder
        self.assertEqual(self.folder(), self.temp)
        self.assertEqual(os.listdir(self.state), [])

    def test_no_hub_on_the_machine_nothing_is_made(self):
        home = os.path.join(self.dir, "home")
        os.mkdir(home)
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home, "LOCALAPPDATA": home}):
            os.environ.pop("HUB_STATE_DIR")
            self.assertEqual(self.folder(), self.temp)
        self.assertEqual(os.listdir(home), [])

    def test_the_hub_was_uninstalled_under_a_running_process(self):
        self.folder()
        platforms.current.rmtree(self.state)
        self.assertEqual(self.folder(), self.temp)
        self.assertFalse(os.path.exists(self.state))


if __name__ == "__main__":
    unittest.main()
