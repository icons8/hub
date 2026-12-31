"""The owner's read commands (`hub status`, `hub task list`, `hub task show`) parse state.json once: the state the command
loaded already carries what the language needs, and reading the file a second time for it cost a hub with a 54 MB
state half a second and some 200 MB more per call (issue #253)."""
import tests  # noqa: F401
import json
import os
import re
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

from core import daemon, i18n, journal
from core.daemon import Hub

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(ROOT, "bin", "hub")
OWN = {"channel": "cli", "owner": True}

# bin/hub in-process with an audit hook that counts the opens of state.json; the count goes to stderr last
PROBE = """
import gc, os, runpy, sys
n = [0]
def hook(ev, args):
    if ev == "open" and isinstance(args[0], str) and os.path.basename(args[0]) == "state.json":
        n[0] += 1
sys.addaudithook(hook)
sys.argv = [sys.argv[1]] + sys.argv[2:]
try:
    runpy.run_path(sys.argv[0], run_name="__main__")
finally:
    sys.stderr.write("\\nSTATE_OPENS=%d\\nFROZEN=%d\\n" % (n[0], gc.get_freeze_count()))
"""


class ReadCommandsParseTheStateOnce(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        h = Hub(tempfile.mkdtemp(prefix="stateonce-"), types.SimpleNamespace())
        h.execute = lambda a: None
        for i in range(daemon.STATE_EVERY):
            h.record("session.requested", f"s-{i}", {"cwd": f"/home/x/s{i}", "session_id": f"id-{i}", **OWN})
        cls.dir = h.state_dir
        assert journal.read_state_file(cls.dir)["seq"] > 0   # the state file is there

    def opens(self, *args, me=None):
        cfg = os.path.join(self.dir, "config")
        os.makedirs(cfg, exist_ok=True)
        with open(os.path.join(self.dir, "hub.json"), "w") as f:
            json.dump({}, f)
        env = {k: v for k, v in os.environ.items() if k not in ("HUB_LANG", "HUB_SESSION")}   # the owner's terminal:
        env.update(HUB_STATE_DIR=self.dir, HUB_CONFIG=os.path.join(self.dir, "hub.json"),   # its language is looked up
                   HUB_CONFIG_DIR=cfg, HUB_CLI_WAIT="0", **({"HUB_SESSION": me} if me else {}))
        p = subprocess.run([sys.executable, "-c", PROBE, HUB, *args], cwd=ROOT, env=env, capture_output=True,
                           text=True, timeout=60)
        # what the command holds is left to the end of the process: the exit does not go over the state to free it
        self.assertGreater(int(re.search(r"^FROZEN=(\d+)$", p.stderr, re.M)[1]), 1000, args)
        found = re.findall(r"^STATE_OPENS=(\d+)$", p.stderr, re.M)
        self.assertEqual(len(found), 1, p.stderr)
        return int(found[0])

    def test_status(self):
        self.assertEqual(self.opens("status"), 1)

    def test_task_list(self):
        self.assertEqual(self.opens("task", "list"), 1)

    def test_task_show(self):
        self.assertEqual(self.opens("task", "show", "d999"), 1)

    def test_a_letter_of_a_session(self):
        """The line about the limit (executors.over_limit_note) and the hint to the hub about a broken-off task
        (brokenoff.tell) take the state the command has read; a word that can wake no executor of the sender reads none, and
        so does the hub's that names the task: the hub has no limit."""
        for n, args in ((1, ("send", "s-1", "look again")), (1, ("send", "s-1", "--about", "d1", "look again")),
                        (1, ("session", "wake", "s-1", "look again")), (1, ("session", "wake", "s-1", "--about", "d1", "look")),
                        (1, ("session", "wake", "s-1")), (1, ("session", "wake", "s-1", "--about", "d1")),
                        (0, ("slash", "/compact"))):
            with self.subTest(args=args):
                self.assertEqual(self.opens(*args, me="s-0"), n)
        for args in (("send", "s-1", "--about", "d1", "look again"), ("session", "wake", "s-1", "--about", "d1", "look")):
            with self.subTest(args=args):
                self.assertEqual(self.opens(*args, me="hub"), 0)


class LanguageFromTheReadState(unittest.TestCase):
    """i18n.saved_state takes the language from a state file this process has just read, while the file is the same."""

    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="stateonce-")
        self.write({"owner": {"lang": "de"}})

    def write(self, state):
        path = os.path.join(self.dir, journal.STATE_FILE)
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            json.dump({"seq": 1, "offset": 0, "state": state}, f)
        os.replace(path + ".tmp", path)

    def test_the_same_file_is_not_parsed_again(self):
        journal.read_state_file(self.dir)
        real, parsed = json.loads, []
        with mock.patch("json.loads", lambda s, *a, **kw: (parsed.append(1), real(s, *a, **kw))[1]):
            facts = i18n.saved_state(self.dir)
        self.assertEqual(parsed, [])
        self.assertEqual(facts["owner"]["lang"], "de")

    def test_a_replaced_file_is_read_anew(self):
        journal.read_state_file(self.dir)
        self.write({"owner": {"lang": "fr", "came": {"lang": "it"}}, "ui_lang_default": "ru"})
        facts = i18n.saved_state(self.dir)
        self.assertEqual((facts["owner"]["lang"], facts["owner"]["came"], facts["ui_lang_default"]), ("fr", "it", "ru"))

    def test_a_gone_file_is_none(self):
        journal.read_state_file(self.dir)
        os.remove(os.path.join(self.dir, journal.STATE_FILE))
        self.assertIsNone(i18n.saved_state(self.dir))


if __name__ == "__main__":
    unittest.main()
