"""`hub send` run with no terminal at all (launchd, systemd, cron, a script another program starts) and without
HUB_SCHEDULE_JOB is still filed as the owner's message, but nobody typed it: a daily report written this way to a session
with an open card closed the card as "answered by the owner". bin/hub now says so in the fact (`no_tty`), and the core
delivers such a message as before but does not take it for an answer to a card or a form, nor for the owner having seen
the session. An answer from a script is the explicit `hub answer`."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import owner, reducer, spool
from platforms import windows

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HUB = os.path.join(REPO, "bin", "hub")
OWNER = {"channel": "cli", "owner": True}
SCRIPT = {"channel": "cli", "owner": True, "no_tty": True}   # this is how bin/hub files a message sent with no terminal
Q = {"questions": [{"question": "Take option A for the tile cache?","options": [{"label": "Yes"}, {"label": "No"}]}]}


class CliSaysThereIsNoTerminal(unittest.TestCase):
    def cli(self, *args, stdin=subprocess.DEVNULL, **env):
        state = tempfile.mkdtemp(prefix="nottyword-")
        self.addCleanup(platforms.current.rmtree, state)
        e = {k: v for k, v in os.environ.items()
             if k not in ("HUB_SESSION", "HUB_SCHEDULE_JOB", "HUB_EXTENSION", "HUB_MODULE")}
        r = subprocess.run([sys.executable, HUB, *args], stdin=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           text=True, env={**e, "HUB_STATE_DIR": state, "HUB_CLI_WAIT": "0", **env})
        self.assertEqual(r.returncode, 0, r.stderr)
        (ev,) = [ev for _, ev in spool.take(os.path.join(state, "spool"))]
        return ev["data"]

    def test_only_a_message_sent_with_no_terminal_says_so_and_stays_the_owners(self):
        # other commands and other speakers are not marked
        self.assertNotIn("no_tty", self.cli("decided", "x"))
        self.assertNotIn("no_tty", self.cli("send", "hub", "x", HUB_SESSION="w"))
        self.assertNotIn("no_tty", self.cli("send", "hub", "x", HUB_SCHEDULE_JOB="mon"))
        if os.name == "posix":   # typed in a terminal: output piped away, the keyboard is a pseudo-terminal
            import pty
            master, slave = pty.openpty()
            self.addCleanup(os.close, master)
            try:
                data = self.cli("send", "hub", "yes", stdin=slave)
            finally:
                os.close(slave)
            self.assertEqual((data["channel"], data["owner"]), ("cli", True))
            self.assertNotIn("no_tty", data)
        data = self.cli("send", "hub", "daily report: 3 errors")
        self.assertEqual((data["channel"], data["owner"], data.get("no_tty")), ("cli", True, True))


class WindowsTerminal(unittest.TestCase):
    """windows.is_terminal over a stand-in kernel32: isatty() is True there for NUL and False for a Git Bash window."""

    def told(self, console=False, kind=3, name=""):
        from platforms import windows_console   # here: the other tests then load, and are red, on the code before it

        class Kernel:
            def GetConsoleMode(self, handle, mode):
                return console

            def GetFileType(self, handle):
                return kind

            def GetFileInformationByHandleEx(self, handle, what, buf, size):
                raw = name.encode("utf-16-le")
                buf.raw = (len(raw).to_bytes(4, "little") + raw).ljust(size, b"\0")
                return bool(name)

        class Stream:
            def fileno(self):
                return 0

            def isatty(self):
                raise AssertionError("isatty() says nothing here")

        msvcrt = types.SimpleNamespace(get_osfhandle=lambda fd: 7)
        with mock.patch.dict(sys.modules, msvcrt=msvcrt), mock.patch.object(windows_console, "_kernel32", Kernel):
            return windows.is_terminal(Stream())

    def test_a_console_and_a_git_bash_window_are_terminals_and_nul_and_a_plain_pipe_are_not(self):
        self.assertTrue(self.told(console=True, kind=2))
        self.assertTrue(self.told(name="\\msys-dd50a72ab4668b33-pty0-to-master"))
        self.assertTrue(self.told(name="\\cygwin-e022582115c10879-pty12-from-master"))
        self.assertFalse(self.told(kind=2))   # NUL: a character device that is no console
        self.assertFalse(self.told())         # a pipe whose name is not told
        self.assertFalse(self.told(name="\\Win32Pipes.00001a2c.00000003"))
        self.assertFalse(self.told(name="\\msys-dd50a72ab4668b33-1234-pipe-0x1"))   # a | b in Git Bash
        self.assertFalse(self.told(kind=1, name="\\msys-dd50a72ab4668b33-pty0-to-master"))   # a file of that name


class CoreDoesNotTakeItForAnAnswer(unittest.TestCase):
    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.requested", "dev", cwd="/d", session_id="s-dev", **OWNER)
        self.ev("session.started", "hub")
        self.ev("session.started", "dev")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def card(self, name):
        self.ev("turn.started", name, marker=None, prompt_head="x")
        self.ev("permission.requested", name, request_id="r1", tool="AskUserQuestion", interactive=True, input=Q)
        self.ev("turn.result", name, text="asked")
        self.ev("turn.stopped", name)
        return self.st["sessions"][name]["asks"][-1]["id"]

    def send(self, to, text, who=SCRIPT):
        self.assertIsNone(self.ev("message.received", None, to=to, text=text, **who))
        return self.st["messages"][f"m{self.seq}"]

    def asks(self, name):
        return [a["id"] for a in self.st["sessions"][name].get("asks") or []]

    def test_a_script_message_leaves_the_card_open_and_is_delivered(self):
        q = self.card("dev")
        msg = self.send("dev", "daily report: 3 errors")
        self.assertEqual((msg["session"], msg.get("answers_question")), ("dev", None))
        self.assertTrue(msg.get("from_owner"))   # still his message: only not an answer
        self.assertEqual(msg["text"], "daily report: 3 errors")
        self.assertEqual(self.asks("dev"), [q])
        self.assertIn("q:dev:r1", [x[0] for x in owner.questions(self.st)])
        # typed in a terminal afterwards (no mark), the words are an answer, as before
        msg = self.send("dev", "yes", who=OWNER)
        self.assertEqual((msg.get("answers_question"), self.asks("dev")), (q, []))

    def test_a_script_quoting_the_card_does_not_answer_it(self):
        q = self.card("dev")
        msg = self.send("hub", "Take option A for the tile cache? Yes")
        self.assertEqual((msg["session"], msg.get("answers_question")), ("hub", None))
        self.assertEqual(self.asks("dev"), [q])
        msg = self.send("hub", "Take option A for the tile cache? Yes", who=OWNER)   # the owner copying it does
        self.assertEqual((msg["session"], msg.get("answers_question"), self.asks("dev")), ("dev", q, []))

    def test_a_script_message_does_not_answer_an_open_form(self):
        self.ev("turn.started", "dev", marker=None, prompt_head="x")
        self.ev("permission.requested", "dev", request_id="r1", tool="AskUserQuestion", interactive=False, input=Q)
        self.assertEqual(self.st["sessions"]["dev"]["state"], "dialog")
        self.actions = []
        msg = self.send("dev", "daily report")
        self.assertFalse(msg.get("answered_form"))
        self.assertFalse([a for a in self.actions if a.get("do") == "respond"])
        self.assertEqual(self.st["sessions"]["dev"]["state"], "dialog")
        msg = self.send("dev", "yes", who=OWNER)   # typed in a terminal: the form is answered, as before
        self.assertEqual(msg.get("answered_form"), "r1")

    def test_a_script_message_is_not_the_owner_having_seen_the_session(self):
        seen = dict(self.st["owner"].get("seen") or {})
        self.send("dev", "daily report")
        self.assertEqual(self.st["owner"].get("seen") or {}, seen)
        self.send("dev", "looking", who=OWNER)
        self.assertEqual(self.st["owner"]["seen"].get("dev"), self.seq)

    HUB = {"channel": "session", "owner": False, "sender": "hub"}

    def test_the_hub_passing_a_script_message_on_does_not_answer_the_card(self):
        q = self.card("dev")
        msg = self.send("hub", "daily report")
        for kind, to in (("message.received", {"to": "dev"}), ("delegation.created", {"session": "dev"})):
            why = self.ev(kind, None, text="daily report", card=q, **{"for": msg["id"]}, **to, **self.HUB)
            self.assertIn("nobody typed", str(why), kind)
            self.assertEqual(self.asks("dev"), [q])
        self.assertIsNone(owner.cards_note(self.st, msg["id"], 1000 + self.seq, hub="hub"))   # no hint to relay it
        typed = self.send("hub", "yes", who=OWNER)
        self.assertIn(q, owner.cards_note(self.st, typed["id"], 1000 + self.seq, hub="hub"))
        self.assertIsNone(self.ev("message.received", None, to="dev", text="yes", card=q, **{"for": typed["id"]}, **self.HUB))
        self.assertEqual(self.asks("dev"), [])

    def test_a_task_from_a_script_message_does_not_answer_an_open_form(self):
        self.ev("turn.started", "dev", marker=None, prompt_head="x")
        self.ev("permission.requested", "dev", request_id="r1", tool="AskUserQuestion", interactive=False, input=Q)
        for who, state in ((SCRIPT, "dialog"), (OWNER, "busy")):
            src = self.send("hub", "check the tiles", who=who)
            self.assertIsNone(self.ev("delegation.created", None, session="dev", **{"for": src["id"]}, **self.HUB))
            task = self.st["messages"][f"m{self.seq}"]
            self.assertEqual((bool(task.get("answered_form")), self.st["sessions"]["dev"]["state"]),
                             (who is OWNER, state))

    def test_the_mark_counts_only_from_the_cli(self):
        # only bin/hub outside a session writes it; a page or a module cannot switch the owner's answer off by it
        q = self.card("dev")
        self.assertIsNone(self.send("dev", "yes").get("answers_question"))
        msg = self.send("dev", "yes", who={"channel": "web", "owner": True, "no_tty": True})
        self.assertEqual((msg.get("answers_question"), self.asks("dev")), (q, []))


if __name__ == "__main__":
    unittest.main()
