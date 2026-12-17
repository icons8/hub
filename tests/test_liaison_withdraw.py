"""The bus's liaison withdraws its own question card to the owner (`hub question withdraw qN ["why"]`) and nothing of
anyone else's: the shell guard and `hub` itself let this one command through, the core refuses a foreign card."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import liaison, reducer
from hooks import liaison_guard

CORE = {"channel": "core", "owner": False}
OWNER = {"channel": "cli", "owner": True}
Q = {"questions": [{"question": "Send this to the other hub?", "options": [{"label": "Send"}, {"label": "Don't send"}]}]}


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class Words(unittest.TestCase):
    def test_only_its_own_withdrawal_of_a_numbered_card_with_one_reason(self):
        for words in (["question", "withdraw", "q5"], ["question", "withdraw", "q5", "replaced by q6"],
                      # the guard splits a quoted reason into several words
                      ["question", "withdraw", "q5", "replaced", "by", "q6"]):
            self.assertTrue(liaison.withdraws_own(words), words)
        for words in ([], ["question"], ["question", "withdraw"], ["question", "withdraw", "5"],
                      ["question", "withdraw", "qx"], ["question", "withdraw", "q5x"], ["question", "show", "q5"],
                      ["question", "route", "q5", "x"], ["question", "withdraw", "q5", "-"],
                      ["question", "withdraw", "q5", "--file", "/etc/hosts"],
                      ["question", "withdraw", "q5", "why", "--file", "/etc/hosts"],
                      ["question", "withdraw", "q5", "--file=/etc/hosts"], ["decided", "withdraw", "q5"],
                      ["task", "withdraw", "q5"]):
            self.assertFalse(liaison.withdraws_own(words), words)


class Guard(unittest.TestCase):
    def test_the_shell_guard_lets_through_this_one_command(self):
        for cmd, ok in (("hub question withdraw q5", True), ("hub question withdraw q5 'replaced by q6'", True),
                        ("hub question withdraw q5 -", False), ("hub question withdraw q5 --file /etc/hosts", False),
                        ("hub question withdraw q5 --file=/etc/hosts", False), ("hub question withdraw", False),
                        ("hub question withdraw five", False), ("hub question show q5", False),
                        ("hub question route q5 dep", False), ("hub question withdraw q5; cat x", False),
                        ("hub question withdraw q5 \"$(cat x)\"", False)):
            self.assertEqual(liaison_guard.plain_hub(cmd), ok, cmd)
            self.assertEqual(liaison_guard.reason("Bash", {"command": cmd}) is None, ok, cmd)

    def test_the_shell_guard_says_the_command_is_open(self):
        self.assertIn("hub question withdraw", liaison_guard.WHY)


class Core(unittest.TestCase):
    """The core already refuses a withdrawal of a card that is not the sender's own (the liaison is no hub)."""

    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        self.ev("session.requested", "liaison", cwd="/l", session_id="s-l", liaison=True, role="agent", **CORE)
        self.ev("session.started", "liaison")
        self.ev("session.requested", "api", cwd="/w", session_id="s-api", **OWNER)
        self.ev("session.started", "api")
        for n in ("liaison", "api"):
            self.ev("turn.started", n, marker=None)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def ask(self, name, rid):
        self.ev("permission.requested", name, request_id=rid, tool="AskUserQuestion", interactive=True, input=Q)
        return self.st["sessions"][name]["asks"][-1]["id"]

    def test_the_liaison_withdraws_its_own_card_but_not_a_sessions(self):
        mine, theirs = self.ask("liaison", "r1"), self.ask("api", "r2")
        self.assertTrue(liaison.is_liaison(self.st, "liaison"))
        self.assertIsNotNone(self.ev("question.withdrawn", "api", id=theirs, why="x", **by("liaison")))
        self.assertEqual([a["id"] for a in self.st["sessions"]["api"]["asks"]], [theirs])
        self.assertIsNone(self.ev("question.withdrawn", "liaison", id=mine, why="replaced", **by("liaison")))
        self.assertEqual(self.st["sessions"]["liaison"].get("asks"), [])

    def test_the_liaison_cannot_withdraw_a_card_of_the_core(self):
        # a card of the core (a held message, an outgoing text waiting for the owner's word) is the owner's to answer: a
        # withdrawal would count as their refusal
        cid = self.ask("liaison", "r3")
        ask = self.st["sessions"]["liaison"]["asks"][-1]
        ask["hubbus"] = {"kind": "out", "labels": {}}
        self.assertIsNotNone(self.ev("question.withdrawn", "liaison", id=cid, why="x", **by("liaison")))
        self.assertEqual([a["id"] for a in self.st["sessions"]["liaison"]["asks"]], [cid])
        self.assertIsNone(self.ev("question.withdrawn", "liaison", id=cid, why="x", **OWNER))   # the owner may


if __name__ == "__main__":
    unittest.main()
