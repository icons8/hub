"""The phone app: a row of the list pressed, its chat on the screen (js/chatopen.js).

The chat is drawn first and comes in over the list; what it does not need waits or is not done at all. The tests count what the
page does and in what order, not milliseconds."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from tests import test_web_e2e as E

APP = ("{ const u = navigator.userAgent + ' AgentsHub/1.0 (iOS) AgentsHubSwitch/1';"
       " Object.defineProperty(Navigator.prototype, 'userAgent', { get: () => u }); }")
# the page's requests, and the script of the diagrams with what was on the screen when it was asked for
LOG = ("window.__asked = []; { const f = window.fetch; window.fetch = (u, o) => { window.__asked.push(String(u)); return f(u, o); }; }"
       " new MutationObserver((l) => { for (const m of l) for (const n of m.addedNodes) if (/mermaid/.test(n.src || ''))"
       " window.__diagram = { came: !!window.__came, text: !!document.querySelector('main .feed [data-key]')?.getClientRects().length }; })"
       ".observe(document, { childList: true, subtree: true });")
# what is measured while a chat comes in: the app's width once the chat is drawn, the feed being left, the styles the field asks for
# in the task of the move, the rows of the list under the chat
MEASURED = """(() => { const app = document.getElementById('app'), old = document.querySelector('main .feed'), got = window.__got = { width: 0, old: 0, field: 0, rows: 0 };
  let task = false;   // from the new address to the end of the page's own answer to it
  window.__start = () => { task = true; }; addEventListener('hashchange', () => { task = false; });
  const wrap = (proto, name, on) => { const d = Object.getOwnPropertyDescriptor(proto, name);
    if (d.get) Object.defineProperty(proto, name, { ...d, get() { on(this); return d.get.call(this); } });
    else proto[name] = function (...a) { on(this, ...a); return d.value.apply(this, a); }; };
  wrap(Element.prototype, 'clientWidth', (n) => { if (task && n === app && app.dataset.view === 'session') got.width += 1; });
  for (const k of ['scrollHeight', 'scrollTop']) wrap(Element.prototype, k, (n) => { if (task && n === old) got.old += 1; });
  wrap(Element.prototype, 'getBoundingClientRect', (n) => { if (document.documentElement.classList.contains('sb') && n.closest?.('#list li')) got.rows += 1; });
  const style = window.getComputedStyle;
  window.getComputedStyle = (n, ...a) => { if (n.matches?.('form.composer') && /composer-layout/.test(new Error().stack) && task) got.field += 1; return style(n, ...a); };
  return 1; })()"""
SB = "document.documentElement.classList.contains('sb')"
GROUP = "document.querySelector('#list details.resting')"


class PhoneMove(E.PageInChrome):
    def setUp(self):
        super().setUp()
        self.ev("session.requested", "hub", session_id="s-hub", cwd="/h", kind="hub", **self.OWNER)
        self.ev("session.started", "hub", session_id="s-hub")
        self.say("hub", "The answer of the hub.")
        for n in ("maps", "tiles", "roads"):
            self.agent(n)
        self.settle()

    def agent(self, name, text=None):
        self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", **self.OWNER)
        self.ev("session.started", name, session_id=f"s-{name}")
        self.say(name, text or f"The answer of {name}.")

    def say(self, name, text):
        self.ev("turn.started", name, marker=None)
        self.ev("session.said", name, text=text)
        self.ev("turn.result", name, text=text)
        self.ev("turn.stopped", name)

    def open(self, where, *steps, look="core:clean", app=True):
        """The phone's page at `where`, then the steps; the answers of their evals."""
        init = f"localStorage.setItem('hub.theme', JSON.stringify({{id: '{look}'}}));" + LOG + (APP if app else "")
        return self.phone({"go": "about:blank", "look": None},
                          {"go": f"http://127.0.0.1:{self.port}/{where}", "look": None, "init": init},
                          {"until": "!!document.querySelector('main .feed [data-key]') || document.querySelectorAll('#list .srow').length > 2", "ms": 9000},
                          {"sleep": 400}, *steps)

    def phone(self, *steps):
        steps = ({"size": [390, 844]}, {"touch": True}, {"until": "innerWidth === 390", "ms": 3000}, {"sleep": 200}, *steps)   # for one run of steps
        got = self.page(*steps)
        for step, g in zip(steps, got):
            if "until" in step:
                self.assertTrue(g["until"], f"never came: {step['until']}")
        return [g["eval"] for g in got if "eval" in g]

    def to(self, where, chat=None):
        done = f"document.querySelector('main').dataset.for === '{chat}'" if chat else "document.getElementById('app').dataset.view === 'list'"
        return ({"eval": f"(location.hash = '{where}', 1)"}, {"until": f"{done} && !{SB}", "ms": 6000}, {"sleep": 300})

    def row(self, name):
        x, y = self.phone({"eval": f"(() => {{ const r = document.querySelector('#list li[data-s=\"{name}\"] > .srow, #list li[data-m=\"{name}\"] > .srow')"
                                   ".getBoundingClientRect(); return [r.x + 90, r.y + r.height / 2]; })()"})[0]
        return round(x), round(y)

    def test_the_move_to_a_chat_measures_nothing_it_does_not_need(self):
        for look in ("core:clean", "core:classic"):
            with self.subTest(look=look):
                self.open("#/s/maps", *self.to("#/sessions"), {"eval": MEASURED}, look=look)
                got = self.phone({"eval": "(window.__start(), location.hash = '#/s/tiles', 1)"}, *self.to("#/s/tiles", "tiles"), {"eval": "window.__got"})[-1]
                self.assertEqual(got, {"width": 0, "old": 0, "field": 0, "rows": 0})

    def test_the_list_is_drawn_when_the_chat_has_come_and_at_once_for_a_back(self):
        now = "document.querySelector('#list .srow[aria-current=\"true\"]')?.closest('li').dataset.s"
        seen = ("(window.__rows = [], new MutationObserver((l) => { if (l.some((m) => m.attributeName === 'aria-current' || m.type === 'childList'))"
                f" window.__rows.push({SB}); }}).observe(document.getElementById('list'), {{ childList: true, subtree: true, attributes: true }}), 1)")
        for look in ("core:clean", "core:classic"):
            with self.subTest(look=look):
                got = self.open("#/s/maps", *self.to("#/sessions"), {"eval": seen}, *self.to("#/s/tiles", "tiles"),
                                {"until": f"{now} === 'tiles'", "ms": 3000}, {"eval": "window.__rows"}, look=look)[-1]
                self.assertTrue(got)
                self.assertNotIn(True, got)   # no change of the list under the chat on its way
                got = self.phone(*self.to("#/sessions"), {"eval": E.CleanTheme.HOLD}, {"eval": "(location.hash = '#/s/roads', 1)"},
                                 {"until": SB, "ms": 3000}, {"eval": "(window.__held = false, window.__hubBack.back(), 1)"},
                                 {"until": f"location.hash === '#/sessions' && !{SB}", "ms": 6000},
                                 {"eval": f"{now} ?? null"})
                self.assertNotEqual(got[-1], "tiles")

    def test_a_finger_on_a_row_asks_for_its_feed_and_one_that_scrolls_opens_and_marks_nothing(self):
        self.open("#/s/maps", *self.to("#/sessions"))
        x, y = self.row("tiles")
        feeds = "window.__asked.filter((u) => u.includes('/api/timeline') && u.includes('session=tiles'))"
        got = self.phone({"eval": "(window.__asked.length = 0, 1)"}, {"swipe": [x, y, x, y], "hold": True, "steps": 1, "pause": 0},
                         {"until": f"{feeds}.length > 0", "ms": 3000}, {"move": [x, y - 160], "steps": 8}, {"lift": 1}, {"sleep": 600},
                         {"eval": "[location.hash, window.__asked.filter((u) => u.includes('/api/seen')).length]"},
                         {"eval": "import('/static/js/timeline.js').then((m) => { window.__kept = m.keptFeeds(10, 5).map((f) => f.name); }) && 1"},
                         {"until": "!!window.__kept", "ms": 3000}, {"eval": "window.__kept.includes('tiles')"})
        self.assertEqual(got[1], ["#/sessions", 0])
        self.assertFalse(got[-1])   # taken, not looked at: it takes no place of a feed that was
        # now opened: the rows are here at once, nothing is asked a second time
        x, y = self.row("tiles")
        got = self.phone({"swipe": [x, y, x, y]}, {"until": "document.querySelector('main').dataset.for === 'tiles'"
                         " && document.querySelector('main .feed').textContent.includes('The answer of tiles.')", "ms": 4000},
                         {"sleep": 700}, {"eval": f"{feeds}.length"})
        self.assertEqual(got[-1], 1)

    def test_a_chat_touched_before_its_answer_came_still_opens_on_its_new_line(self):
        # the feed taken by a finger that only scrolled is older than the answer: the chat is drawn from it first, and that is
        # not yet "nothing unread here"
        last = self.j.append("owner.seen", "tiles", {"seq": 1, **self.OWNER})["seq"]
        self.ev("owner.seen", "tiles", seq=last, **self.OWNER)
        self.settle()
        self.open("#/s/maps", *self.to("#/sessions"))
        x, y = self.row("tiles")
        have = "window.__asked.filter((u) => u.includes('session=tiles')).length"
        self.phone({"swipe": [x, y, x, y], "hold": True, "steps": 1, "pause": 0}, {"until": f"{have} > 0", "ms": 3000},
                   {"move": [x, y - 160], "steps": 8}, {"lift": 1}, {"sleep": 400})
        self.say("tiles", "Fresh words of tiles.")
        self.settle()
        self.phone({"until": "!!document.querySelector('#list li[data-s=\"tiles\"] .srow.unread')", "ms": 6000})
        got = self.phone({"eval": "(window.__asked.length = 0, location.hash = '#/s/tiles', 1)"},
                         {"until": "document.querySelector('main .feed')?.textContent.includes('Fresh words')", "ms": 5000},
                         {"eval": "!!document.querySelector('main .feed .row.newdiv')"})
        self.assertTrue(got[-1])

    def test_a_redraw_that_waits_for_a_finger_is_not_lost_when_the_list_is_drawn(self):
        text = {"eval": "document.querySelector('main .feed').textContent.includes('Late words')"}
        at = lambda kind: f"document.body.dispatchEvent(new PointerEvent('{kind}', {{ bubbles: true }}))"
        got = self.open("#/s/tiles", *self.to("#/sessions"), {"eval": "import('/static/js/state.js').then((m) => { window.__m = m; }) && 1"},
                        {"eval": E.CleanTheme.HOLD}, {"eval": "(location.hash = '#/s/tiles', 1)"}, {"until": SB, "ms": 3000},
                        # a finger on the chat on its way in, and a new answer: its redraw waits for the finger
                        {"eval": "(() => { const l = window.__m.S.snap.timelines.tiles, x = l.at(-1);"
                                 f" {at('pointerdown')}; l.push({{ ...x, k: x.k + 1, seq: x.seq + 1, text: 'Late words of tiles.' }}); window.__m.renderSoon(); return 1; }})()"},
                        {"sleep": 300}, text,
                        # the finger leaves, and the motion ends after the press is over, before the redraw that waited for it
                        {"eval": f"(() => {{ {at('pointerup')}; const now = Date.now; Date.now = () => now() + 105;"
                                 " try { window.__m.renderRest(); } finally { Date.now = now; } return 1; })()"},
                        {"sleep": 600}, text)
        self.assertEqual([got[-3], got[-1]], [False, True])

    def test_the_list_under_a_pull_back_has_its_measures(self):
        # executors of a row while its chat is open: the plate with their number, drawn in the hidden list
        self.open("#/s/maps", {"sleep": 300})
        for n in range(3):
            self.ev("session.requested", f"roads-{n}", session_id=f"s-r{n}", cwd="/w", executor=True, raised_by="roads")
            self.ev("session.started", f"roads-{n}", session_id=f"s-r{n}")
        self.settle()
        row = "document.querySelector('#list li[data-s=\"roads\"] > .srow')"
        got = self.phone({"until": "!!document.querySelector('#list li[data-s=\"roads\"] > .fork-toggle')", "ms": 5000},
                         {"eval": "(window.__hubBack.started(1), window.__hubBack.pulled(0.3), 1)"}, {"sleep": 400},
                         {"eval": f"[{SB}, {row}.style.getPropertyValue('--clean-plate-w')]"}, {"eval": "(window.__hubBack.ended(false, 0.3), 1)"})
        self.assertTrue(got[1][0])
        self.assertRegex(got[1][1], r"^\d")

    def test_in_a_browser_a_finger_on_a_row_asks_for_nothing(self):
        self.open("#/s/maps", *self.to("#/sessions"), app=False)
        x, y = self.row("tiles")
        got = self.phone({"eval": "(window.__asked.length = 0, 1)"}, {"swipe": [x, y, x, y], "hold": True, "steps": 1, "pause": 0},
                         {"sleep": 500}, {"eval": "window.__asked.filter((u) => u.includes('/api/timeline')).length"}, {"cancel": 1})
        self.assertEqual(got[-1], 0)

    def sleepers(self):
        for n in ("buoy", "pier", "dock"):
            self.ev("session.requested", n, session_id=f"s-{n}", cwd="/w", executor=True, raised_by="hub")
            self.ev("session.started", n, session_id=f"s-{n}")
            self.ev("session.close_requested", n, retire=True)
            self.ev("session.exited", n, why="sleep")
        self.settle()

    def test_the_sleeping_group_stays_folded_for_an_open_chat_and_folds_when_one_is_opened(self):
        self.sleepers()
        shown = {"eval": f"[{GROUP}.open, {GROUP}.querySelectorAll('li > .srow').length]"}
        ready = {"until": f"!!{GROUP}", "ms": 6000}
        got = self.open("#/s/buoy", *self.to("#/sessions"), ready, shown)[-1]
        self.assertEqual(got, [False, 0])
        # opened by hand it is open until a chat is opened from it
        got = self.phone({"eval": f"({GROUP}.querySelector('summary').click(), 1)"}, {"sleep": 1500}, shown)[-1]
        self.assertEqual(got, [True, 3])
        got = self.phone(*self.to("#/s/pier", "pier"), *self.to("#/sessions"), shown)[-1]
        self.assertEqual(got, [False, 0])
        # a search opens it for itself, not for what comes after
        put = "(() => {{ const f = document.getElementById('filter'); f.value = '{}'; f.dispatchEvent(new Event('input', {{ bubbles: true }})); return 1; }})()"
        got = self.phone({"eval": put.format("pier")}, {"until": f"{GROUP}?.open === true", "ms": 3000}, {"eval": put.format("")}, {"sleep": 500}, shown)[-1]
        self.assertEqual(got, [False, 0])

    def test_in_a_browser_the_sleeping_group_opens_for_its_open_chat(self):
        self.sleepers()
        got = self.open("#/s/buoy", *self.to("#/sessions"), {"until": f"!!{GROUP}", "ms": 6000}, {"eval": f"{GROUP}.open"}, app=False)
        self.assertTrue(got[-1])

    def test_a_diagram_is_drawn_after_its_chat_has_come(self):
        self.agent("chart", "A diagram:\n\n```mermaid\nflowchart LR\n  A[Tiles] --> B[Map]\n```\n\nand a word.")
        self.settle()
        came = (f"(new MutationObserver(() => {{ if (!{SB} && document.querySelector('main').dataset.for === 'chart') window.__came = true; }})"
                ".observe(document.documentElement, { attributes: true, attributeFilter: ['class'] }), 1)")
        got = self.open("#/sessions", {"eval": came}, *self.to("#/s/chart", "chart"),
                        {"until": "!!document.querySelector('.mermaid-box svg')", "ms": 15000}, {"eval": "window.__diagram"})[-1]
        self.assertEqual(got, {"came": True, "text": True})


def load_tests(loader, standard, pattern):
    """Only its own tests: the class inherits the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(PhoneMove(n) for n in PhoneMove.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
