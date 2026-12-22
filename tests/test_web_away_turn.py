"""The feed in "Brief" after the hub's quiet turn on an away card: its line is no reply, and a turn that follows with no
message of its own (a background job ended) neither turns that line into one nor loses its own reply."""
import tests  # noqa: F401
import unittest

from core import journal, views
from tests.test_web_e2e import PageInChrome

OWNER = {"channel": "web", "owner": True}
ASK = {"questions": [{"question": "Which file name?", "options": [{"label": "tiles.toml"}, {"label": "tiles_config.toml"}]}]}
LEFT = "I leave the card to you."
BUILD = "The nightly build finished green."


class AwayTurnThenABackgroundTurn(PageInChrome):
    def test_the_quiet_line_stays_in_the_steps_and_the_next_turn_keeps_its_reply(self):
        for name, kind in (("hub", "hub"), ("maps", None)):
            self.ev("session.requested", name, session_id="s-" + name, cwd="/w", kind=kind, **OWNER)
            self.ev("session.started", name, session_id="s-" + name)
        self.ev("owner.away", None, **OWNER)
        self.ev("turn.started", "maps", marker=None)
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", input=ASK, interactive=True)
        self.ev("turn.result", "maps", text="left it for the owner")
        self.ev("turn.stopped", "maps")
        marker = self.away_message()
        self.ev("turn.started", "hub", marker=marker)
        self.ev("session.said", "hub", text=LEFT + "\n\u2014")
        self.ev("turn.result", "hub", text=LEFT + "\n\u2014")
        self.ev("turn.stopped", "hub")
        self.ev("turn.started", "hub", marker=None, prompt_head="<task-notification>")
        self.ev("session.said", "hub", text=BUILD)
        self.ev("turn.result", "hub", text=BUILD)
        self.ev("turn.stopped", "hub")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/hub", "feed": "compact"}, {"wait": BUILD},
                        {"eval": "[...document.querySelectorAll('main .feed .row')]"
                                 ".filter((r) => !r.closest('.steps')).map((r) => r.textContent)"})
        replies = got[-1]["eval"]
        self.assertTrue(any(BUILD in r for r in replies), replies)
        self.assertFalse(any(LEFT in r for r in replies), replies)

    def away_message(self):
        """The id of the core's message to the hub about the card left while the owner is away."""
        reader = views.Reader()
        for ev in journal.read(self.j.path):
            reader.feed(ev)
        (msg,) = [m for m in reader.state["messages"].values() if m["session"] == "hub" and m.get("away_card")]
        return msg["id"]


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(AwayTurnThenABackgroundTurn(n) for n in AwayTurnThenABackgroundTurn.__dict__ if n.startswith("test_"))
