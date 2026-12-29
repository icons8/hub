"""What went wrong, in plain words, in the hub's feed of a new hub (js/trouble.js): before the sign-in the words stand in the
sign-in block beside whoever waits; an account that was not let in brings the block back beside the helper it stopped, and
the next sign-in lets it go on; a limit and a network that is down say that it goes on by itself."""
import tests  # noqa: F401 — hide the machine's settings
import time
import unittest

from tests import test_first_screen_e2e as F
from tests.test_web_e2e import READY

WHO = ".first-who"
SAID = f"(() => {{ const n = document.querySelector('{WHO}'); return n && [n.innerText, [...n.querySelectorAll('.first-acts button, .first-acts a')].map((b) => b.textContent)]; }})()"
PLAN = "Claude Code can't use your Claude subscription, usually because your plan has ended"


class Setup(F.Setup):
    waits, step = {}, {}

    def status(self, local=False, full=True, working=False):
        out = super().status(local, full, working)
        for i in out["items"]:
            i.update(self.step.get(i["id"], {}))
        return {**out, "waits": self.waits}


@unittest.skipUnless(READY, "Google Chrome and node are needed")
class Trouble(F.First):
    def setUp(self):
        super().setUp()
        self.setup = self.web._setup = Setup()

    def given(self):
        """The ready task pressed before the sign-in: its helper stands in the hub's feed."""
        self.ev("session.requested", "disk", session_id="s-disk", cwd="/w", icon="🕵", task=F.TASK, deliver=True, in_feed=True, words=True, **F.OWNER)

    def went(self, text):
        """It came up, and its turn ended on this error."""
        self.given()
        mid = f"m{self.j.seq}"
        self.ev("core.login_missing", None, missing=False)
        self.ev("session.started", "disk", session_id="s-disk")
        self.ev("turn.started", "disk", marker=mid, prompt_head=F.TASK)
        self.ev("turn.result", "disk", text=text, is_error=True, turns=0)
        self.ev("turn.stopped", "disk")

    def said(self, words, **kw):
        got = self.open(self.until(f"(document.querySelector('{WHO}')?.innerText || '').includes({words!r})"), {"eval": SAID}, *self.shot(self.id().split(".")[-1]), **kw)
        self.assertTrue(got[4]["until"], self.open({"sleep": 1500}, self.text())[-1])
        return got[5]["eval"]

    def test_no_network_before_the_sign_in(self):
        self.setup.step, self.setup.waits = {"claude": {"state": "failed", "version": None, "job": {"state": "failed", "why": "network"}}}, {"claude": 1}
        self.given()
        text, acts = self.said("No internet. I download Claude myself once it is back.")
        self.assertIn("Your task is saved.", text)
        self.assertEqual(acts, [])

    def test_no_room_on_the_disk(self):
        self.setup.step = {"claude": {"state": "failed", "version": None, "job": {"state": "failed", "why": "disk", "need": 1.2e9, "started": 5, "text": "Not enough disk space"}}}
        self.given()
        text, acts = self.said("Claude did not install: not enough disk space, 1.2 GB is needed.")
        self.assertEqual(acts, ["Try again", "Sign in to ChatGPT"])

    def test_a_code_that_did_not_pass(self):
        self.setup.step = {"claude": {"state": "ok", "job": None}, "login": {"state": "failed", "job": {"state": "failed", "why": "code"}}}
        self.given()
        text, acts = self.said("The sign-in code ran out or did not pass. Get a new one.")
        self.assertEqual(acts, ["New code", "Sign in to ChatGPT"])

    def test_an_account_that_was_not_let_in(self):
        self.setup.step = {"claude": {"state": "ok", "job": None}, "login": {"state": "todo", "account": {}, "job": None}}
        self.went(PLAN)
        text, acts = self.said("Claude did not let this account in.")
        self.assertIn("Your task is saved.", text)
        self.assertEqual(acts, ["Another Claude account", "Sign in to ChatGPT"])
        self.assertNotIn("subscription", text)

    def test_the_hubs_own_turn_that_was_refused_has_the_ways_to_sign_in(self):
        # words of the person's own went to the hub; the first run is not over, so the band over the page is silent
        self.setup.step = {"claude": {"state": "ok", "job": None}, "login": {"state": "todo", "account": {}, "job": None}}
        self.ev("core.login_missing", None, missing=False)
        self.ev("session.started", "hub", session_id="s-hub")
        self.ev("message.received", None, to="hub", text="sort out Downloads", **F.OWNER)
        self.ev("turn.started", "hub", marker=f"m{self.j.seq}", prompt_head="sort out Downloads")
        self.ev("session.said", "hub", text=PLAN)
        self.ev("turn.result", "hub", text=PLAN, is_error=True, turns=0)
        self.ev("turn.stopped", "hub")
        text, acts = self.said("Claude did not let this account in.")
        self.assertEqual(acts, ["Another Claude account", "Sign in to ChatGPT"])
        feed = self.open(self.until("!!document.querySelector('.first-who')"), self.text(F.FEED))[-1]["eval"]
        self.assertEqual((feed.count("did not let this account in"), "subscription" in feed), (1, False), feed)

    def test_a_limit_says_until_when(self):
        self.setup.at = "ready"
        self.j.append("account.limits", None, {"status": "rejected", "type": "five_hour", "windows": {"five_hour": {"used": 1, "resets": int(time.time()) + 3600}}})
        self.went("You've hit your session limit")
        text, acts = self.said("The Claude limit is used up until")
        self.assertIn("Then I continue by myself.", text)
        self.assertEqual(acts, [])

    def test_a_turn_the_network_cut(self):
        self.setup.at = "ready"
        self.went("API Error: Can't reach the API server (ENOTFOUND)")
        text, _ = self.said("No connection to Claude. I continue by myself once it is back.")


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(Trouble(n) for n in vars(Trouble) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
