"""A card put back (core/cardback.py) on the open page: it is in the chat and in the list again, in place."""
import unittest

import tests  # noqa: F401 — hide the machine's settings
from tests.test_web_e2e import PageInChrome  # noqa: F401 — a page module: tools/test.py knows one by this import
from tests.fakes.steadyhub import CLASSIC, CLEAN, SteadyHub

Q = "Launch the tiles tonight?"
WORDS = "tell me point by point what is done"
CARD = "[...document.querySelectorAll('.ask-card')].some((c) => c.textContent.includes(%r))" % Q
LINE = "[...document.querySelectorAll('.feed .row.me')].find((r) => r.textContent.includes(%r))" % WORDS
WAITS = "!!document.querySelector('aside .blocked .tag')"   # its row under "Waiting for you"
ROWS = "[...document.querySelectorAll('.feed .row, aside li, main > .head, .dock textarea')]"


class OnThePage(SteadyHub):
    def seen(self, look, size=(1300, 900)):
        self.session("maps")
        self.session("docs")
        for i in range(4):
            self.ev("session.said", "maps", text=f"Noted: the bay {i} is on the map.")
        self.ev("permission.requested", "maps", request_id="r1", tool="AskUserQuestion", interactive=True, input={
            "questions": [{"question": Q, "header": "Tiles", "options": [{"label": "Launch"}, {"label": "Wait"}]}]})
        self.settle()
        qid = self.snap()["sessions"]["maps"]["asks"][0]["id"]
        self.page({"size": list(size)}, {"local": {"hub.theme": '{"id": "%s"}' % look}}, {"go": "about:blank"},
                  {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None},
                  {"until": f"{CARD} && {WAITS} && document.title.startsWith('(1)')", "ms": 20000})   # one waits for the owner
        self.ev("message.received", None, to="maps", text=WORDS, channel="web", owner=True)
        mid = next(m["id"] for m in self.snap()["messages"].values() if m.get("answers_question") == qid)
        self.ev("turn.started", "maps", marker=mid, prompt_head=WORDS)
        got = self.page({"until": f"!({CARD}) && !{WAITS} && !!{LINE} && !document.title.startsWith('(')", "ms": 15000}, {"sleep": 700},
                        {"eval": f"{LINE}.textContent"}, {"eval": f"{ROWS}.forEach((n) => {{ n.__was = 1; }}), {ROWS}.length"})
        self.assertIs(got[0]["until"], True)   # the words closed it
        was = got[2]["eval"]
        self.assertGreater(got[3]["eval"], 5)
        self.ev("question.reopened", "maps", id=qid, channel="session", sender="maps")
        got = self.page({"until": f"{CARD} && {WAITS} && document.title.startsWith('(1)')", "ms": 15000}, {"sleep": 700},
                        {"eval": f"{LINE}.textContent"},
                        {"eval": f"{ROWS}.filter((n) => !n.__was).map((n) => n.className + ': ' + n.textContent.slice(0, 80))"},
                        {"eval": "document.querySelectorAll('.ask-card').length"})
        self.assertIs(got[0]["until"], True)
        return was, got[2]["eval"], got[3]["eval"], got[4]["eval"]

    def holds(self, *look):
        was, now, anew, cards = self.seen(*look)
        self.assertEqual(cards, 1)
        self.assertIn(WORDS, now)
        self.assertNotEqual(was, now)   # it was "Answer to the question: ..."
        self.assertEqual([x for x in anew if WORDS not in x], [])   # nothing but the row of these words is drawn anew

    def test_clean(self):
        self.holds(CLEAN)

    def test_classic_on_a_phone(self):
        self.holds(CLASSIC, (390, 844))


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(OnThePage(n) for n in OnThePage.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
