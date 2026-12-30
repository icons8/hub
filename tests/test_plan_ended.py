"""A pool account whose Claude plan has ended (core/trouble.py: no_plan): every turn on it is refused with a 403 the pool did
not know, so it stayed on that account and all the sessions stood. The refusal is the account's: the pool takes the next one
and the cut turn goes on once. The texts and the code are what Claude Code 2.1.302 and 2.1.355 write for these answers of the
API."""
import tests  # noqa: F401 — hide the machine's settings
import tempfile
import unittest

from core import budget, reducer, trouble
from hosts.streamjson import StreamHost

OWNER = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}
CODE = "oauth_not_allowed_for_organization"
ENDED = ("Claude Code can't use your Claude subscription, usually because your plan has ended or a payment is past due · Pay or "
         "renew at https://claude.ai/settings/billing (if you just paid, try again shortly)")
OLD = ("Your organization has disabled Claude subscription access for Claude Code · Use an Anthropic API key instead, or ask "
       "your admin to enable access")
DISABLED = "API Error: 403 This organization has been disabled."
SEAT = "Claude Code access has not been granted for this account"


class Pool(unittest.TestCase):
    """maps works on the pool account `one`."""
    gateway = None

    def setUp(self):
        self.st, self.seq, self.ts, self.actions = reducer.empty(), 0, 1000, []
        self.ev("account.switched", None, to="one", restart=True, **CORE)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        for name in ("hub", "maps"):
            self.ev("session.started", name)

    def ev(self, event, entity=None, /, **data):
        self.seq += 1
        self.ts += 1
        self.st, self.actions, why = reducer.reduce(self.st, {"seq": self.seq, "ts": self.ts, "type": event, "entity": entity,
                                                              "data": data})
        self.assertIsNone(why, (event, entity, why))

    @property
    def maps(self):
        return self.st["sessions"]["maps"]

    def seen(self, name="one"):
        return (self.st["account"].get("seen") or {}).get(name)

    def ask(self, text="draw the map"):
        self.ev("message.received", None, to="maps", text=text, **OWNER)
        return f"m{self.seq}"

    def refused(self, text=ENDED, **extra):
        mid = self.ask()
        self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.result", "maps", text=text, is_error=True, turns=1, **extra)
        self.ev("turn.stopped", "maps")
        return mid

    def go_on(self):
        return [m for m in self.st["messages"].values() if m["session"] == "maps" and "continue the work" in m["text"]]


class PlanEnded(Pool):
    def test_the_account_is_refused_in_the_words_of_either_version(self):
        for text, extra in ((ENDED, {}), (OLD, {}), (DISABLED, {}), (SEAT, {}),
                            ("some words of a later version", {"api_error_code": CODE})):
            self.setUp()
            self.refused(text, **extra)
            self.assertEqual((self.seen()["status"], self.seen()["type"], self.seen()["plan"]), ("rejected", "auth", True), text)
            self.assertEqual(self.maps["limit_cut"]["account"], "one", text)

    def test_the_turn_goes_on_once_on_the_next_account(self):
        mid = self.refused()
        self.ev("account.switched", None, to="two", restart=True, blocked={"one": self.seen()["windows"]["auth"]["resets"]},
                **{"from": "one"}, **CORE)
        self.assertEqual([a.get("account") for a in self.actions if a.get("do") == "spawn" and a["session"] == "maps"], ["two"])
        self.ev("session.started", "maps")
        (go,) = self.go_on()
        self.assertEqual(go.get("re"), mid, "the answer goes to the person's message")
        self.ev("turn.started", "maps", marker=go["id"])
        self.ev("turn.result", "maps", text="the map is drawn", turns=3)
        self.ev("turn.stopped", "maps")
        self.assertEqual(len(self.go_on()), 1)
        self.assertNotIn("limit_cut", self.maps)
        self.assertFalse([m for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] == "failed"])
        self.assertIsNone(self.seen("two"))

    def test_the_first_refusal_holds_an_hour_and_the_next_a_day(self):
        self.refused()
        first = self.seen()["windows"]["auth"]["resets"]
        self.assertEqual(first, self.ts - 1 + trouble.HOLD)
        self.ts += 60
        self.refused()   # another process still on it: the same episode
        self.assertEqual(self.seen()["windows"]["auth"]["resets"], self.ts - 1 + trouble.HOLD)
        self.ts = self.seen()["windows"]["auth"]["resets"]
        self.refused()
        day = self.seen()["windows"]["auth"]["resets"]
        self.assertEqual(day, self.ts - 1 + trouble.HOLD_AGAIN)
        self.ts += 60
        self.refused()   # a late process does not shorten it
        self.assertEqual(self.seen()["windows"]["auth"]["resets"], day)

    def test_a_fresh_token_of_a_command_account_is_another_account(self):
        self.refused()
        self.ts = self.seen()["windows"]["auth"]["resets"]
        self.ev("account.switched", None, to="one", restart=True, refresh=True, **{"from": "one"}, **CORE)
        self.ev("session.started", "maps")
        self.refused(account="one", gen=self.st["account"]["refreshed"]["one"])
        self.assertEqual(self.seen()["windows"]["auth"]["resets"], self.ts - 1 + trouble.HOLD)

    def test_a_paid_account_is_back_with_its_first_answer(self):
        self.refused()
        until = self.seen()["windows"]["auth"]["resets"]
        self.ev("account.switched", None, to="two", restart=True, blocked={"one": until}, **{"from": "one"}, **CORE)
        self.ev("account.limits", None, account="one", status="allowed", type="seven_day",
                windows={"seven_day": {"used": 0.1, "resets": self.ts + 86400}})
        self.assertNotIn("one", self.st["account"]["blocked"])
        self.assertNotIn("one", self.st["account"]["refused"])

    def test_a_refused_token_within_the_hold_changes_nothing_and_after_it_is_a_first_one(self):
        self.refused()
        until = self.seen()["windows"]["auth"]["resets"]
        token = "Failed to authenticate. API Error: 401 OAuth token has been revoked"
        self.refused(token)   # a process that was still on it
        self.assertEqual((self.seen()["windows"]["auth"]["resets"], self.seen().get("plan")), (until, True))
        self.ts = until
        self.refused(token)
        self.assertEqual((self.seen()["windows"]["auth"]["resets"], self.seen()["revoked"]), (self.ts - 1 + reducer.AUTH_HOLD, False))
        self.assertNotIn("plan", self.seen())

    def test_the_owner_may_have_it_tried_at_once(self):
        # the computer's own sign-in in the pool has no "Refresh": a paid plan is told by asking it
        self.refused()
        self.ev("account.switched", None, to="two", restart=True, blocked={"one": self.ts + 3600}, **{"from": "one"}, **CORE)
        self.ev("account.switched", None, to="one", restart=True, manual=True, force=True, **OWNER)
        self.assertNotEqual(self.seen()["status"], "rejected")
        self.ev("session.started", "maps")
        self.refused("Failed to authenticate. API Error: 401 OAuth token has expired")   # paid for, and a one-off refusal
        self.assertEqual(self.seen()["windows"]["auth"]["resets"], self.ts - 1 + reducer.AUTH_HOLD)
        self.assertNotIn("plan", self.seen())

    def test_an_account_past_its_hold_is_no_reserve_while_another_works(self):
        self.refused()
        now = self.seen()["windows"]["auth"]["resets"] + 1
        five = {"five_hour": {"used": 0.9, "resets": now + 3600}}
        self.ev("account.limits", None, account="two", status="allowed", type="five_hour", windows=five)
        got = budget.decide(self.st, ["one", "two"], 0.95, now, economy_at=0.8)
        self.assertEqual((got["mode"], got["account"]), ("economy", "two"))
        got = budget.decide(self.st, ["one", "two"], 0.95, now, economy_at=0.8, renewable=("one",))
        self.assertEqual((got["mode"], got["account"]), ("economy", "two"), "a command's account too, until a fresh token")
        self.assertEqual(budget.decide(self.st, ["one"], 0.95, now, economy_at=0.8)["mode"], "normal", "tried by what waits")

    def test_the_failure_is_named_by_the_code_too(self):
        said = reducer.failure({"is_error": True, "text": "some words of a later version", "api_error_code": CODE})[0]
        self.assertEqual(said, reducer.failure({"is_error": True, "text": ENDED})[0])

    def test_a_process_on_no_pool_login_does_not_refuse_the_account(self):
        self.refused(account=None)
        self.assertIsNone(self.seen())
        self.assertNotIn("limit_cut", self.maps)


class OnTheGateway(Pool):
    def test_a_session_goes_on_in_the_same_process(self):
        self.ev("gateway.changed", None, on=True, ident="g1", **CORE)
        self.maps["gateway"] = "g1"
        self.refused()
        self.ev("account.switched", None, to="two", restart=True, seamless=True, blocked={"one": self.seen()["windows"]["auth"]["resets"]},
                **{"from": "one"}, **CORE)
        self.assertEqual((self.maps["account"], len(self.go_on())), ("two", 1))
        self.assertFalse([a for a in self.actions if a.get("do") in ("spawn", "release")])
        self.assertIsNone(self.seen("two"))


class NotTheAccount(Pool):
    """What stays as it was."""

    def test_other_failures_do_not_refuse_the_account(self):
        for text in ("API Error: 403 Request not allowed", "Failed to authenticate. API Error: 403 Request not allowed",
                     "API Error: 500 Internal server error", "API Error: Repeated 529 Overloaded errors",
                     "API Error: Can't reach the API server (ENOTFOUND)", "API Error: 429 Too many requests",
                     "Prompt is too long"):
            self.setUp()
            self.refused(text)
            self.assertIsNone(self.seen(), text)
            self.assertNotIn("limit_cut", self.maps, text)

    def test_a_limit_is_a_limit(self):
        for text in ("You've hit your 5-hour limit · resets 4:43am (UTC)", "You've hit your session limit · resets 3pm"):
            self.setUp()
            self.refused(text)
            self.assertIsNone(self.seen(), text)
            self.assertIn("limit_cut", self.maps, text)

    def test_the_words_in_an_answer_or_a_tools_output_are_not_a_refusal(self):
        mid = self.ask()
        self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.tool", "maps", tool="Bash", id="t1", input={"command": "cat log"}, output=ENDED)
        self.ev("turn.result", "maps", text=f"The log says: {ENDED} API Error: 403 Forbidden", turns=2)
        self.ev("turn.stopped", "maps")
        self.assertIsNone(self.seen())
        self.assertNotIn("limit_cut", self.maps)

    def test_without_a_pool_nothing_is_cut(self):
        self.ev("account.switched", None, to=None, restart=True, **{"from": "one"}, **CORE)
        self.maps["account"] = None
        self.refused()
        self.assertFalse(self.st["account"].get("seen"))
        self.assertNotIn("limit_cut", self.maps)


class A403WithNoPrefix(Pool):
    """Claude Code 2.1.355 dropped "Failed to authenticate" before a 403: the refusals known by it were lost."""

    def test_a_suspended_model_holds_the_account_until_the_named_time(self):
        for head in ("Failed to authenticate. API Error: 403", "API Error: 403"):
            self.setUp()
            self.refused(f'{head} model: "claude-sonnet-5-5" is suspended for this organization until 2027-01-06T14:34:03Z')
            self.assertEqual((self.seen()["type"], self.seen()["windows"]["suspended"]["resets"]), ("suspended", 1799246043), head)
            self.assertIn("limit_cut", self.maps, head)

    def test_the_other_refusals_of_the_account(self):
        for text in ("API Error: 403 Forbidden", "Failed to authenticate. API Error: 403 Forbidden",
                     "Failed to authenticate. API Error: 401 OAuth token has expired. Please obtain a new token",
                     "Failed to authenticate. API Error: 401 Invalid bearer token",
                     "Failed to authenticate: OAuth token revoked. Set CLAUDE_CODE_OAUTH_TOKEN to a new token from "
                     "`claude setup-token`, or unset it and run `claude auth login`."):
            self.setUp()
            self.refused(text)
            self.assertEqual(self.seen()["windows"]["auth"]["resets"], self.ts - 1 + reducer.AUTH_HOLD, text)
            self.assertNotIn("plan", self.seen(), text)


class TheHost(unittest.TestCase):
    def test_a_failed_result_carries_the_code_of_the_api(self):
        host = StreamHost(tempfile.mkdtemp(prefix="plan-"))
        for msg in ({"is_error": True, "result": ENDED, "api_error_code": CODE}, {"is_error": True, "result": ENDED},
                    {"is_error": False, "result": "done", "api_error_code": CODE},
                    {"is_error": True, "result": ENDED, "api_error_code": ["x"]}):
            host.inbox.put(("maps", {"type": "result", "num_turns": 1, **msg}))
        got = [f[2].get("api_error_code", "-") for f in host.poll() if f[0] == "turn.result"]
        self.assertEqual(got, [CODE, "-", "-", "-"])


if __name__ == "__main__":
    unittest.main()
