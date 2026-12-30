"""Voice control before it listens, in Chrome (the design of 2026-12-29; modules/web/bundled/dive/start.js): the model that
hears is not on the hub - the plate offers it, a press downloads it, the line counts in its place, and the microphone is
asked for by one more press. The hub's answers about the model are the test's (GET, POST /api/dive/model)."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.fakes import cut

SHOTS = os.environ.get("HUB_TEST_SHOTS")
MB = 1_000_000
# the plate with ears that give the microphone as the test says (window.mic: "" - given), and a hub whose word about the
# model is window.states, one a look, the last one for good; what was asked of it - window.posts
UP = [{"until": "document.querySelectorAll('#list li[data-s]').length > 1", "ms": 8000},
      {"until": "!!document.querySelector('.live-nav')", "ms": 8000},
      {"eval": """import('/ext/dive/main.js').then((m) => { window.posts = []; window.states = []; window.can = { ok: true, v: 6, head: 'sonnet' }; window.mic = '';
        const real = window.fetch, as = (x) => Promise.resolve(new Response(JSON.stringify(x)));
        window.fetch = (u, o) => { u = String(u);
          if (u === '/api/dive') return as(window.can);
          if (u !== '/api/dive/model') return real(u, o);
          if (o?.method === 'POST') posts.push(Object.keys(JSON.parse(o.body))[0]);
          return as(states.length > 1 ? states.shift() : states[0]); };
        window.D = m.createDive(m.dive.hub, { ears: (on) => ({ start: async () => { if (!window.mic) on.granted(); return window.mic; }, hear() {}, stop() {}, log() {}, patience: () => 35000,
          device: () => 'Desk Microphone', ask: async () => ({}), drop() {}, read: async () => ({ data: { ok: false, why: 'none' } }) }) });
        return !!D; })"""},
      {"until": "!!window.D", "ms": 5000}]
NOTE = "document.querySelector('.dive-note')"
LINE = "document.querySelector('.dive-first').textContent"
WORD = "(document.querySelector('.dive-note .dive-press')?.textContent || '')"
# the look of a step: the sign, the line, its press, the plate holds its place, the cross only closes
STEP = f"[document.querySelector('.dive-sign').dataset.sign, {LINE}, {WORD}, {NOTE}.hasAttribute('data-small'), document.documentElement.classList.contains('dive-up'), document.querySelector('.dive-off').title]"
PRESS = D.js("document.querySelector('.dive-note .dive-press').dispatchEvent(new MouseEvent('click', { bubbles: true, detail: 1 }))")   # a finger: `detail` is 1


def offer(size=764 * MB):
    return D.js(f"(states = [{{ state: 'offer', size: {size} }}], D.know({{ ok: false, why: 'model', model: states[0] }}), D.begin())")


def word(text, ms=6000):
    return {"until": f"{WORD} === {json.dumps(text)}", "ms": ms}


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Start(D.Dive):
    def at(self, name="design"):
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"}, *UP]

    def test_the_model_is_offered_downloaded_by_a_press_and_the_microphone_is_one_more_press(self):
        shot = lambda name: [{"shot": os.path.join(SHOTS, f"start-{name}.png")}] if SHOTS else []  # noqa: E731
        got = self.evals(
            offer(), word("Download"), {"eval": STEP}, *shot("offer"),
            # the download: drawn at once by the press; then the numbers change in the same node, under the same word
            D.js("states = [{ state: 'running' }, { state: 'running', done: 296e6, total: 764e6 }, { state: 'running', done: 500e6, total: 764e6 }]"),
            {"sleep": 600}, PRESS, {"eval": f"[{LINE}, {WORD}, posts.join()]"},
            {"until": f"{LINE}.includes('296')", "ms": 6000}, D.js("window.text = document.querySelector('.dive-first').firstChild, window.btn = document.querySelector('.dive-note .dive-press'), btn.focus()"),
            *shot("load"),
            {"until": f"{LINE}.includes('500')", "ms": 6000},
            {"eval": f"[{LINE}, document.querySelector('.dive-first').firstChild === text, document.querySelector('.dive-note .dive-press') === btn, document.activeElement === btn, D.on]"},
            # all is here and is checked; then the model is there - and nothing listens yet
            D.js("states = [{ state: 'running', done: 764e6, total: 764e6, phase: 'check' }, { state: 'running', done: 764e6, total: 764e6, phase: 'check' }, { state: 'ready' }]"),
            {"until": f"{LINE} === 'Checking the model'", "ms": 6000}, {"eval": f"[{WORD}, document.activeElement === document.querySelector('.dive-note .dive-press')]"},
            word("Turn on the microphone"), {"eval": f"[{STEP}, D.on, document.querySelector('.dive [role=status]').textContent]"}, *shot("done"),
            {"sleep": 600}, PRESS, D.mode("listening"),
            {"eval": f"[D.on, document.querySelector('.dive-sign').dataset.sign, {NOTE}.hasAttribute('data-on'), document.documentElement.classList.contains('dive-up'), document.querySelector('.dive-off').title]"})
        self.assertEqual(got[0], ["mute", "The hub will download a speech model, 764 MB", "Download", True, True, "Close"])
        self.assertEqual(got[1], ["Downloading the model", "Cancel", "get"])
        self.assertEqual(got[2], ["Downloading 500 of 764 MB", True, True, True, False])   # nothing was drawn anew: the focus and the press are where they were
        self.assertEqual(got[3], ["Cancel", True])   # the focus stays on the word that came in place of the one before
        self.assertEqual(got[4], [["mute", "Model downloaded", "Turn on the microphone", True, True, "Close"], False, "Model downloaded"])
        self.assertEqual(got[5], [True, "wave", False, True, "Turn the voice off and close"])

    def test_a_failure_is_told_in_words_with_its_press_and_a_cancel_brings_the_offer_back(self):
        shot = lambda name: [{"shot": os.path.join(SHOTS, f"start-{name}.png")}] if SHOTS else []  # noqa: E731
        got = self.evals(
            offer(), word("Download"), D.js("states = [{ state: 'running', done: 100e6, total: 764e6 }, { state: 'failed', why: 'space', need: 840e6 }]"), {"sleep": 600}, PRESS,
            word("Try again"), {"eval": STEP}, *shot("failed"),
            D.js("states = [{ state: 'running', done: 1e6, total: 764e6 }, { state: 'failed', why: 'network' }]"), {"sleep": 600}, PRESS,
            {"until": f"{LINE}.includes('no connection')", "ms": 6000}, {"eval": f"[{LINE}, {WORD}]"},
            # "Cancel": said until the hub has heard it, then the offer again; the plate's cross closes the plate, not the download
            D.js("states = [{ state: 'running', done: 5e6, total: 764e6 }]"), {"sleep": 600}, PRESS, {"until": f"{LINE}.includes('Downloading 5')", "ms": 6000},
            D.js("states = [{ state: 'running', done: 6e6, total: 764e6, stopping: true }, { state: 'offer', size: 764e6 }]"), {"sleep": 600}, PRESS,
            {"eval": f"[{LINE}, {WORD}, posts.join()]"}, word("Download"),
            D.js("states = [{ state: 'running', done: 7e6, total: 764e6 }]"), {"sleep": 600}, PRESS, {"until": f"{LINE}.includes('Downloading 7')", "ms": 6000},
            D.js("document.querySelector('.dive-off').click()"), {"sleep": 300},
            {"eval": "[!!document.querySelector('.dive'), document.documentElement.classList.contains('dive-up'), posts.join(), D.on]"},
            # a machine the hub has no model for: said in words, nothing to press
            D.js("(states = [{ state: 'cannot', why: 'platform' }], D.know({ ok: false, why: 'model', model: states[0] }), D.begin())"),
            {"until": f"{LINE}.includes('no model')", "ms": 6000}, {"eval": f"[{LINE}, {WORD}]"})
        self.assertEqual(got[0], ["mute", "Not enough space on the hub, 0.9 GB needed", "Try again", True, True, "Close"])
        self.assertEqual(got[1], ["The download failed, the hub has no connection", "Try again"])
        self.assertEqual(got[2], ["Canceling", "", "get,get,get,cancel"])
        self.assertEqual(got[3], [False, False, "get,get,get,cancel,get", False])   # closed: nothing was cancelled, nothing listens
        self.assertEqual(got[4], ["There is no model for the hub's machine yet", ""])

    def test_a_microphone_not_given_is_one_line_that_says_where_to_allow_it(self):
        shot = [{"shot": os.path.join(SHOTS, "start-denied.png")}] if SHOTS else []
        got = self.evals(D.js("(window.mic = 'mic_denied', D.begin())"), word("Turn on the microphone"), {"eval": STEP}, *shot,
                         D.js("window.mic = ''"), {"sleep": 600}, PRESS, D.mode("listening"), {"eval": "[D.on]"})
        self.assertEqual(got, [["mute", "Allow the microphone next to the page's address", "Turn on the microphone", True, True, "Close"], [True]])

    def test_nothing_hears_in_the_middle_of_a_talk_and_the_plate_offers_the_model(self):
        # the model's files went, or what the dictation has was removed where it is the one that hears: the steps, not "the connection is lost"
        got = self.evals(D.js("D.turn(true)"), D.mode("listening"), D.js("states = [{ state: 'offer', size: 764e6 }]"), D.js("D.turn(false, 'model')"),
                         word("Download"), {"eval": f"[{LINE}, D.on, document.querySelector('.dive').hasAttribute('data-aim')]"})
        self.assertEqual(got, [["The hub will download a speech model, 764 MB", False, False]])   # (the voice's arrow went with the talk: nothing lies over the step)


    def test_shots_of_the_steps(self):
        """HUB_TEST_SHOTS=<folder>: the offer, the download and a failure on the real page - both themes, light and dark, a wide
        window and a phone's, in Russian and in English."""
        if not SHOTS:
            self.skipTest("HUB_TEST_SHOTS is not set")
        has = "!!document.querySelector('.dive-note .dive-press')"
        for lang in ("ru", "en"):
            with open(os.path.join(self.state, "hub.json"), "w") as f:
                json.dump({"update": {"enabled": False}, "language": lang, "extensions": {"dive": {"enabled": True}}}, f)
            for theme in ("clean", "classic"):
                looks = lambda name: [{"shot": os.path.join(SHOTS, f"start-{name}-{theme}-{look}-{width}-{lang}.png"), "theme": look, "width": width, "height": 700}  # noqa: E731
                                      for look in ("light", "dark") for width in (1300, 390)]
                self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, *self.at(), offer(740 * MB), {"until": has, "ms": 6000}, {"sleep": 500}, *looks("offer"),
                          offer(740 * MB), {"until": has, "ms": 6000}, D.js("states = [{ state: 'running', done: 296e6, total: 740e6 }]"), D.js("document.querySelector('.dive-note .dive-press').click()"),
                          {"until": f"{LINE}.includes('296')", "ms": 6000}, {"sleep": 500}, *looks("load"),
                          offer(740 * MB), {"until": f"!{LINE}.includes('296') && {has}", "ms": 6000}, D.js("states = [{ state: 'failed', why: 'space', need: 840e6 }]"),
                          D.js("document.querySelector('.dive-note .dive-press').click()"), {"until": f"/0[.,]9/.test({LINE})", "ms": 6000}, {"sleep": 500}, *looks("failed"),
                          D.js("(states = [{ state: 'ready' }], D.know({ ok: false, why: 'model', model: { state: 'running', done: 1, total: 2 } }), D.begin())"),
                          {"until": f"!/0[.,]9/.test({LINE}) && {has}", "ms": 8000}, {"sleep": 500}, *looks("done"))


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Start(n) for n in Start.__dict__ if n.startswith("test"))
