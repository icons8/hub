"""A feed pinned to the bottom stays steady: a row that goes from its end (the steps of a turn that ended with no reply)
does not drop the feed — the height is kept until the reader scrolls up — and a row that comes slides in quickly."""
import tests  # noqa: F401
import unittest
from tests.test_web_e2e import PageInChrome


class FeedSteady(PageInChrome):
    # where the last reply of the feed stands in the window, the gap under the end of the feed and whether the feed
    # content is sliding
    PROBE = r"""(() => {
      const f = document.querySelector('main .feed'), rows = [...f.querySelectorAll('.row.out')];
      const last = rows.filter((r) => r.textContent.includes('Answer 7'))[0];
      return {y: Math.round(last.getBoundingClientRect().top - f.getBoundingClientRect().top),
              gap: Math.round(f.scrollHeight - f.scrollTop - f.clientHeight),
              slides: f.firstElementChild.getAnimations().length};
    })()"""

    def start(self):
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "a", session_id="s-a")
        for i in range(8):
            m = self.j.append("message.received", None, {"to": "a", "text": f"Ask {i}", "channel": "web", "owner": True})
            self.ev("turn.started", "a", marker=f"m{m['seq']}")
            self.ev("session.said", "a", text=f"Answer {i}. " + "Words to fill the line. " * 6)
            self.ev("turn.stopped", "a")

    def test_a_row_that_goes_from_the_end_does_not_drop_the_feed(self):
        self.start()
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "Answer 7"},
                        {"sleep": 500})
        # a schedule check: a step, then "—" — the turn shows nothing once it ends
        m = self.j.append("message.received", None, {"to": "a", "text": "check the queue", "channel": "schedule",
                                                     "owner": False, "sender": ":schedule"})
        self.ev("turn.started", "a", marker=f"m{m['seq']}")
        self.ev("turn.tool", "a", id="t1", name="Bash", input={"command": "ls"})
        got = self.page({"eval": "1"}, {"sleep": 800}, {"eval": self.PROBE})
        working = got[-1]["eval"]
        self.ev("session.said", "a", text="—")
        self.ev("turn.stopped", "a")
        got = self.page({"eval": "1"}, {"sleep": 800}, {"eval": self.PROBE})
        done = got[-1]["eval"]
        self.assertEqual(done["y"], working["y"], (working, done))   # the last reply stays where it was
        self.assertLess(done["gap"], 4, done)                       # and the feed is still at its bottom
        # the reader scrolls up a little: the feed moves with the scroll, and the kept place stays while it is in sight
        at = lambda up: ("(() => { const f = document.querySelector('main .feed');"
                         f" f.dispatchEvent(new WheelEvent('wheel', {{deltaY: -{up}}})); f.scrollTop -= {up}; return 1; }})()")
        where = ("(() => { const f = document.querySelector('main .feed');"
                 " const last = [...f.querySelectorAll('.row.out')].filter((r) => r.textContent.includes('Answer 7'))[0];"
                 " return {y: Math.round(last.getBoundingClientRect().top - f.getBoundingClientRect().top),"
                 " top: Math.round(f.scrollTop), floor: f.firstElementChild.style.minHeight}; })()")
        got = self.page({"eval": where}, {"eval": at(10)}, {"sleep": 400}, {"eval": where},
                        {"eval": at(400)}, {"sleep": 400}, {"eval": where})
        before, little, far = got[0]["eval"], got[3]["eval"], got[6]["eval"]
        self.assertNotEqual(before["floor"], "", before)
        self.assertEqual((little["y"] - before["y"], before["top"] - little["top"]), (10, 10), (before, little))   # no lurch
        self.assertNotEqual(little["floor"], "", little)
        # read higher up, past the kept place: it is given back, and the feed still moves only as far as it was scrolled
        self.assertEqual(far["floor"], "", far)
        self.assertEqual(far["top"], max(0, little["top"] - 400), (little, far))
        self.assertEqual(far["y"] - little["y"], little["top"] - far["top"], (little, far))

    def test_a_row_that_comes_slides_in(self):
        self.start()
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "Answer 7"}, {"sleep": 500},
                  {"eval": self.SPY})
        m = self.j.append("message.received", None, {"to": "a", "text": "and the next one", "channel": "web", "owner": True})
        self.ev("turn.started", "a", marker=f"m{m['seq']}")
        # the owner's row comes in from below; the slide is short: gone a moment later, the feed at its bottom
        got = self.page({"eval": "1"}, {"wait": "and the next one"}, {"sleep": 600}, {"eval": "window.__slides"}, {"eval": self.PROBE})
        self.assertTrue(got[-2]["eval"] and got[-2]["eval"][0].startswith("translateY("), got[-2])
        self.assertEqual(got[-1]["eval"]["slides"], 0, got[-1])
        self.assertLess(got[-1]["eval"]["gap"], 4, got[-1])

    # every slide of the feed's content is counted with the distance it starts from
    SPY = ("(() => { window.__slides = []; const a = Element.prototype.animate; Element.prototype.animate = function (k, o) {"
           " if (this.classList.contains('feed-inner')) window.__slides.push(k[0].transform); return a.call(this, k, o); }; return 1; })()")
    # a block of the given height at the end of the feed's content: a row that came (with words) or a part of the last row
    # that grew in place (an image that loaded — no words)
    GROW = ("(() => {{ const inner = document.querySelector('main .feed-inner'), d = document.createElement('div');"
            " d.style.height = '{h}px'; d.textContent = '{words}'; ({into}).append(d); return 1; }})()")

    def test_a_row_growing_in_place_does_not_slide(self):
        self.start()
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "Answer 7"}, {"sleep": 500},
                  {"eval": self.SPY})
        got = self.page({"eval": self.GROW.format(h=80, words="", into="inner.lastElementChild")}, {"sleep": 500},
                        {"eval": "window.__slides"}, {"eval": self.PROBE})
        self.assertEqual(got[-2]["eval"], [], got[-2])
        self.assertLess(got[-1]["eval"]["gap"], 4, got[-1])      # still at the bottom

    def test_a_row_that_comes_during_a_slide_starts_from_where_the_feed_is(self):
        self.start()
        self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "compact"}, {"wait": "Answer 7"}, {"sleep": 500},
                  {"eval": self.SPY})
        # two rows 60 ms apart, the second while the first one still slides
        two = ("(() => { const inner = document.querySelector('main .feed-inner'), grow = (w) => {"
               " const d = document.createElement('div'); d.style.height = '100px'; d.textContent = w; inner.append(d); };"
               " grow('first'); setTimeout(() => grow('second'), 60); return 1; })()")
        got = self.page({"eval": two}, {"sleep": 600}, {"eval": "window.__slides"}, {"eval": self.PROBE})
        slides = [float(t[len("translateY("):-len("px)")]) for t in got[-2]["eval"]]
        self.assertEqual(len(slides), 2, got[-2])
        self.assertGreaterEqual(slides[0], 100, slides)   # the row and the gap above it
        self.assertGreater(slides[1], slides[0] + 5, slides)   # the second row's distance and what was left of the first slide
        self.assertEqual(got[-1]["eval"]["slides"], 0, got[-1])
        self.assertLess(got[-1]["eval"]["gap"], 4, got[-1])

    def test_brief_after_detailed_keeps_no_empty_place_under_the_end(self):
        # every turn has steps: "Detailed" is much taller than "Brief", and the switch is the reader's, not a row going
        self.ev("session.requested", "a", session_id="s-a", cwd="/w", channel="cli", owner=True)
        self.ev("session.started", "a", session_id="s-a")
        for i in range(8):
            m = self.j.append("message.received", None, {"to": "a", "text": f"Ask {i}", "channel": "web", "owner": True})
            self.ev("turn.started", "a", marker=f"m{m['seq']}")
            for k in range(6):
                self.ev("turn.tool", "a", id=f"t{i}-{k}", name="Bash", input={"command": f"ls step {i} {k}"})
            self.ev("session.said", "a", text=f"Answer {i}. " + "Words to fill the line. " * 6)
            self.ev("turn.stopped", "a")
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/s/a", "feed": "full"}, {"wait": "Answer 7"}, {"sleep": 500},
                        {"click": "Brief"}, {"sleep": 800},
                        {"eval": "(() => { const f = document.querySelector('main .feed'), r = f.getBoundingClientRect();"
                                 " const last = [...f.querySelectorAll('.row.out')].pop().getBoundingClientRect();"
                                 " return {floor: f.firstElementChild.style.minHeight, under: Math.round(r.bottom - last.bottom)}; })()"})
        res = got[-1]["eval"]
        self.assertEqual(res["floor"], "", res)
        self.assertLess(res["under"], 120, res)        # the last reply is at the bottom of the window, not over an empty place


def load_tests(loader, standard, pattern):
    return unittest.TestSuite(FeedSteady(name) for name in FeedSteady.__dict__ if name.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
