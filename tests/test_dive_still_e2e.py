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
LIVE = js("(D.turn(false), D = make(), D.turn(true))")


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
            self.assertTrue(all(ms >= 350 for _, ms in said[:-1]), said)
            self.assertEqual({r[5] for r in reel if r[0] in ("speech", "knock")} - {"Opened billing"}, {"Listening"}, said)
            self.assertLessEqual(len(said), 8, said)


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits the page's, and those run in their own modules."""
    return unittest.TestSuite(Still(n) for n in Still.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
