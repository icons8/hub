"""The bands over a chat on a phone ("waits for a login", "the hub was updated"): one column, and nothing torn apart.

The row of a sign-in that failed was laid out by wrapping: "did not work" stood at one edge, the button beside it, and the
reason under the button at another edge; the line under the band had the round corners of the card's first row."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import time
import unittest

from tests import test_web, test_web_e2e as E
from tests.test_phone_exits_e2e import APP, BOTTOM, BOX, TOP

FEW, MANY = ["maps", "tiles"], ["maps", "tiles", "search-index-of-every-region", "routes", "geocoder"]
WAIT = {"server": "plugin:atlas-kit:tiles", "host": "tiles.example.com", "sessions": FEW}
LONG = {"server": "plugin:a-very-long-name-of-a-plugin-for-maps:tiles-of-every-region", "host": "tiles-of-every-region.maps.example.com",
        "sessions": MANY}
# the rects of a row's texts (the drawn text, not its box) and of its buttons, in the order they are read
ROW = """((q) => { const r = document.querySelector(q); if (!r) return null;
  const line = (n) => { if (!n?.getClientRects().length) return null; const g = document.createRange(); g.selectNodeContents(n);
    const b = [...g.getClientRects()].filter((x) => x.width > 1); return b.length ? { left: Math.min(...b.map((x) => x.left)),
      right: Math.max(...b.map((x) => x.right)), top: Math.min(...b.map((x) => x.top)), bottom: Math.max(...b.map((x) => x.bottom)) } : null; };
  const box = (n) => { if (!n?.getClientRects().length) return null; const b = n.getBoundingClientRect(); return { left: b.left, right: b.right, top: b.top, bottom: b.bottom }; };
  const x = r.querySelector('.mcpwait-x');
  return { name: line(r.querySelector('.mcpwait-t b')), text: line(r.querySelector('.mcpwait-t')), mark: line(r.querySelector('.mcpwait-err')),
    why: line(r.querySelector('.mcpwait-why')), said: r.querySelector('.mcpwait-why')?.innerText || '', state: box(r.querySelector(':scope > :is(.mcpwait-wait, .mcpwait-ok)')),
    shown: r.querySelector('.mcpwait-t').innerText, form: box(r.querySelector('form input')), cross: box(x && x.querySelector('.icon')),
    button: box(r.querySelector('.btn')), wide: r.scrollWidth - r.clientWidth, page: document.documentElement.scrollWidth - innerWidth }; })('.mcpwait-row')"""


class PhoneBands(E.PageInChrome):
    def setUp(self):
        super().setUp()
        self.ev("session.requested", "maps", session_id="s-maps", cwd="/w", **self.OWNER)
        self.ev("session.started", "maps", session_id="s-maps")
        self.settle()
        self.snap, real = {}, self.web.with_clock
        self.web.with_clock = lambda *a, **kw: {**real(*a, **kw), **self.snap}

    def waits(self, *rows, **attempt):
        """The snapshot: servers that wait, and the latest sign-in of the first one."""
        now, self.shown_n = time.time(), getattr(self, "shown_n", 0) + 1
        rows = [{"since": now - 2400, "fp": f"f{self.shown_n}-{i}", **r} for i, r in enumerate(rows)]
        tries = [{"id": "l1", "server": rows[0]["server"], "fp": rows[0]["fp"], "ts": now - attempt.pop("ago", 5), "at": now, **attempt}] if attempt else []
        self.snap = {"mcp_waits": rows, "mcp_logins": tries}
        self.ev("turn.tool", "maps", id=f"t{self.shown_n}", name="Bash", input={"command": "ls"})   # a new snapshot

    def open(self, width=390, look="core:clean", app=True, *more):
        return ({"size": [width, 844]}, {"touch": True}, {"safe": {"top": TOP, "bottom": BOTTOM} if app else None}, {"go": "about:blank", "look": None},
                {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None,
                 "init": f"localStorage.setItem('hub.theme', JSON.stringify({{id: '{look}'}}));" + (APP if app else "")},
                {"until": "!!document.querySelector('main .composer') && !!document.querySelector('.mcpwait-row')?.dataset.key.endsWith('" + f"f{self.shown_n}-0')", "ms": 9000}, *more)

    def one_column(self, r, got):
        """The name, the words and the buttons start at one edge, one under another; nothing runs past the screen."""
        parts = [r[k] for k in ("name", "why", "state", "form", "button") if r[k]]
        for p in parts:
            self.assertAlmostEqual(p["left"], r["name"]["left"], delta=2.5, msg=str(got))
        self.assertLessEqual(max(r["wide"], r["page"]), 0, got)
        if r["cross"]:
            self.assertLess(r["name"]["right"], r["cross"]["left"], got)

    def test_a_sign_in_that_failed_says_so_with_its_reason_and_the_button_is_under_them(self):
        for look in ("core:clean", "core:classic"):
            for width in (390, 320):
                with self.subTest(look=look, width=width):
                    self.waits({**WAIT}, state="failed", error="the sign-in timed out: start again")
                    got = self.page_until(*self.open(width, look), {"eval": ROW}, {"eval": BOX % json.dumps(".mcpwait-row .btn")},
                                          {"eval": BOX % json.dumps(".mcpwait-row .mcpwait-x")})
                    r, button, cross = (g["eval"] for g in got[-3:])
                    self.one_column(r, got)
                    self.assertEqual(r["said"], "did not work: the sign-in timed out: start again")
                    self.assertIsNone(r["mark"], got)                      # the state is said once, with its reason
                    self.assertLessEqual(r["text"]["bottom"], r["why"]["top"] + 1, got)
                    self.assertLessEqual(r["why"]["bottom"], r["button"]["top"], got)
                    self.assertGreaterEqual(min(button["w"], button["h"], cross["w"], cross["h"]), 43, got)

    def test_every_state_of_the_sign_in_keeps_the_column(self):
        states = {"waits": {}, "opening": {"state": "asked"}, "checking": {"state": "sent"}, "waking": {"state": "asked", "waking": True, "session": MANY[2]},
                  "link": {"state": "link"}, "refused": {"state": "link", "error": "the address is of another sign-in"}}
        for look in ("core:clean", "core:classic"):
            for name, attempt in states.items():
                with self.subTest(look=look, state=name):
                    self.waits(LONG, WAIT, **attempt)
                    got = self.page_until(*self.open(320, look), {"eval": ROW})
                    self.one_column(got[-1]["eval"], got)

    def test_the_sessions_are_counted_not_cut_in_the_middle_of_a_name(self):
        self.waits(LONG)
        got = self.page_until(*self.open(), {"eval": ROW}, {"eval": "document.querySelector('.mcpwait-t').title"},
                              {"size": [1300, 844]}, {"sleep": 200}, {"eval": ROW})
        self.assertIn("needed by 5 sessions: maps, tiles, 3 more", " ".join(got[-5]["eval"]["shown"].split()))
        self.assertIn(", ".join(MANY), got[-4]["eval"])
        self.assertIn(", ".join(MANY), got[-1]["eval"]["shown"])           # a wide window: the whole list, cut by the row's end
        self.assertNotIn("more", got[-1]["eval"]["shown"])

    def test_the_line_of_an_update_under_a_band_is_a_band_not_a_card_with_corners(self):
        said = "import('/static/js/api.js').then((m) => m.banner('The hub was updated'))"
        look = "(() => { const c = getComputedStyle(document.getElementById('banner')); return [c.borderTopLeftRadius, c.borderTopWidth]; })()"
        self.waits(WAIT, state="failed", error="the sign-in timed out: start again")
        got = self.page_until(*self.open(), {"eval": said}, {"until": "document.getElementById('banner').classList.contains('on')"}, {"eval": look})
        self.assertEqual(got[-1]["eval"], ["0px", "1px"], got)


    WHY = "the download stopped at 46 MB: no answer for 30 seconds"
    URL = "https://claude.example/oauth/authorize?code=true"
    SETUP = {   # the checklist's items over a ready hub, and what the snapshot adds
        "failed": ({"claude": {"id": "claude", "state": "failed", "version": None, "need": "2.1.218", "job": {"state": "failed", "why": "x", "text": WHY}}}, {}),
        "sign-in": ({"login": {"id": "login", "state": "running", "job": {"step": "login", "state": "running", "url": URL, "local_url": URL}}}, {}),
        "command": ({"chrome": {"id": "chrome", "state": "failed", "system": "sudo apt-get install -y ./google-chrome-stable_current_amd64.deb",
                                "job": {"state": "failed", "text": WHY}}}, {}),
        "restart": ({}, {"update_check": {"layer": True, "result": "restarting", "ask_restart": True, "version": "1.21.0", "ts": 1}}),
        "minimum": ({}, {"update_check": {"layer": True, "ts": 1, "min": {"below": True, "version": "1.22.0", "stops": ["claude", "bus"]}}})}
    # the parts of the band in the order they are read: the left edge, the top and the bottom of each; how far they run past the band
    PARTS = """((b) => { const at = (n) => { const r = n.getBoundingClientRect(); return [Math.round(r.left), Math.round(r.top), Math.round(r.bottom)]; };
      const t = b.querySelector('.setupbar-t, .minbar-t'), f = b.querySelector('form'), a = [...b.querySelectorAll('.btn')].filter((x) => !f?.contains(x));
      const end = Math.max(...[...b.firstChild.querySelectorAll('*')].map((x) => x.getBoundingClientRect().right));
      return { parts: [at(t), ...(f ? [at(f.querySelector('input'))] : []), at(a[0])], wide: end - innerWidth + 16 }; })(document.querySelector('%s'))"""

    def setup_says(self, items, more):
        ready = E.PageInChrome.APP_OK

        class Stub(test_web.ReadySetup):
            app = True

            def status(self, local=False, full=True, working=False):
                return {"ready": False, "blocking": ["x"], "local": False, "items": list({**ready, **items}.values()), "auto": [], "app": True,
                        "update": None, "waits": {}, "steps_running": False}
        self.web._setup = Stub()
        self.waits(WAIT)
        self.snap.update(more)

    def test_the_bands_of_the_setup_and_of_an_update_keep_one_column_too(self):
        for look in ("core:clean", "core:classic"):
            for name, (items, more) in self.SETUP.items():
                with self.subTest(look=look, band=name):
                    self.setup_says(items, more)
                    band = ".minbar" if name == "minimum" else ".setupbar"
                    got = self.page_until(*self.open(320, look), {"until": f"!!document.querySelector('{band}:not([hidden]) .btn')", "ms": 9000},
                                          {"eval": self.PARTS % band}, {"eval": BOX % json.dumps(f"{band} .btn:last-child")})
                    r, button = got[-2]["eval"], got[-1]["eval"]
                    for above, below in zip(r["parts"], r["parts"][1:]):
                        self.assertAlmostEqual(above[0], below[0], delta=1, msg=str(got))
                        self.assertLessEqual(above[2], below[1], got)
                    self.assertLessEqual(r["wide"], 1, got)
                    self.assertGreaterEqual(min(button["w"], button["h"]), 43, got)

    def test_the_strips_over_the_list_are_of_one_width(self):
        for look in ("core:clean", "core:classic"):
            with self.subTest(look=look):
                self.strips(look)

    def strips(self, look):
        self.waits(WAIT)
        self.snap.update(owner={"state": "away", "away_since": time.time() - 60, "deferred": 3}, queue_paused={"by": "maps", "why": "a build", "queued": 2, "ts": 1})
        edges = """(() => { const c = document.getElementById('connection-side'); c.textContent = 'No connection'; c.classList.add('on');
          return ['connection-side', 'away', 'queue-paused'].map((i) => { const r = document.getElementById(i).getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; }); })()"""
        steps = self.open(look=look)
        steps[4]["go"] = steps[4]["go"].replace("s/maps", "sessions")
        got = self.page_until(*steps[:5], {"until": "!!document.querySelector('#away:not([hidden]) button')", "ms": 9000}, {"eval": edges},
                              {"eval": BOX % json.dumps("#away button")})
        link, away, paused = got[-2]["eval"]
        self.assertEqual((link[:2], away[:2]), (away[:2], paused[:2]), got)
        self.assertGreaterEqual(away[2] - link[3], 7, got)
        self.assertGreaterEqual(got[-1]["eval"]["h"], 43, got)


def load_tests(loader, _standard, _pattern):
    """Only this file's tests: the class carries the page's own ones along."""
    return unittest.TestSuite(PhoneBands(n) for n in loader.getTestCaseNames(PhoneBands) if n in vars(PhoneBands))


if __name__ == "__main__":
    unittest.main()
