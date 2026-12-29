"""The one way a part of the page is drawn (static/js/parts.js), in Chrome: what is the same is not built, what changed changes in
the nodes that stand, an action is known by its key, the element under the mouse is the last to move, a theme's marks and a
plugin's nodes are left to their owners. The header of a chat is drawn by it (static/js/chathead.js)."""
import json
import os
import unittest

import tests  # noqa: F401 — hide the machine's settings
from tests.fakes.steadyhub import MOUSE, WATCH
from tests.test_web_e2e import PageInChrome

JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "web", "static", "js")
DRAWN = ("chathead.js",)   # the files whose nodes are built for parts.js

# a place of its own over the page, with buttons of 40 px one under another; row(key, text, attrs) is a part of one button; __ran — what was pressed
SCRATCH = """
import('/static/js/parts.js').then((P) => { window.P = P; window.__ran = []; window.__made = [];
  const host = window.host = document.createElement('div');
  host.style.cssText = 'position: fixed; z-index: 99999; top: 0; left: 0; width: 300px; background: #fff';
  document.documentElement.append(host);
  window.row = (key, text, more = {}) => P.part(key, { key, text, ...more }, (f) => { __made.push(f.key);
    const b = document.createElement('button'), i = document.createElement('i'); b.style.cssText = 'display: block; height: 40px; width: 300px';
    i.textContent = f.text; b.append(i, ' tail'); if (f.title) b.title = f.title; if (f.off) b.disabled = true;
    return P.on(b, 'click', f.act || f.key, (n) => { __ran.push([f.act || f.key, f.text, n === document.querySelector('[data-now]') || n.isConnected]); }); });
  window.draw = (...parts) => P.drawParts(host, parts);
  window.at = (i) => host.children[i];
  window.took = []; new MutationObserver((l) => { for (const m of l) for (const n of m.removedNodes) if (n.nodeType === 1) took.push(n.textContent); }).observe(host, { childList: true });
}); 1"""


class Parts(PageInChrome):
    CHROME_FLAGS = MOUSE

    def scratch(self, *steps):
        self.ev("session.requested", "maps", session_id="s-m", cwd="/w")
        self.ev("session.started", "maps", session_id="s-m")
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": "!!document.querySelector('main > .head h2')", "ms": 15000},
                         {"eval": SCRATCH}, {"until": "!!window.took", "ms": 8000}, *steps)
        return {k: v["eval"] for k, v in got.items()}

    def test_the_same_facts_build_nothing_and_a_change_goes_into_the_standing_node(self):
        got = self.scratch({"eval": "draw(row('a', 'one'), row('b', 'two')), window.was = [at(0), at(1), at(0).firstChild], __made.length = 0, 1"},
                           ("same", {"eval": "(draw(row('a', 'one'), row('b', 'two')), [__made, at(0) === was[0], at(1) === was[1]])"}),
                           ("one", {"eval": "(draw(row('a', 'one more', {title: 'hint', off: true}), row('b', 'two')), "
                                            "[__made, at(0) === was[0], at(0).firstChild === was[2], at(0).textContent, at(0).title, at(0).disabled, at(1) === was[1]])"}),
                           ("back", {"eval": "(draw(row('a', 'one'), row('b', 'two')), [at(0).hasAttribute('title'), at(0).disabled])"}),
                           ("act", {"eval": "(draw(row('a', 'three'), row('b', 'two')), at(0).click(), at(1).click(), __ran)"}))
        self.assertEqual(got["same"], [[], True, True])
        self.assertEqual(got["one"], [["a"], True, True, "one more tail", "hint", True, True])
        self.assertEqual(got["back"], [False, False])
        self.assertEqual(got["act"], [["a", "three", True], ["b", "two", True]])   # what the button does now, on the node of the page

    def test_a_press_does_what_was_pressed_or_nothing_when_the_set_changes_under_it(self):
        # the first of three goes away between the press and the release: the second one comes to its place under the mouse
        got = self.scratch({"eval": "draw(row('a', 'A'), row('b', 'B'), row('c', 'C')), at(1).id = 'mid', 1"},
                           {"mdown": "#mid"}, {"eval": "draw(row('b', 'B2'), row('c', 'C')), 1"}, {"drop": 1}, ("shifted", {"eval": "__ran.splice(0)"}),
                           # another action comes where the pressed one stood, in a list the builder puts in as one part
                           {"eval": "window.two = (x) => P.part('two', x, (f) => f.map((k) => { const b = document.createElement('button'); b.style.cssText = 'display: block; height: 40px; width: 300px';"
                                    " b.textContent = 'same words'; return P.on(b, 'click', k, () => __ran.push(k)); })); draw(two(['x', 'y'])), at(0).id = 'top', 1"},
                           {"mdown": "#top"}, {"eval": "draw(two(['y', 'z'])), 1"}, {"drop": 1}, ("other", {"eval": "__ran.splice(0)"}),
                           {"eval": "draw(two(['y', 'z'])), at(0).id = 'top', 1"},
                           {"mdown": "#top"}, {"eval": "draw(two(['y', 'q'])), 1"}, {"drop": 1}, ("stays", {"eval": "__ran.splice(0)"}))
        self.assertIn(got["shifted"], ([], [["b", "B2", True]]), "the neighbour's action ran")
        self.assertEqual(got["other"], [], "a button that came to the place of the pressed one ran")
        self.assertEqual(got["stays"], ["y"])

    def test_the_element_under_the_mouse_and_the_one_with_the_focus_do_not_move(self):
        abc = "draw(row('a', 'A'), row('b', 'B'), row('c', 'C')), at(1).id = 'mid', 1"
        cba = "(took.length = 0, draw(row('c', 'C'), row('b', 'B'), row('a', 'A')), 1)"
        look = "[took.splice(0).filter((x) => x.startsWith('B')).length, document.querySelector('#mid').matches(':hover'), document.activeElement?.id, host.textContent]"
        got = self.scratch({"eval": abc}, {"hover": "#mid"}, {"eval": cba}, {"sleep": 50}, ("mouse", {"eval": look}),
                           {"rest": "[900, 500]"}, {"eval": abc}, {"eval": "document.querySelector('#mid').focus(), 1"}, {"eval": cba}, {"sleep": 50}, ("focus", {"eval": look}))
        self.assertEqual(got["mouse"][:2], [0, True])
        self.assertEqual(got["mouse"][3], "C tailB tailA tail")
        self.assertEqual((got["focus"][0], got["focus"][2]), (0, "mid"))

    def test_a_themes_marks_stay_on_what_did_not_change_and_go_from_what_did(self):
        got = self.scratch({"eval": "draw(row('a', 'A', {title: 'tip'}), row('b', 'B')), took.length = 0, "
                                    "at(0).dataset.cleanX = '1', at(1).dataset.cleanX = '1', at(1).firstChild.dataset.cleanX = '1', at(1).classList.add('clean-y'), "
                                    # the theme's own node between them, and the core's word put into an element of the theme's
                                    "window.mine = Object.assign(document.createElement('u'), {__stays: true}), at(0).after(mine), 1"},
                           ("other", {"eval": "(draw(row('a', 'A', {title: 'new tip'}), row('b', 'B')), window.b = at(2), [at(0).dataset.cleanX, at(0).title, at(1) === mine, b.dataset.cleanX, b.className])"}),
                           ("inside", {"eval": "(draw(row('a', 'A', {title: 'new tip'}), row('b', 'B2')), [at(2) === b, b.dataset.cleanX, b.firstChild.dataset.cleanX ?? null, b.textContent])"}),
                           ("rewritten", {"eval": "(b.firstChild.innerHTML = '<b>theirs</b>', b.firstChild.dataset.cleanX = '2', draw(row('a', 'A', {title: 'new tip'}), row('b', 'B3')), "
                                                  "[at(2) === b, b.textContent, b.firstChild.children.length, b.firstChild.dataset.cleanX ?? null, took.length])"}))
        self.assertEqual(got["other"], [None, "new tip", True, "1", "clean-y"])
        self.assertEqual(got["inside"], [True, "1", None, "B2 tail"])       # the words of the inner element changed, not of the button
        self.assertEqual(got["rewritten"], [True, "B3 tail", 0, None, 0])

    def test_a_given_node_is_never_taken_out_and_another_look_puts_the_parts_in_anew(self):
        got = self.scratch({"eval": "window.g = Object.assign(document.createElement('div'), {textContent: 'plugin'}), draw(row('a', 'A'), P.given('g', [g]), row('b', 'B')), took.length = 0, window.a = at(0), 1"},
                           ("kept", {"eval": "(draw(row('n', 'N'), P.given('g', [g]), row('b', 'B')), [host.textContent, at(1) === g])"}),
                           {"sleep": 50}, ("gone", {"eval": "took.splice(0)"}),
                           ("look", {"eval": "(window.b = at(2), dispatchEvent(new Event('hub-theme')), draw(row('n', 'N'), P.given('g', [g]), row('b', 'B')), [at(1) === g, at(2) === b, at(2).textContent])"}),
                           ("two", {"eval": "(() => { try { draw(row('a', 'A'), row('a', 'B')); return 'drawn'; } catch (e) { return String(e.message); } })()"}))
        self.assertEqual(got["kept"], ["N tailpluginB tail", True])
        self.assertEqual(got["gone"], ["A tail"])
        self.assertEqual(got["look"], [True, False, "B tail"])
        self.assertIn("one key: a", got["two"])

    def test_an_action_in_a_part_goes_through_on(self):
        # a listener put on a node by hand stays with the build it was made in: the standing node would do what it did before
        for name in DRAWN:
            with open(os.path.join(JS, name), encoding="utf-8") as f:
                code = f.read()
            self.assertNotIn("addEventListener(", code, name)
            self.assertNotRegex(code, r"\.on(click|keydown|input|change)\s*=", name)


class Header(PageInChrome):
    CHROME_FLAGS = MOUSE

    def test_stop_pressed_across_redraws_stops_the_open_session_once(self):
        for name in ("maps", "docs"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w")
            self.ev("session.started", name, session_id=f"s-{name}")
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        self.settle()
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": "!!document.querySelector('.head .stop-turn')", "ms": 15000},
                         {"eval": WATCH + "; window.__steady.ready.then(() => { window.__ok = 1; }); window.__sent = []; const f = window.fetch; "
                                          "window.fetch = (u, o) => (o?.method === 'POST' ? (__sent.push([String(u), JSON.parse(o.body).session]), new Promise(() => {})) : f(u, o)); 1"},
                         {"until": "window.__ok === 1"}, {"eval": "window.btn = document.querySelector('.head .stop-turn'), 1"}, {"mdown": ".head .stop-turn"},
                         # drawn at once, past the hold of a press (state.js pressing): the parts must stand by themselves
                         {"eval": "import('/static/js/state.js').then((m) => { for (const k of ['own', 'another', 'minute']) { __steady.EVENTS[k](); m.render(); } window.__drew = 1; }), 1"},
                         {"until": "window.__drew === 1"}, {"drop": 1}, {"sleep": 200},
                         ("sent", {"eval": "[__sent, btn.isConnected, btn.disabled]"}))
        self.assertEqual(got["sent"]["eval"], [[["/api/interrupt", "maps"]], True, True])

    def test_only_the_part_whose_facts_changed_is_built(self):
        self.picking_board(parallel=3)
        self.ev("schedule.set", "maps-1", session="maps", every="1h", prompt="Walk the pier", channel="cli", owner=True)
        self.settle()
        change = ("(() => { const S = __S; S.snap = {...S.snap, sessions: S.snap.sessions.map((s) => s.name === 'maps' ? {...s, %s} : s)}; __P.builtParts(); __m.render(); return __P.builtParts(); })()")
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": "!!document.querySelector('.head .chip.sched')", "ms": 15000},
                         {"eval": "Promise.all([import('/static/js/state.js'), import('/static/js/parts.js')]).then(([m, P]) => { window.__m = m; window.__S = m.S; window.__P = P; }), 1"},
                         {"until": "!!window.__P"}, ("nothing", {"eval": change % "gist: 'more'"}), ("state", {"eval": change % "state: 'busy', status: 'working'"}),
                         ("folder", {"eval": change % "minihub_dirty: 'uncommitted changes'"}))
        self.assertEqual(got["nothing"]["eval"], [])
        self.assertEqual(sorted(got["state"]["eval"]), ["meta", "pill", "stop-turn"])   # meta: a session at work is not asked what it waits for
        self.assertEqual(got["folder"]["eval"], ["meta"])

    def test_asking_a_silent_board_again_after_an_error_says_the_buttons_own_words(self):
        self.picking_board()
        ask = "document.querySelector('.head .dir-recap button')"
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": f"!!{ask}", "ms": 15000},
                         {"eval": "window.fetch = ((f) => (u, o) => (o?.method === 'POST' ? new Promise((r) => { window.answer = (x) => r(new Response(JSON.stringify(x), {status: 400})); }) : f(u, o)))(window.fetch), 1"},
                         ("own", {"eval": f"{ask}.textContent"}), {"eval": f"{ask}.click(), 1"}, {"until": "!!window.answer"}, {"eval": "answer({error: 'no way'}), window.answer = null, 1"},
                         ("failed", {"until": f"{ask}.textContent.includes('no way') && !{ask}.disabled"}), {"eval": f"{ask}.click(), 1"},
                         ("again", {"eval": f"[{ask}.textContent, {ask}.disabled]"}))
        self.assertTrue(got["failed"]["until"])
        self.assertEqual(got["again"]["eval"], [got["own"]["eval"], True])


def load_tests(loader, standard, pattern):
    """Only its own tests: the classes inherit the page's whole suite, which runs in tests.test_web_e2e."""
    return unittest.TestSuite(c(n) for c in (Parts, Header) for n in c.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
