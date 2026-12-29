"""The feed of a new hub in Chrome: the core's order to greet and a handover before sleep are not drawn in "Brief" nor in
"Detailed", and the reply above them stays; no request for a review after a greeting nobody asked for."""
import tests  # noqa: F401
import unittest

from tests.test_web_e2e import PageInChrome

OWNER = {"channel": "web", "owner": True}
GREETING, READY = "Hi, I am your hub", "The page about maps is ready"
FEED = "[...document.querySelectorAll('main .feed .row')].map((r) => r.textContent).join('|')"


class FirstRun(PageInChrome):
    def hub(self):
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/w", kind="hub", **OWNER)
        self.ev("session.started", "hub", session_id="s-hub")
        self.ev("owner.came", None, lang="en", **OWNER)
        order = self.put("owner.invited", None, lang="en", channel="core")
        self.turn("hub", GREETING, f"m{order['seq']}")

    def put(self, type, entity, **data):
        return self.j.append(type, entity, data)

    def turn(self, name, text, marker=None):
        self.ev("turn.started", name, marker=marker)
        self.ev("turn.tool", name, id=f"t-{name}-{text[:4]}", name="Bash", input={"command": "hub schedule list"})
        self.ev("session.said", name, text=text)
        self.ev("turn.result", name, text=text)
        self.ev("turn.stopped", name)

    def both(self, name, wait):
        out = []
        for feed in ("compact", "full"):
            got = self.page({"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}", "feed": feed}, {"wait": wait}, {"eval": FEED})
            out.append(got[-1]["eval"])
        return out

    def test_the_greeting_comes_without_the_order_and_asks_for_no_review(self):
        self.hub()
        for rows in self.both("hub", GREETING):
            self.assertIn(GREETING, rows)
            self.assertNotIn("started for the first time", rows)
        self.assertFalse(self.page({"eval": "!!document.getElementById('star-card')"})[0]["eval"])
        asked = self.put("message.received", None, text="Which sessions work now?", to="hub", **OWNER)
        self.turn("hub", "None yet", f"m{asked['seq']}")
        self.assertTrue(self.page({"until": "!!document.getElementById('star-card')", "ms": 8000})[0]["until"])

    def test_a_handover_leaves_the_result_the_last_words(self):
        self.hub()
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w", **OWNER)
        self.ev("session.started", "maps", session_id="s-maps")
        asked = self.put("message.received", None, text="Make the page", to="maps", **OWNER)
        self.turn("maps", READY, f"m{asked['seq']}")
        close = self.put("session.close_requested", "maps", channel="session", sender="hub")
        self.turn("maps", "HANDOFF-DONE\nDone: all\nHanded over: nobody", f"m{close['seq']}")
        self.turn("hub", "\u2014", f"m{self.journal_seq('HANDOFF')}")   # the hub has nothing to add: its reply above stays
        for rows in self.both("maps", READY):
            self.assertIn(READY, rows)
            self.assertNotIn("Handed over", rows)
            self.assertNotIn("HANDOFF", rows)
        for rows in self.both("hub", GREETING):
            self.assertIn(GREETING, rows)
            self.assertNotIn("HANDOFF", rows)

    def journal_seq(self, mark):
        from core import journal
        return next(e["seq"] for e in reversed(list(journal.read(self.j.path))) if e["type"] == "turn.result" and mark in str(e["data"].get("text")))


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(FirstRun(n) for n in FirstRun.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
