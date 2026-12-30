"""«Continue where you left off» on the page of a new hub, in Chrome (js/resume.js, js/resumecard.js): the row names the service,
the reading stands in the feed, the card has a face at every option and is answered by numbers, a matter that waits says for
whom. HUB_TEST_SHOTS=<folder> - the snapshots."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from core import resume
from tests import test_web
from tests.test_web_e2e import PageInChrome

SHOTS = os.environ.get("HUB_TEST_SHOTS")
FEED = "main .feed-inner"
DEALS = [{"do": "Check the fix for the tiles", "was": "the cause is found, the fix is not checked", "folder": "/x/maps", "label": "maps", "at": 1798286400},
         {"do": "Finish the letter to the customer", "was": "card payment works, the letter stops halfway", "folder": "/x/shop-site", "label": "shop-site", "at": 1798027200},
         {"do": "Finish checking the November invoices", "was": "stopped at invoice 12 of 31", "folder": "/x/invoices", "label": "invoices", "at": 1797681600}]
SAME = [DEALS[0], {**DEALS[0], "do": "Add search by postcode", "was": "agreed what to do, not started", "at": 1797940800}]
WIDE = "Array.from(document.querySelectorAll('main .feed-inner, main .feed-inner *')).filter((n) => !n.matches('.sk-shine') && n.getClientRects().length && (n.getBoundingClientRect().right > innerWidth + 1 || n.getBoundingClientRect().left < -1)).map((n) => n.className).join('|')"


class Signed(test_web.ReadySetup):
    """Signed in already: nothing of the setup is on the page."""


class Continue(PageInChrome):
    def setUp(self):
        super().setUp()
        self.web._setup = Signed()
        self.web.decide_wait = 0
        self.ev("core.started", pid=1, i18n=1, first_run=1, hub_batch=1, resume_on=1)
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/w", kind="hub", channel="core")
        self.ev("session.started", "hub", session_id="s-hub", source="startup")
        self.ev("resume.offered", None, service="claude", channel="core")

    def open(self, *steps, size=(1300, 900), look="core:clean", **local):
        return self.page({"size": list(size)}, {"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": look}), **local}},
                         {"go": f"http://127.0.0.1:{self.port}/#/"}, *steps)

    def shot(self, name):
        return [{"sleep": 700}, {"shot": os.path.join(SHOTS, name + ".png")}] if SHOTS else []

    @staticmethod
    def until(js, ms=8000):
        return {"until": js, "ms": ms}

    @staticmethod
    def text(css="main"):
        return {"eval": f"(document.querySelector({css!r}) || {{}}).innerText || ''"}

    def asked(self, kind):
        """The page's fact goes into the journal, as hubd writes it. -> its seq and data."""
        got = self.spooled_until(lambda ev: any(e["type"] == kind for e in ev), 8)
        e = [e for e in got if e["type"] == kind][-1]
        return self.j.append(kind, e.get("entity"), e["data"])["seq"], e["data"]

    def read(self, how="found", deals=DEALS, **more):
        """The press and the end of the reading, without the page."""
        self.run_ = self.j.append("resume.requested", None, {"service": "claude", "channel": "web", "owner": True})["seq"]
        self.ev("resume.read", None, run=self.run_, how=how, channel="core", **({"deals": deals} if how == "found" else {}), **more)

    def test_from_the_row_to_the_card(self):
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3"), self.text(), *self.shot("row"), {"mclick": ".first-task"})
        self.assertTrue(got[4]["until"])
        for words in ("Continue where you left off", "I will read your recent conversations in Claude Code on this computer. Your Claude goes through them"):
            self.assertIn(words, got[5]["eval"])
        self.assertNotIn("Suggest how to sort out Downloads", got[5]["eval"])
        run, data = self.asked("resume.requested")
        self.assertEqual((data["service"], data["owner"]), ("claude", True))
        got = self.page(self.until("!!document.querySelector('.first-who[data-st=read]')"), {"sleep": 700}, self.text(FEED), *self.shot("reading"),
                        {"eval": "[(document.querySelector('.first-who').__same = 1), document.querySelectorAll('.first-start').length]"})
        self.assertTrue(got[0]["until"])
        for words in ("Continue where you left off", "Reading recent conversations in Claude Code", "The last 14 days"):
            self.assertIn(words, got[2]["eval"])
        self.assertEqual(got[-1]["eval"], [1, 0])
        self.ev("session.recap", "hub", text="x", by="watch")   # another snapshot: the faces are the same nodes
        got = self.page({"sleep": 400}, {"eval": "document.querySelector('.first-who').__same"})
        self.assertEqual(got[1]["eval"], 1)
        self.ev("resume.read", None, run=run, how="found", deals=DEALS, channel="core")
        got = self.page(self.until("!!document.querySelector('.ask-card')"), {"sleep": 400}, self.text(FEED), *self.shot("card"),
                        {"eval": "[document.querySelectorAll('.first-who').length, document.querySelectorAll('.opt.deal .first-face').length, "
                                 "document.querySelector('.ask-card .btn.primary').disabled, [...document.querySelectorAll('.row.in')].length]"})
        self.assertTrue(got[0]["until"])
        for words in ("Hub waits for your answer", "What should we continue?", "Check the fix for the tiles", "maps, December 26: the cause is found, the fix is not checked"):
            self.assertIn(words, got[2]["eval"])
        self.assertEqual(got[-1]["eval"][:3], [0, 3, True])
        self.assertEqual(got[2]["eval"].count("Continue where you left off"), 1)   # the row of the page gave way to the core's

    def test_two_picked_with_words_go_by_their_numbers(self):
        self.read()
        got = self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 600}, {"mclick": ".opt.deal:nth-of-type(1)"},
                        {"eval": "document.querySelector('.ask-card .btn.primary').disabled"}, {"mclick": ".opt.deal:nth-of-type(3)"},
                        {"mclick": "textarea.other"}, {"typed": "only look, change nothing"}, *self.shot("picked"), {"mclick": ".ask-card .btn.primary"})
        self.assertFalse(got[7]["eval"])
        _, data = self.asked("permission.answered")
        [q] = data["answers"]
        self.assertEqual(data["picked"], {q: [0, 2]})
        self.assertTrue(data["answers"][q].endswith(" \u2014 only look, change nothing"))
        got = self.page(self.until("document.querySelectorAll('.first-who').length === 2"), {"sleep": 500}, self.text(FEED), *self.shot("two"))
        self.assertTrue(got[0]["until"])
        for words in ("maps", "invoices", "Checking if it is already done"):
            self.assertIn(words, got[2]["eval"])

    def test_nothing_picked_and_nothing_written_is_no_answer(self):
        self.read()
        got = self.open(self.until("!!document.querySelector('.ask-card')"), {"eval": "document.querySelector('.ask-card .btn.primary').disabled"}, {"sleep": 600},
                        {"mclick": "textarea.other"}, {"typed": "what is the second one about?"}, {"eval": "document.querySelector('.ask-card .btn.primary').disabled"},
                        {"mclick": ".ask-card .btn.primary"})
        self.assertEqual((got[5]["eval"], got[9]["eval"]), (True, False))
        self.assertNotIn("picked", self.asked("permission.answered")[1])

    def test_a_file_alone_is_an_answer(self):
        self.read()
        got = self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 600},
                        {"eval": "(() => { const d = new DataTransfer(); d.items.add(new File(['x'], 'notes.txt', {type: 'text/plain'})); "
                                 "document.querySelector('.ask-card fieldset').dispatchEvent(new DragEvent('drop', {dataTransfer: d, bubbles: true})); return 1; })()"},
                        self.until("!document.querySelector('.ask-card .btn.primary').disabled"))
        self.assertTrue(got[-1]["until"])

    def test_the_second_matter_of_one_folder_says_whom_it_waits_for(self):
        self.read(deals=SAME)
        ask = f"{resume.CARD}{self.run_}"
        q = "What should we continue? You can choose several."
        self.ev("permission.answered", "hub", request_id=ask, behavior="allow", answers={q: "x"}, picked={q: [0, 1]}, channel="web", owner=True)
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/x/maps", icon=resume.ICONS[0], task="t", said="Check the fix for the tiles", deliver=True,
                in_feed=True, resume_deal={"run": self.run_, "n": 0}, channel="web", owner=True)
        got = self.open(self.until("document.querySelectorAll('.first-who').length === 2"), {"sleep": 500}, self.text(FEED), *self.shot("same"),
                        {"eval": "document.querySelectorAll('.first-who')[1].dataset.st"})
        self.assertTrue(got[4]["until"])
        self.assertIn("Starts after the first one: both work in the folder maps", got[6]["eval"])
        self.assertIn("maps-2", got[6]["eval"])
        self.assertEqual(got[-1]["eval"], "queue")

    def test_nothing_found_and_not_read(self):
        self.read("none")
        got = self.open(self.until("document.querySelectorAll('.resume-tasks .first-task').length === 2"), self.text(FEED), *self.shot("none"),
                        {"eval": "!!document.querySelector('.first-start')"})
        self.assertTrue(got[4]["until"])
        for words in ("I found nothing unfinished in the last 14 days", "Show what takes up space", "Suggest how to sort out Downloads"):
            self.assertIn(words, got[5]["eval"])
        self.assertFalse(got[-1]["eval"])
        self.read("failed")
        got = self.page(self.until("document.querySelectorAll('.resume-tasks .first-task').length === 3"), self.text(FEED), *self.shot("failed"),
                        {"mclick": ".resume-tasks .first-task"})
        self.assertTrue(got[0]["until"])
        self.assertIn("I could not read the conversations. Try again", got[1]["eval"])
        self.assertEqual(self.asked("resume.requested")[1]["service"], "claude")

    def test_the_lost_folder_stands_above_the_card(self):
        self.read(gone=["/x/landing-old"])
        got = self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 300}, self.text(FEED), *self.shot("gone"))
        self.assertIn("I left out one more thing: its folder /x/landing-old is gone. Tell me if it moved.", got[6]["eval"].split("What should we continue?")[0])

    def test_the_other_service_has_its_own_name(self):
        self.ev("resume.offered", None, service="codex", channel="core")
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3"), self.text(), *self.shot("codex"))
        self.assertIn("I will read your recent conversations in Codex on this computer. Your ChatGPT goes through them", got[5]["eval"])

    def fits(self, looks, sizes, scales, tag=""):
        """The card in every one of them: nothing sticks out of the page to either side, an option is a target of 44 px."""
        bad = []
        self.read(gone=["/x/a-rather-long-name-of-a-folder-that-was-moved-somewhere-else"])
        for look in looks:
            for size in sizes:
                for scale in scales:
                    got = self.open(self.until("document.querySelectorAll('.opt.deal').length === 3"), {"sleep": 150}, {"eval": WIDE},
                                    {"eval": "Math.min(...[...document.querySelectorAll('.opt.deal')].map((n) => n.getBoundingClientRect().height))"},
                                    *self.shot(f"card-{look[5:]}-{size[0]}-{scale}{tag}"), size=size, look=look, **{"hub.textScale": scale})
                    if got[6]["eval"] or got[7]["eval"] < 44:
                        bad.append((look, size, scale, got[6]["eval"], got[7]["eval"]))
        self.assertEqual(bad, [])

    def test_nothing_sticks_out_at_any_width_in_any_look(self):
        self.fits(("core:clean-light", "core:clean-dark", "core:classic"), ((320, 640), (390, 844), (1300, 900)), ("1", "1.3333"))

    def test_nor_from_right_to_left(self):
        cfg = os.path.join(self.state, "hub-lang.json")
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": "ar"}, f)
        self.enterContext(mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}))
        self.hub_speaks("ar")
        self.fits(("core:clean-light", "core:classic"), ((320, 640), (1300, 900)), ("1",), "-ar")
        got = self.page({"eval": "[document.documentElement.dir, document.querySelector('.opt.deal .first-faces').getBoundingClientRect().x "
                                 "> document.querySelector('.opt.deal input').getBoundingClientRect().x]"})
        self.assertEqual(got[0]["eval"], ["rtl", True])


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(Continue(n) for n in Continue.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
