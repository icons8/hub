"""The bus's liaison withdraws its own question card to the owner (`hub question withdraw qN ["why"]`) and nothing of
anyone else's: the shell guard and `hub` itself let this one command through, the core refuses a foreign card."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import busstate, i18n, liaison, reducer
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


class Refusal(unittest.TestCase):
    def test_the_refusals_name_the_withdrawal_among_what_is_open(self):
        st = reducer.empty()
        st["sessions"]["liaison"] = {"name": "liaison", "liaison": True}
        why = busstate.liaison_refusal(st, "task.run_requested", {"sender": "liaison", "channel": "session"})
        self.assertIn("hub question withdraw", why or "")
        self.assertIn("hub question withdraw", i18n.t("cli.bus.liaison_closed", cmd="show"))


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

    def ev(self, type, entity=None, at=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": at or 1000 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def ask(self, name, rid, at=None):
        self.ev("permission.requested", name, at=at, request_id=rid, tool="AskUserQuestion", interactive=True, input=Q)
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

    def test_a_withdrawn_form_gives_its_item_back_to_the_liaison_from_the_withdrawal(self):
        # the form held an incoming item (asked): once it is gone the item's 30 minutes count from the withdrawal, not
        # from the old question — else a form older than 30 minutes makes it "not handled" at once
        cid = self.ask("liaison", "r1", at=10000)
        inbox = busstate._bus(self.st)["inbox"]
        inbox["b1"] = {"contact": "c", "outcome": None, "ts": 9990, "asked": {"rid": "r1", "ts": 10000, "qid": cid}}
        inbox["b2"] = {"contact": "c", "outcome": None, "ts": 9990, "asked": {"rid": "r9", "ts": 10000}}   # another form's
        later = 10000 + 40 * 60
        self.assertIsNone(busstate._clock(self.st, inbox["b1"], later))   # while the form is open: not counted
        self.assertIsNone(self.ev("question.withdrawn", "liaison", at=later, id=cid, why="replaced", **by("liaison")))
        item = busstate._bus(self.st)["inbox"]["b1"]   # the reducer copies the state
        self.assertEqual(busstate._clock(self.st, item, later + 60), later)
        self.assertNotIn("asked", item)
        self.assertEqual(busstate._bus(self.st)["inbox"]["b2"]["asked"]["rid"], "r9")   # not this form's: left alone

    def test_an_answer_without_a_request_id_touches_no_item(self):
        inbox = busstate._bus(self.st)["inbox"]
        inbox["b3"] = {"contact": "c", "outcome": None, "ts": 9990}
        busstate.liaison_answered(self.st, None, 20000)
        self.assertEqual(inbox["b3"], {"contact": "c", "outcome": None, "ts": 9990})


if __name__ == "__main__":
    unittest.main()
