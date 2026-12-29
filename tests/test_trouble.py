"""An account the service does not let in, and a spent limit, on a hub born with the new first run (core/trouble.py): the
snapshot says which it is instead of the raw line of the API, and after another sign-in the refused message goes to its
session again. Before: the person read "API Error: 403 ..." and had to write the task anew. An earlier hub has neither."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import reducer, trouble, views

OWNER = {"channel": "web", "owner": True}
CORE = {"channel": "core", "owner": False}
PLAN = "Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due"
ORG = "Your organization has disabled Claude subscription access for Claude Code · Use an Anthropic API key instead"
ROUTE = "Failed to authenticate. API Error: 403 Request not allowed"
REVOKED = "Failed to authenticate: OAuth token revoked. Please log in again or contact your administrator."
LIMIT = "You've hit your session limit · resets 3pm"
TASK = "show what takes up space"


class Refused(unittest.TestCase):
    born = True

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        if self.born:
            self.st["first_run"] = {"since": 1000}
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.ev("session.requested", "disk", cwd="/d", session_id="s-d", **OWNER)
        self.ev("session.started", "disk")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type, "entity": entity, "data": data})
        self.actions += acts
        self.assertIsNone(why, (type, entity))

    def refused(self, text, **extra):
        self.ev("message.received", None, to="disk", text=TASK, attachments=[{"path": "/d/list.txt", "name": "list.txt"}], **OWNER)
        mid = f"m{self.seq}"
        self.ev("turn.started", "disk", marker=mid)
        self.ev("turn.result", "disk", text=text, is_error=True, turns=0, **extra)
        self.ev("turn.stopped", "disk")
        return mid

    def row(self):
        r = views.Reader()
        r.state = self.st
        return next(s for s in r.snapshot(now=1000 + self.seq)["sessions"] if s["name"] == "disk")

    def again(self):
        return [m for m in self.st["messages"].values() if TASK in m["text"] and not m.get("from_owner")]


class ANewHub(Refused):
    def test_a_plan_with_no_access_is_named(self):
        for text in (PLAN, ORG, "Claude Max, Ultra, or Pro is required to connect to Claude Code"):
            self.refused(text)
            self.assertEqual(self.row()["trouble"], {"kind": "plan", "engine": "claude"}, text)

    def test_a_403_is_a_plan_only_maybe_and_a_revoked_sign_in_is_not_one(self):
        self.refused(ROUTE)
        self.assertEqual(self.row()["trouble"], {"kind": "plan", "engine": "claude", "maybe": True})
        self.refused(REVOKED)
        self.assertEqual(self.row()["trouble"], {"kind": "auth", "engine": "claude"})

    def test_other_errors_are_not_the_accounts(self):
        for text in ("API Error: 500 Internal server error", "API Error: Repeated 529 Overloaded errors",
                     "Prompt is too long", "Claude Opus is not available with the Claude Pro plan."):
            self.refused(text)
            self.assertNotIn("trouble", self.row(), text)

    def test_a_limit_says_until_when(self):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": "account.limits", "entity": None, "data": {
            "status": "rejected", "type": "five_hour", "windows": {"five_hour": {"used": 1, "resets": 9000}}}})
        self.assertIsNone(why)
        self.refused(LIMIT)
        self.assertEqual(self.row()["trouble"], {"kind": "limit", "engine": "claude", "until": 9000})

    def test_a_limit_nobody_named_the_end_of(self):
        self.refused(LIMIT)
        self.assertEqual(self.row()["trouble"], {"kind": "limit", "engine": "claude", "until": None})

    def test_another_account_gets_the_same_message_once(self):
        mid = self.refused(PLAN)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertNotIn("trouble", self.row())
        (go,) = self.again()
        self.assertEqual((go["session"], go.get("re"), go["attachments"][0]["path"]), ("disk", mid, "/d/list.txt"))
        self.assertTrue(self.st["sessions"]["disk"]["dirty"] or any(a["do"] in ("spawn", "release") for a in self.actions))
        self.ev(trouble.SIGNED_IN, None, **OWNER)   # and nothing more on the next sign-in
        self.assertEqual(len(self.again()), 1)

    def test_a_403_taken_for_the_networks_continues_once(self):
        self.refused(ROUTE)
        self.assertTrue(self.st["sessions"]["disk"].get("net_cut"))
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertFalse(self.st["sessions"]["disk"].get("net_cut"))
        self.assertEqual(len(self.again()), 1)

    def test_the_person_wrote_meanwhile(self):
        self.refused(PLAN)
        self.st["sessions"]["disk"]["dirty"] = True   # the message waits: nothing is typed yet
        self.ev("message.received", None, to="disk", text="never mind", **OWNER)
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])

    def test_chatgpt_instead_takes_the_session_and_its_message(self):
        self.refused(PLAN)
        self.ev("engines.set", None, main="codex", allowed=["codex"], **CORE)
        self.assertEqual(self.st["sessions"]["disk"]["engine"], "codex")
        self.assertEqual(len(self.again()), 1)

    def test_the_same_engines_again_after_a_restart_move_nothing(self):
        self.refused(PLAN)
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.assertEqual((self.again(), self.row()["trouble"]["kind"]), ([], "plan"))

    def test_the_network_down_goes_on_by_itself(self):
        self.refused("API Error: Can't reach the API server (ENOTFOUND)")
        self.assertEqual(self.row()["trouble"], {"kind": "net", "engine": "claude"})

    def test_the_feed_names_it(self):
        r = views.Reader()
        r.state = self.st
        row = lambda text: views._items(self.st, {"seq": 9, "ts": 9, "type": "turn.result", "entity": "disk", "data": {"text": text, "is_error": True}})[0][1]["text"]   # noqa: E731
        self.assertEqual(row(PLAN), "Claude did not let this account in")
        self.assertEqual(row("something odd"), "something odd")
        self.st.pop("first_run")
        self.assertEqual(row(PLAN), PLAN)

    def test_the_page_asks_to_sign_in_again_only_when_the_account_is_at_fault(self):
        rows = lambda **x: [{"trouble": {"engine": "claude", **x}}, {}]   # noqa: E731
        paid, free = (lambda: {"subscriptionType": "max"}), (lambda: {"loggedIn": True})
        self.assertTrue(trouble.refused(rows(kind="plan"), paid))
        self.assertTrue(trouble.refused(rows(kind="auth"), paid))
        self.assertTrue(trouble.refused(rows(kind="plan", maybe=True), free))
        self.assertFalse(trouble.refused(rows(kind="plan", maybe=True), paid))
        self.assertFalse(trouble.refused(rows(kind="limit"), free))

    def test_an_answer_clears_it(self):
        self.refused(PLAN)
        self.ev("message.received", None, to="disk", text="again", **OWNER)
        self.ev("turn.started", "disk", marker=f"m{self.seq}")
        self.assertNotIn("trouble", self.row())


class AnEarlierHub(Refused):
    born = False

    def test_nothing_new(self):
        self.refused(PLAN)
        self.assertNotIn("trouble", self.row())
        self.ev(trouble.SIGNED_IN, None, **OWNER)
        self.assertEqual(self.again(), [])
        self.assertNotIn("trouble", self.st["sessions"]["disk"])


if __name__ == "__main__":
    unittest.main()
