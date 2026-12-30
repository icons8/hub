"""The bus's liaison looks where its own card stands (`hub show qN`) and reads nothing else of the hub: the words are
checked by its guard and by `hub`, whose card it is — by `hub` alone, against the core's state (core/liaisoncli.py)."""
import tests  # noqa: F401 — keep the machine's settings out
import os
import subprocess
import sys
import tempfile
import unittest

import platforms
from core import i18n, journal, liaison
from hooks import liaison_guard

HUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
CORE = {"channel": "core", "owner": False}
OWNER = {"channel": "cli", "owner": True}
MINE, THEIRS = "Send the tile list to the other hub?", "Pay the map supplier 4120?"


def form(text):
    return {"questions": [{"question": text, "options": [{"label": "Send"}, {"label": "Don't send"}]}]}


# a command of the shell and whether it is open; closed whatever card it names
COMMANDS = (("hub show q5", True), ("  hub show q5 ", True),
            ("hub show Q5", False), ('hub show "q5"', False), ("hub show 'q5'", False), ("hub show q5x", False),
            ("hub show q", False), ("hub show 5", False), ("hub show q\u0665", False), ("hub show", False),
            ("hub show m5", False), ("hub show d5", False), ("hub show maps", False), ("hub show liaison", False),
            ("hub show q5 m2", False), ("hub show q5 q6", False), ("hub show q5 --full", False),
            ("hub show --full q5", False), ("hub show q5 -n 5", False), ("hub show q5 --grep x", False),
            ("hub show --grep x", False), ("hub show q5 && hub show m2", False), ("hub show q5; hub show m2", False),
            ("hub show q5 | head", False), ("hub show q5 2>&1", False), ("hub show q5\nhub show m2", False),
            ("hub show $(cat x)", False), ("HUB_SESSION=maps hub show q5", False), ("hub task show q5", False))


class Guard(unittest.TestCase):
    def test_only_one_numbered_card_and_nothing_else_of_show(self):
        for cmd, ok in COMMANDS:
            with self.subTest(cmd):
                self.assertEqual(liaison_guard.reason("Bash", {"command": cmd}) is None, ok)
                self.assertEqual(liaison_guard.codex_reason("Bash", {"command": cmd}) is None, ok)

    def test_the_words_as_hub_gets_them(self):
        for words in (["show", "q5", "--full"], ["show", "q5", ""], ["show", "q5\n"], ["show", "q5 m2"], ["show", "Q5"],
                      ["show"], ["show", "m5"], ["task", "q5"], []):
            self.assertFalse(liaison.may_run(words), words)
        self.assertTrue(liaison.may_run(["show", "q5"]))

    def test_the_refusals_say_what_is_open(self):
        self.assertIn("hub show qN", liaison_guard.WHY)
        self.assertIn("any other hub show is closed", liaison_guard.WHY)
        self.assertIn("hub show qN", i18n.t("cli.bus.liaison_closed", cmd="show"))


class Cli(unittest.TestCase):
    """`hub` itself, as the session `liaison`: the guard is not in the way here."""

    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="hublsh-")
        self.addCleanup(platforms.current.rmtree, self.state)
        self.j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        self.start("liaison", liaison=True, role="agent", **CORE)
        self.j.append("core.bus_enabled", None, {"label": "Maps hub"})   # off, it takes no words
        self.start("maps", **OWNER)

    def start(self, name, **data):
        self.j.append("session.requested", name, {"cwd": self.state, "session_id": "s-" + name, **data})
        self.j.append("session.started", name, {"session_id": "s-" + name})
        self.j.append("turn.started", name, {"marker": None})

    def ask(self, name, text, rid, tool="AskUserQuestion", **data):
        given = form(text) if tool == "AskUserQuestion" else {"command": text}
        return "q%d" % self.j.append("permission.requested", name, {
            "request_id": rid, "tool": tool, "interactive": tool == "AskUserQuestion", "input": given, **data})["seq"]

    def show(self, *words, me="liaison"):
        env = {k: v for k, v in os.environ.items() if k not in ("HUB_EXTENSION", "HUB_MODULE", "HUB_WEB_PORT")}
        env.update(HUB_STATE_DIR=self.state, HUB_CONFIG_DIR=self.state, HUB_CONFIG=os.path.join(self.state, "hub.json"),
                   HUB_CLI_WAIT="0", HUB_SESSION=me)
        r = subprocess.run([sys.executable, HUB, "show", *words], env=env, capture_output=True, text=True,
                           encoding="utf-8", timeout=60, stdin=subprocess.DEVNULL)
        return r.returncode, r.stdout, r.stderr

    def closed(self, *words):
        code, out, err = self.show(*words)
        self.assertNotEqual(code, 0, words)
        self.assertEqual(out, "", words)
        self.assertIn("closed to the liaison", err, words)
        for text in (MINE, THEIRS, "4120", "maps", "Traceback"):
            self.assertNotIn(text, err, words)
        return err

    def test_its_own_card_open_and_then_closed(self):
        mine = self.ask("liaison", MINE, "r1")
        code, out, err = self.show(mine)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn(MINE, out)
        self.assertIn("state: open", out)
        self.j.append("question.withdrawn", "liaison", {"id": mine, "why": "replaced", "channel": "session",
                                                        "owner": False, "sender": "liaison"})
        code, out, _ = self.show(mine)
        self.assertEqual(code, 0)
        self.assertNotIn("state: open", out)
        self.assertIn("replaced", out)

    def test_its_own_card_answered_by_a_press_and_in_words(self):
        pressed = self.ask("liaison", MINE, "r1")
        self.j.append("permission.answered", "liaison", {"request_id": "r1", "behavior": "allow", "answers": {MINE: "Send"},
                                                         "channel": "web", "owner": True})
        self.assertIn(f"{MINE} \u2192 Send", self.show(pressed)[1])
        typed = self.ask("liaison", MINE, "r2")
        self.j.append("turn.stopped", "liaison", {})
        said = "Yes, but drop the last line"
        self.j.append("message.received", None, {"to": "liaison", "text": said, "channel": "web", "owner": True})
        sess = journal.load_state(self.state)["sessions"]["liaison"]   # no record of the card is left on the session
        self.assertNotIn(typed, [a.get("id") for a in [*sess["asks"], *(sess.get("answered") or [])]])
        code, out, err = self.show(typed)
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("state: answered", out)
        self.assertIn(said, out)

    def test_a_foreign_card_answered_in_words_is_closed(self):
        theirs = self.ask("maps", THEIRS, "r1")
        self.j.append("turn.stopped", "maps", {})
        self.j.append("message.received", None, {"to": "maps", "text": "Yes, " + THEIRS, "channel": "web", "owner": True})
        self.assertIn("state: answered", self.show(theirs, me="maps")[1])
        self.closed(theirs)

    def test_a_foreign_card_and_a_number_that_is_none_get_the_same_refusal(self):
        theirs = self.ask("maps", THEIRS, "r1")
        self.assertIn(THEIRS, self.show(theirs, me="maps")[1])   # it is there to be read, by the others
        self.assertEqual(self.closed(theirs).replace(theirs, "qN"), self.closed("q99999").replace("q99999", "qN"))

    def test_a_card_of_a_removed_session_is_closed(self):
        theirs = self.ask("maps", THEIRS, "r1")
        self.j.append("session.remove_requested", "maps", dict(OWNER))
        self.closed(theirs)

    def test_a_number_of_its_own_that_is_no_form_is_closed(self):
        msg = self.j.append("message.received", None, {"to": "liaison", "text": THEIRS, **OWNER})["seq"]
        self.closed(f"q{msg}")
        self.closed(f"m{msg}")
        self.closed(self.ask("liaison", "ls", "r2", tool="Bash"))   # a permission, not a form of its own

    def test_a_session_called_like_a_card_is_not_read(self):
        self.start("q7000", **OWNER)
        self.j.append("message.received", None, {"to": "q7000", "text": THEIRS, **OWNER})
        self.closed("q7000")

    def test_nothing_more_goes_with_the_card(self):
        mine = self.ask("liaison", MINE, "r1")
        for words in ((mine, "--full"), (mine, "m2"), (mine, "--grep", "x"), (mine, "-n", "5"), ("Q" + mine[1:],),
                      ("--grep", "Pay"), ("maps",), ("liaison",), ()):
            self.closed(*words)


class Held(unittest.TestCase):
    """What the state holds decides, not the number: the core's own card and a session only named `liaison`."""

    def own(self, sess, ev):
        from unittest import mock
        from core import liaisoncli
        with mock.patch.object(journal, "load_state", return_value={"sessions": {"liaison": sess}}), \
                mock.patch.object(journal, "event_at", return_value=ev), \
                mock.patch("core.views.entry", return_value=["the card"]):
            return liaisoncli.own_card("/s", "q5")

    def test_whose_the_card_is(self):
        ev = {"seq": 5, "type": "permission.requested", "entity": "liaison", "data": {"tool": "AskUserQuestion"}}
        mine = {"name": "liaison", "liaison": True, "state": "idle", "asks": [{"id": "q5"}]}
        self.assertEqual(self.own(mine, ev), ["the card"])
        self.assertEqual(self.own({**mine, "asks": [], "answered": [{"id": "q5"}]}, ev), ["the card"])
        for sess, got in ((({**mine, "asks": [{"id": "q5", "hubbus": {"kind": "in"}}]}), ev),   # a held message
                          (mine, {**ev, "type": "core.bus_received"}), (mine, {**ev, "entity": "maps"}), (mine, None),
                          ({**mine, "asks": []}, ev),   # not held: an earlier session of the name, or long closed
                          ({**mine, "state": "removed"}, ev), ({**mine, "liaison": False}, ev)):
            self.assertEqual(self.own(sess, got), [], (sess, got))


if __name__ == "__main__":
    unittest.main()
