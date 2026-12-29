"""The menus of the page (static/js/menu.js, menurows.js) while the hub works and snapshots keep coming: the item under a still
mouse stays the same node with the same fill, a press that lasts across a snapshot is a click, an item does its own action and
never a neighbour's that has come to its place, the focus and a theme's marks in the menu stay. In Classic and in Clean."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import threading
import unittest
from unittest import mock

from tests import test_web_e2e as E

MORE = (".head .menu-btn", '.head .menu .menu-item[role="menuitem"]')
LEVEL = (".stat-mod .menu-btn", ".stat-mod .menu-sub .menu-item")
MODEL = (".stat-mod .menu-btn", ".stat-mod .menu-list .menu-item")
WORKERS = (".stat-par .menu-btn", ".stat-par .menu .menu-item")
FINE = "--blink-settings=primaryHoverType=2,availableHoverTypes=2,primaryPointerType=4,availablePointerTypes=4"
# every frame: is the item the same node, has it the fill it had when the mouse came to rest on it
WATCH = """(() => { const sel = %s, first = document.querySelector(sel), bg = (n) => getComputedStyle(n).backgroundColor;
  const r = window.__rec = { frames: 0, swapped: 0, off: 0, draws: 0, want: bg(first) };
  new MutationObserver(() => { r.draws++; }).observe(document.querySelector('main .feed'), { childList: true, subtree: true, characterData: true });
  const step = () => { const n = document.querySelector(sel); r.frames++; if (n !== first) r.swapped++; if (!n || bg(n) !== r.want) r.off++;
    if (!window.__stop) requestAnimationFrame(step); }; requestAnimationFrame(step); return 1; })()"""
# a menu of the test's own, by the page's module: draw(names) — the page asks for it with these items, each says which draw it is of
OWN = """(() => { window.__did = []; const url = performance.getEntriesByType('resource').map((e) => e.name).find((n) => n.endsWith('/js/menu.js'));
  import(url).then((m) => { let turn = 0; const host = document.createElement('div'); host.style.cssText = 'position:fixed;top:120px;left:420px;z-index:9999';
    document.body.append(host);
    window.__draw = (names) => { const n = ++turn, w = m.moreMenu('probe', names.map((label) => ({ label, onClick: () => __did.push(label + ' ' + n) })), 'Probe');
      if (w.parentNode !== host) host.replaceChildren(w); return 1; };
    window.__item = (label) => [...host.querySelectorAll('.menu-item')].find((b) => b.textContent === label);
    __draw(['Files', 'Tools', 'Sleep']); host.querySelector('.menu-btn').click(); __draw(['Files', 'Tools', 'Sleep']);
    __item('Tools').id = 'held'; window.__own = true; }); return 1; })()"""


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class MenusStay(E.PageInChrome):
    CHROME_FLAGS = (FINE,)   # a mouse whatever the machine reports: Clean's fill is under (hover: hover) and (pointer: fine)

    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub-lang.json")
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump({"language": "en", "critic": {"enabled": True}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        self.picking_board(parallel=3)
        self.ev("turn.result", "maps", text="ok", context=50000)
        self.settle()

    def pulse(self, every=0.4):
        """The session works: a new line and a new size of its conversation (the row of the model's menu shows it) each time."""
        stop = threading.Event()

        def run():
            n = 0
            while not stop.wait(every):
                n += 1
                self.ev("turn.result", "maps", text=f"step {n}", context=50000 + n * 1700)
        worker = threading.Thread(target=run, daemon=True)
        worker.start()
        self.addCleanup(worker.join)
        self.addCleanup(stop.set)

    def chat(self, look, *steps, size=None):
        head = [{"go": "about:blank", "look": None}, {"local": {"hub.theme": json.dumps({"id": look})}}, *([{"size": size}] if size else []),
                {"go": f"http://127.0.0.1:{self.port}/#/s/maps", "look": None},
                {"until": "!!document.querySelector('.head .menu-btn') && !!document.querySelector('.stat-mod .menu-btn')", "ms": 10000}]
        got = self.page(*head, *steps)
        self.assertTrue(got[len(head) - 1]["until"], got)
        return got[len(head):]

    def opened(self, menu):
        return [{"mclick": menu[0]}, {"until": f"!!document.querySelector({json.dumps(menu[1])})", "ms": 5000}, {"sleep": 300}]

    def test_the_item_under_a_still_mouse_stays_in_classic(self):
        self.still_mouse("core:classic")

    def test_the_item_under_a_still_mouse_stays_in_clean_light(self):
        self.still_mouse("core:clean-light")

    def test_the_item_under_a_still_mouse_stays_in_clean_dark(self):
        self.still_mouse("core:clean-dark")

    def still_mouse(self, look):
        """The same node with the same fill in every frame while snapshots come."""
        self.pulse()
        for menu in (MORE, LEVEL, MODEL, WORKERS):
            with self.subTest(item=menu[1]):
                idle = f"getComputedStyle(document.querySelector({json.dumps(menu[1])})).backgroundColor"
                got = self.chat(look, *self.opened(menu), {"hover": menu[0]}, {"sleep": 300}, {"eval": idle}, {"hover": menu[1]}, {"sleep": 400},
                                {"eval": WATCH % json.dumps(menu[1])}, {"until": "window.__rec.draws >= 4 && window.__rec.frames > 60", "ms": 15000},
                                {"eval": "window.__stop = true, window.__rec"})
                rec = got[-1]["eval"]
                self.assertTrue(got[-2]["until"], rec)   # snapshots came while the mouse stood
                self.assertNotEqual(got[5]["eval"], rec["want"], "no fill under the mouse: nothing was tested")
                self.assertEqual((rec["swapped"], rec["off"]), (0, 0), rec)

    def test_a_press_that_lasts_across_snapshots_is_a_click(self):
        # the page holds its redraw for 3 s under a pressed button; a longer press met it, and the item was another node at the release
        self.pulse()
        kit = "[...document.querySelectorAll('.head .menu .menu-item')].find((b) => b.textContent === 'Skills and MCP')"
        got = self.chat("core:clean-dark", *self.opened(MORE), {"eval": f"({kit}.id = 'held', 1)"}, {"mdown": "#held"}, {"sleep": 4200}, {"drop": 1},
                        {"until": "location.hash === '#/kit/maps'", "ms": 3000})
        self.assertTrue(got[-1]["until"], got)

    def test_an_item_does_its_own_action_of_the_last_draw_and_never_a_neighbours(self):
        at = ("(() => { const r = document.getElementById('held').getBoundingClientRect(); window.__at = [r.x + r.width / 2, r.y + r.height / 2];"
              " window.__node = document.getElementById('held'); return 1; })()")
        under = "document.elementFromPoint(...window.__at)?.closest('.menu-item')?.textContent || null"
        for names, lies, did, own in ((["Files", "Tools", "Sleep", "Remove"], "Tools", ["Tools 3"], ["Tools 3"]),   # one more below: the pressed one, its last action
                                      (["Stop", "Files", "Tools", "Sleep"], "Files", [], ["Tools 3"]),   # one above: another lies under the mouse now
                                      (["Files", "Sleep"], "Sleep", [], [])):                               # the pressed one has gone
            with self.subTest(items=names):
                got = self.chat("core:clean-dark", {"eval": OWN}, {"until": "window.__own", "ms": 5000}, {"sleep": 300}, {"eval": at}, {"mdown": "#held"},
                                {"eval": f"__draw({json.dumps(names)})"}, {"sleep": 100}, {"eval": under}, {"drop": 1}, {"sleep": 200},
                                {"eval": "window.__did.splice(0)"},
                                # the same said to the node itself, as a reader's or a keyboard's press does
                                {"eval": "(window.__node.click(), window.__did.splice(0))"})
                self.assertEqual(got[7]["eval"], lies, got)
                self.assertEqual((got[10]["eval"], got[11]["eval"]), (did, own), got)

    def test_the_focus_the_arrows_and_the_themes_marks_stay_across_snapshots(self):
        self.pulse()
        mark = ("(() => { const all = [...document.querySelectorAll('.head .menu .menu-item')]; window.__all = all; window.__f = document.activeElement;"
                " return [all.length, window.__f.classList.contains('menu-item')]; })()")
        kept = ("(() => { const all = [...document.querySelectorAll('.head .menu .menu-item')]; return [all.length === window.__all.length"
                " && all.every((n, i) => n === window.__all[i]), document.activeElement === window.__f, all.map((n) => n.textContent)]; })()")
        for look, size in (("core:clean-dark", None), ("core:clean-dark", [390, 800]), ("core:classic", [390, 800])):
            with self.subTest(look=look, size=size):
                got = self.chat(look, *self.opened(MORE), {"key": "ArrowDown"}, {"eval": mark}, {"eval": WATCH % json.dumps(MORE[1])},
                                {"until": "window.__rec.draws >= 4", "ms": 15000}, {"eval": kept}, {"key": "Escape"},
                                {"until": "!document.querySelector('.head .menu') && document.activeElement?.matches('.head .menu-btn')", "ms": 3000}, size=size)
                self.assertTrue(got[4]["eval"][1], got)
                self.assertEqual(got[7]["eval"][:2], [True, True], got)
                self.assertTrue(got[-1]["until"], got)   # Esc closes it and gives the focus to its button

    def test_the_critics_menu_in_settings_opens_after_a_change_of_the_look(self):
        # its block is not drawn anew when only the menu changed: a menu made new for another look was dropped, the button was dead
        button, items = ".critic-pick .menu-btn", "document.querySelectorAll('.critic-pick .menu .menu-item').length > 2"
        opens = [{"mclick": button}, {"until": items, "ms": 4000}, {"key": "Escape"}, {"until": "!document.querySelector('.critic-pick .menu')", "ms": 4000}]
        got = self.page({"go": f"http://127.0.0.1:{self.port}/#/settings/accounts"}, {"until": f"!!document.querySelector('{button}')", "ms": 10000}, {"sleep": 500}, *opens,
                        {"eval": "(document.documentElement.classList.add('th-probe'), 1)"}, *opens,
                        # and after the tab was away from the page
                        {"eval": "(location.hash = '#/settings/theme', 1)"}, {"until": f"!document.querySelector('{button}')", "ms": 4000},
                        {"eval": "(location.hash = '#/settings/accounts', 1)"}, {"until": f"!!document.querySelector('{button}')", "ms": 4000}, {"sleep": 500}, *opens)
        self.assertEqual([x["until"] for x in got if "until" in x], ["true"] * 9 if got[1]["until"] == "true" else [True] * 9, got)

    def test_a_changed_item_is_drawn_anew_alone(self):
        rows = "[...document.querySelectorAll('.stat-par .menu .menu-item')]"
        got = self.chat("core:classic", *self.opened(WORKERS), {"eval": f"(window.__was = {rows}, 1)"})
        self.assertEqual(got[-1]["eval"], 1)
        self.ev("session.parallel_set", "maps", n=2, channel="cli", owner=True)
        got = self.page({"until": f"{rows}.filter((b) => b.getAttribute('aria-checked') === 'true').map((b) => b.textContent).join() === '2 executors'", "ms": 8000},
                        {"eval": f"{rows}.filter((b, i) => b !== window.__was[i]).map((b) => b.textContent)"})
        self.assertTrue(got[0]["until"], got)
        self.assertEqual(got[1]["eval"], ["Default (3)", "2 executors"])   # the tick went from one to the other


def load_tests(loader, tests, pattern):
    return unittest.TestSuite(MenusStay(n) for n in vars(MenusStay) if n.startswith("test_"))


if __name__ == "__main__":
    unittest.main()
