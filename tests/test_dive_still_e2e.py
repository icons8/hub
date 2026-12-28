"""The plate of voice control stays where it is (spec d4704025): one size and one place for as long as the microphone is on.
It was as wide as its words, so every "Listening", "Deciding" and "Opening…" made it wider or narrower, and it looked for
a place anew each time: under the person's eyes it went to and fro while they spoke. Here its box is written down at every
frame of a talk with a pause in it, and so is each change of its words."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from tests import test_dive_e2e as D
from tests import test_dive_look_e2e as L
from tests.fakes import cut

js = D.js
# every frame: the plate's box, what it says, whether somebody is speaking; and a mark of its own put by the steps
REEL = """(() => { window.reel = []; window.part = ''; const at = performance.now();
  (function look() { const c = document.querySelector('.dive-cloud'); if (c) { const r = c.getBoundingClientRect(), says = (q) => { const n = document.querySelector(q); return n && !n.closest('[hidden]') ? n.textContent : ''; };
    reel.push([part, Math.round(r.x * 10) / 10, Math.round(r.y * 10) / 10, Math.round(r.width * 10) / 10, Math.round(r.height * 10) / 10, says('.dive-state') || says('.dive-first') + '|' + says('.dive-more'), Math.round(performance.now() - at)]); }
    requestAnimationFrame(look); })(); return 1; })()"""
# the page as it is in life: the plate keeps its own times (the other tests have it say everything at once)
LIVE = js("(D.turn(false), D = make({ direct: false }), D.turn(true))")


def part(name):
    return js(f"part = {json.dumps(name)}")


def boxes(reel):
    return {tuple(x[1:5]) for x in reel}


def words(reel):
    """The changes of the words, with how long each stood."""
    out = []
    for x in reel:
        if not out or out[-1][0] != x[5]:
            out.append([x[5], x[6], x[6]])
        out[-1][2] = x[6]
    return [(w, b - a) for w, a, b in out]


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Still(D.Dive):
    LOOKS = [("clean", 1440, 900), ("clean", 390, 844), ("classic", 1440, 900), ("classic", 390, 844)]

    def talk(self):
        """A phrase, a pause of 0.6 s that the ears do take for its end, the rest of it, the decision, the answer; then a place
        that is opened, and a knock on the table."""
        return [part("speech"), js("D.hear.speech(true)"), {"sleep": 400}, js("D.hear.live('Sort out')"), {"sleep": 700}, js("D.hear.speech(false, 1000, 0)"), {"sleep": 600},
                js("(D.hear.speech(true), D.hear.live(' what is with the tiles of maps'))"), {"sleep": 900}, js("D.hear.speech(false, 900, 0)"), part("deciding"), {"sleep": 1400}, js("D.hear.final('Sort out what is with the tiles of maps')"), {"sleep": 300},
                js("D.hear.answer({ no: asked.at(-1)[0], text: 'It cuts the tiles of the north, the south is done, and it waits for nothing from you' })"), part("answer"), {"sleep": 2000},
                part("speech"), js("D.hear.speech(true)"), {"sleep": 900}, js("(D.hear.live('Open billing'), D.hear.speech(false, 800, 0))"), part("opening"), {"sleep": 900}, js("D.hear.final('Open billing')"),
                {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"sleep": 1200}, part("knock"), js("(D.hear.speech(true), setTimeout(() => D.hear.speech(false, 60, 0), 700))"), {"sleep": 1500}, part("end")]

    def reels(self):
        for theme, w, h in self.LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*L.Look.theme(self, theme, w, h), *self.at(), LIVE, L.PLACED, {"sleep": 900}, {"eval": REEL}, *self.talk(), {"eval": "reel"})
                yield got[-1]["eval"]

    def test_it_neither_moves_nor_changes_its_size(self):
        for reel in self.reels():
            self.assertEqual(len(boxes(reel)), 1, sorted(boxes(reel)))

    def test_its_words_change_seldom_and_each_stands_long_enough_to_be_read(self):
        for reel in self.reels():
            said = words(reel)
            if os.environ.get("HUB_TEST_REEL"):
                print(len(said) - 1, "changes of the words:", said)
            self.assertTrue(all(ms >= 300 for _, ms in said[:-1]), said)
            self.assertEqual({r[5] for r in reel if r[0] in ("speech", "knock")} - {"Opened billing"}, {"Listening"}, said)
            self.assertLessEqual(len(said), 8, said)


    def test_the_answer_hangs_under_the_plate_and_its_cross_takes_it_away(self):
        long = "It cuts the tiles of the north, the south is done, and it waits for nothing from you. " * 9
        at = """(() => { const c = document.querySelector('.dive-cloud').getBoundingClientRect(), n = document.querySelector('.dive-note').getBoundingClientRect(), f = document.querySelector('.dive-first');
          return [Math.round(n.top - c.bottom), Math.abs(n.x + n.width / 2 - c.x - c.width / 2) < 1, n.bottom <= innerHeight, f.scrollHeight > f.clientHeight, document.querySelector('.dive-more .dive-press')?.textContent || '']; })()"""
        shown = "document.querySelector('.dive-note').hasAttribute('data-on')"
        for theme, w, h in self.LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*L.Look.theme(self, theme, w, h), *self.at("design"), L.PLACED, js(f"D.say({{ line: {json.dumps(long)}, long: true, session: 'billing' }})"), {"sleep": 300}, {"eval": at},
                                {"mclick": ".dive-shut"}, {"eval": f"[{shown}, D.on]"},
                                # the examples stand alone, and the answer comes back after them
                                js("D.say({ line: 'The north is cut', stay: true })"), {"mclick": ".dive-help"}, {"eval": f"[{shown}, document.querySelector('.dive-line').hidden, document.querySelector('.dive-hint').hidden]"}, {"mclick": ".dive-help"},
                                {"eval": f"[{shown}, document.querySelector('.dive-line').hidden, document.querySelector('.dive-hint').hidden]"},
                                # an answer too long for its six lines leads to the session
                                js(f"D.say({{ line: {json.dumps(long)}, long: true, session: 'billing' }})"), {"sleep": 400}, {"mclick": ".dive-more .dive-press"}, {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"sleep": 700},
                                # off: the same cross takes the reason away with the plate
                                js("D.turn(false, 'mic_denied')"), {"sleep": 200}, {"mclick": ".dive-shut"}, {"eval": "[!!document.querySelector('.dive')]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[4, True, True, True, "More in billing"], [False, True], [True, True, False], [True, False, True], [False]])

    def test_the_name_of_whom_the_person_speaks_to_is_seen_whole(self):
        names = ["maps", "hub-dev-diving-suit", "neo-monorepo-maintainer"]
        for n in names[1:]:
            self.ev("session.requested", n, session_id="s-" + n, cwd="/home/x/" + n, channel="cli", owner=True)
            self.ev("session.started", n, session_id="s-" + n)
        see = "(() => { const n = document.querySelector('.dive-state'); return [n.textContent, n.scrollWidth <= n.clientWidth]; })()"
        for theme, w, h in self.LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*L.Look.theme(self, theme, w, h), *self.at(), js("(D.turn(false), D = make({ steady: { hold: 0, think: 0, swap: 0 } }), D.turn(true))"), *[x for n in names for x in (js(f"location.hash = '#/s/{n}'"), {"until": f"document.querySelector('.dive-state').textContent.includes('{n}')", "ms": 4000}, {"eval": see})])
                said = [g["eval"] for g in got if isinstance(g.get("eval"), list)]
                self.assertEqual(said[0], ["Listening, for maps", True])
                self.assertEqual([x[1] for x in said], [True] * 3, said)

    def test_a_name_is_no_press_while_the_whole_plate_is_a_stop(self):
        got = self.page(*self.at(), js("D.runner.start([{ id: 'open', name: 'maps', run: () => new Promise(() => {}), check: () => true }])"), {"sleep": 100}, {"eval": "[document.querySelector('.dive-state').textContent, document.querySelectorAll('.dive-state .dive-name').length]"},
                        js("D.stop()"), js("D.runner.start([D.acts.open('billing')])"), {"until": "document.querySelector('.dive-state').textContent === 'Opened billing'", "ms": 4000}, {"eval": "[document.querySelectorAll('.dive-state .dive-name').length]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [["Opening maps", 0], [1]])

    def test_a_press_stops_what_is_being_decided(self):
        got = self.page(*self.at(), js("phrase('sort out the build')"), {"mclick": ".dive-state"}, {"eval": "[gone.length, asked.length]"},
                        # the same words said again, and their text is lost: they are no rest of the phrase before
                        {"sleep": 1700}, js("phrase('sort out the build')"), js("D.stop()"), {"sleep": 100}, js("(D.hear.speech(true), D.hear.live('sort out the build'), D.hear.speech(false, 900, 0), D.hear.final(''))"), {"until": "asked.length === 3", "ms": 6000})
        self.assertIn([1, 1], [g.get("eval") for g in got])
        self.assertTrue(got[-1]["until"], got)


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits the page's, and those run in their own modules."""
    return unittest.TestSuite(Still(n) for n in Still.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
