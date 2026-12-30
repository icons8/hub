"""What the first run of a new hub looks like while it moves, in Chrome (js/first.js, firstmove.js, firstcard.js): no band about
a sign-in that is there, the card seen whole on a phone, the screen that fades in its own size, a low window, a reply with its
face from the first frame. HUB_TEST_SHOTS=<folder> - the snapshots."""
import tests  # noqa: F401 - keep the machine's settings out
import itertools
import json
import os
import threading
import unittest
from unittest import mock

from core import i18n
from tests import test_first_screen_e2e as F
from tests import test_resume_e2e as R
from tests import waiting

RECTS = "[...%s.querySelectorAll('h1, .first-sub, .first-do, .first-sign p, .first-sign .btn')].map((n) => { const r = n.getBoundingClientRect(); return [r.x, r.y, r.width, r.height].map(Math.round); })"
# every frame from now on: what `js` gives, kept in window.__seen without repeats
FRAMES = "(() => { window.__seen = []; const see = () => { const v = JSON.stringify(%s); if (window.__seen.at(-1) !== v) window.__seen.push(v); requestAnimationFrame(see); }; see(); return 1; })()"
SEEN = {"eval": "window.__seen.map((x) => JSON.parse(x))"}


class Sign(F.First):
    def helper(self):
        self.open(self.until("document.querySelectorAll('.first-task').length === 3"), {"mclick": ".first-task"})
        ((ev, _),) = self.core("session.requested")
        return f"m{ev}"

    def test_no_band_about_a_sign_in_that_is_there(self):
        self.setup.at = "login"
        marker = self.helper()
        asked, real = [], self.setup.status
        self.setup.status = lambda **kw: asked.append(1) or real(**kw)   # its own answer is old: it still says "sign in"
        self.page(self.until("!!document.querySelector('.first-who .first-sign')"), {"eval": FRAMES % "[document.querySelector('.setupbar').hidden, !!document.querySelector('main .first-sign')]"})
        before = len(asked)
        self.ev("core.login_missing", None, missing=False)
        self.turn("disk", "", marker)
        got = self.page(self.until("document.querySelector('.first-who')?.dataset.st === 'work' && !document.querySelector('main .first-sign')"), {"sleep": 700}, SEEN)
        self.assertTrue(got[0]["until"])
        self.assertEqual([x for x in got[2]["eval"] if not x[0]], [], "[the band is hidden, the sign-in is in the feed]")
        self.assertGreater(len(asked), before, "asked again at once, not in the page's round")

    def test_an_old_program_is_said_all_the_same(self):
        real = self.setup.status
        self.setup.status = lambda **kw: {**real(**kw), "items": [{"id": "claude", "state": "todo", "manager": "npm", "version": "2.0.1", "need": "2.1.309", "job": None}]}
        self.ev("core.login_missing", None, missing=False)
        self.ev("session.started", "hub", session_id="s-hub", source="startup")
        got = self.open({"eval": "location.hash = '#/settings'; 1"}, self.until("document.querySelector('.setupbar').dataset.kind === 'claude_upgrade' && !document.querySelector('.setupbar').hidden"))
        self.assertTrue(got[5]["until"])

    def test_a_sign_in_that_is_lost_is_said(self):
        self.setup.at = "login"
        marker = self.helper()
        self.ev("core.login_missing", None, missing=False)
        self.turn("disk", "", marker)
        self.ev("turn.result", "disk", text="Failed to authenticate. API Error: 401 Invalid authentication credentials", is_error=True)
        self.ev("turn.stopped", "disk")
        got = self.page({"eval": "location.hash = '#/settings'; 1"}, self.until("!document.querySelector('.setupbar').hidden"))
        self.assertTrue(got[1]["until"])

    def test_the_screen_fades_in_its_own_size(self):
        got = self.open(self.until("document.querySelectorAll('.first-task').length === 3 && !!document.querySelector('.first-load')"), {"sleep": 600},
                        {"eval": "window.__was = " + RECTS % "document.querySelector('.first-start')"},
                        {"eval": "new MutationObserver(() => { const g = document.querySelector('.first-ghost'); if (g && !window.__now) window.__now = "
                                 + RECTS % "g" + "; }).observe(document.body, { childList: true }), 1"}, {"mclick": ".first-task"})
        self.core("session.requested")
        got = self.page(self.until("!!window.__now"), {"eval": "[window.__was, window.__now]"})
        self.assertTrue(got[0]["until"])
        self.assertEqual(*got[1]["eval"])

    def speaks(self, lang):
        with self.web.tail.reading:
            return i18n.current() == lang and self.web.tail.ready

    def test_a_low_window_shows_the_whole_screen(self):
        fits = "(() => { const n = document.querySelector('main .feed-inner'), b = document.querySelector('.first-load').getBoundingClientRect(), f = n.getBoundingClientRect(); return [n.scrollHeight - n.clientHeight, b.bottom <= f.bottom]; })()"
        cfg = os.path.join(self.state, "hub-lang.json")
        self.enterContext(mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}))
        for look, lang in itertools.product(("core:clean", "core:classic"), ("en", "ru", "de")):
            with open(cfg, "w", encoding="utf-8") as f:
                json.dump({"update": {"enabled": False}, "language": lang}, f)
            # the reader looks at the language every 2 s and reads the journal anew: "Loading" for a moment, not amid the measures
            self.assertTrue(waiting.until(lambda: self.speaks(lang)), lang)
            heights = (648, 690, 691, 701, 735, 736, 761)
            steps = [x for h in heights for x in ({"size": [1040, h]}, {"sleep": 200}, {"eval": fits})]
            got = self.open(self.until("!!document.querySelector('.first-load')"), {"sleep": 500}, *steps, size=(1040, 900), look=look)
            with self.subTest(look=look, lang=lang):
                self.assertEqual({h: x["eval"] for h, x in zip(heights, [g for g in got if "eval" in g])}, {h: [0, True] for h in heights})

    def test_a_reply_has_its_face_from_the_first_frame(self):
        self.setup.at = "ready"
        marker = self.helper()
        self.ev("core.login_missing", None, missing=False)
        self.turn("disk", "", marker)
        self.page(self.until("document.querySelector('.first-who')?.dataset.st === 'work'"), {"eval": FRAMES %
                  "[...document.querySelectorAll('main .byline')].map((b) => { const n = b.querySelector('.av'); return n.dataset.cleanAv || n.style.backgroundImage; })"})
        self.answer("disk", "Photos take 124 GB")
        got = self.page(self.until("!!document.querySelector('main .byline')"), {"sleep": 700}, SEEN)
        self.assertEqual(got[2]["eval"], [[], ["/static/clean/a/clay-powder-headlamp.png"]], "never a frame with the emoji alone")


PHONE = {"size": [390, 844]}   # every call of the page: the size holds within one
PLACE = """(() => { const c = document.querySelector('.ask-card').getBoundingClientRect(), f = document.querySelector('main .feed'), v = f.getBoundingClientRect(), b = [...document.querySelectorAll('.ask-card .btns .btn')].at(-1).getBoundingClientRect();
  const s = document.querySelector('.dock .strip-host')?.getBoundingClientRect(), low = Math.min(v.bottom, s?.height ? s.top : v.bottom);
  return { top: Math.round(c.top - v.top), over: Math.round(b.bottom - low), at: Math.round(f.scrollTop), max: f.scrollHeight - f.clientHeight }; })()"""


class Card(R.Continue):
    LONG = [{**d, "was": d["was"] + ", and nobody has looked at it since"} for d in R.DEALS]

    def test_the_card_is_seen_whole_on_a_phone(self):
        self.open(self.until("document.querySelectorAll('.first-task').length === 3"), {"mclick": ".first-task"}, size=PHONE["size"])
        run, _ = self.asked("resume.requested")
        # both come while the window is a phone's: between two calls of the page it is wide again
        soon = [threading.Timer(1, lambda: self.ev("resume.read", None, run=run, how="found", deals=self.LONG, channel="core")),
                threading.Timer(3, lambda: self.ev("session.recap", "hub", text="x", by="watch"))]   # one more snapshot
        for x in soon:
            x.start()
        got = self.page(PHONE, self.until("!!document.querySelector('.ask-card')"), {"sleep": 700}, {"eval": PLACE}, {"sleep": 2000}, {"eval": PLACE}, *self.shot("phone-card"))
        for x in soon:
            x.join()
        at = got[3]["eval"]
        self.assertGreater(at["max"], 0, "the case itself: the card does not fit under the person's words")
        self.assertTrue(0 <= at["top"] <= 24 and at["over"] <= 0, at)
        self.assertEqual(got[5]["eval"], at, "it stays there")

    def test_the_first_screen_does_not_come_back_before_the_cards_row(self):
        """The snapshot has the card a moment before the feed has the person's words (one time in ten): the first screen
        stood over the card then, and the feed went back to its top."""
        self.read(deals=self.LONG)
        got = self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 700},
                        {"eval": "import(performance.getEntriesByType('resource').map((r) => r.name).find((n) => n.endsWith('/js/state.js'))).then(({ S, render }) => {"
                                 " S.snap = { ...S.snap, timelines: { ...S.snap.timelines, hub: [] } }; render();"
                                 " window.__bare = [document.querySelectorAll('.first-start').length, document.querySelectorAll('.row.mine').length, document.querySelectorAll('.ask-card').length]; }), 1"},
                        self.until("!!window.__bare"), {"eval": "window.__bare"})
        self.assertEqual(got[-1]["eval"], [0, 1, 1], "[the first screen, the person's words, the card]")

    def test_another_open_card_above_does_not_take_its_place(self):
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w", executor=True, raised_by="hub", channel="core", owner=False)
        self.ev("session.started", "maps", session_id="s-maps", source="startup")
        self.ev("permission.requested", "hub", request_id="r1", tool="AskUserQuestion", interactive=True, input={"questions": [
            {"question": "Which map goes first?", "options": [{"label": w} for w in ("The city", "The region", "The country")]}]})
        self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 500}, size=PHONE["size"])
        soon = threading.Timer(1, lambda: self.read(deals=self.LONG))
        soon.start()
        got = self.page(PHONE, self.until("!!document.querySelector('.ask-card.by-number')"), {"sleep": 900}, {"eval": PLACE.replace(".ask-card", ".ask-card.by-number")}, *self.shot("phone-two-cards"))
        soon.join()
        self.assertTrue(0 <= got[3]["eval"]["top"] <= 24 or got[3]["eval"]["at"] == got[3]["eval"]["max"], got[3]["eval"])

    def test_a_card_does_not_move_the_feed_under_a_person_who_scrolled(self):
        self.ev("message.received", None, to="hub", text="one\n\n" * 60, channel="web", owner=True)
        self.open(self.until("!!document.querySelector('main .row')"), {"sleep": 500}, {"wheel": -700}, {"sleep": 400}, size=PHONE["size"])
        soon = threading.Timer(1, lambda: self.read(deals=self.LONG))
        soon.start()
        got = self.page(PHONE, {"sleep": 300}, {"eval": "document.querySelector('main .feed').scrollTop"}, self.until("!!document.querySelector('.ask-card')"), {"sleep": 700}, {"eval": "document.querySelector('main .feed').scrollTop"})
        soon.join()
        self.assertEqual(got[5]["eval"], got[2]["eval"])

    def test_an_answer_says_what_was_chosen_and_the_rest_in_its_hint(self):
        self.read()
        self.open(self.until("!!document.querySelector('.ask-card')"), {"sleep": 600}, {"mclick": ".opt.deal:nth-of-type(1)"}, {"mclick": ".opt.deal:nth-of-type(2)"},
                  {"eval": FRAMES % "document.querySelector('.sent-line')?.textContent || ''"}, {"mclick": ".ask-card .btn.primary"}, {"sleep": 1500})
        self.asked("permission.answered")
        got = self.page(self.until("document.querySelectorAll('.first-who').length === 2"), {"sleep": 500}, SEEN, *self.shot("two"),
                        {"eval": "(() => { const n = document.querySelector('.row.answer .own-text'); return [n.textContent, n.title]; })()"},
                        {"eval": "(() => { const [a, b] = [...document.querySelectorAll('.first-who')].map((n) => n.getBoundingClientRect()); return b.top - a.top; })()"})
        self.assertEqual([x for x in got[2]["eval"] if x], ["Sending the answer\u2026"])
        said, hint = got[-2]["eval"]
        self.assertEqual(said, "Answer: Check the fix for the tiles, Finish the letter to the customer")
        self.assertRegex(hint, r"^Answer: .* \(page, .*\)$")
        self.assertEqual(round(got[-1]["eval"]), 88)


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(c(n) for c in (Sign, Card) for n in c.__dict__ if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
