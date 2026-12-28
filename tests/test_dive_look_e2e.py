"""The plate of voice control in Chrome (spec d4041261; cloud.js and why.js of the bundled plugin "dive"): it lies
over the page and moves nothing there, starts from the ☰ menu, a cross takes it away. The strip before it pushed the whole
page down, and the words printed as they were said looked like a request to read them."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from tests import test_dive_e2e as D
from tests import test_web_e2e as E

SHOTS = os.environ.get("HUB_TEST_SHOTS")
js, MODE, LINE = D.js, D.MODE, D.LINE
# the places and sizes of what the page is made of
PAGE = """JSON.stringify(['.app', '.app > aside', '#list', '#main', '#main > .head', '#main > .feed', 'form.composer'].map((q) => { const n = document.querySelector(q), r = n?.getBoundingClientRect();
  return r && [r.x, r.y, r.width, r.height]; }).concat(document.documentElement.scrollWidth, document.documentElement.scrollHeight))"""
# what the plate lies on of the things it must not cover, and whether it is on the screen whole
OVER = """(() => { const c = document.querySelector('.dive-cloud').getBoundingClientRect();
  const hit = [...document.querySelectorAll('#main > .head, #main > .dock, form.composer, #main .card')].filter((n) => n.offsetWidth).filter((n) => { const r = n.getBoundingClientRect();
    return r.left < c.right - 0.5 && c.left < r.right - 0.5 && r.top < c.bottom - 0.5 && c.top < r.bottom - 0.5; }).map((n) => n.className || n.id);
  return hit.concat(c.left < 0 || c.top < 0 || c.right > innerWidth || c.bottom > innerHeight ? ['off the screen'] : []); })()"""
PLACED = {"until": "!!document.querySelector('.dive-cloud')", "ms": 8000}
LOOKS = [(theme, w, h) for theme in ("clean", "classic") for w, h in ((1300, 820), (900, 700), (390, 844))]


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Look(D.Dive):
    """The page of D.Dive with another set of tests."""

    def off(self, name="design"):
        return self.at(name)[:-1]   # the page is up, the mode is not on yet

    def theme(self, theme, w, h):
        return [{"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, {"size": [w, h]}]

    def ask(self, name):
        self.ev("turn.started", name, marker=None, prompt_head="x")
        self.ev("permission.requested", name, id="q1", tool="AskUserQuestion", input={"questions": [
            {"question": "Which size of the tiles?", "header": "Tiles", "options": [{"label": "256", "description": "as now"}, {"label": "512", "description": "sharper"}]}]})

    def test_the_page_stays_as_it_was_and_nothing_of_it_is_covered(self):
        for theme, w, h in LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*self.theme(theme, w, h), *self.off("billing"), {"sleep": 400}, {"eval": PAGE}, js("D.turn(true)"), PLACED, {"sleep": 300}, {"eval": f"[{PAGE}, {OVER}]"},
                                *self.shot(f"on-{theme}-{w}"), js("D.runner.start([D.acts.write('billing', 'check the refunds'), D.acts.scroll('end')])"), {"sleep": 150},
                                {"eval": f"[{PAGE}, {OVER}]"}, *self.shot(f"acting-{theme}-{w}"), js("D.stop()"), {"sleep": 300}, {"eval": f"[{PAGE}, {OVER}]"}, *self.shot(f"stopped-{theme}-{w}"),
                                js("D.turn(false)"), {"eval": f"[{PAGE}, []]"})
                before, *after = [g["eval"] for g in got if isinstance(g.get("eval"), (str, list))]
                self.assertEqual(after, [[before, []]] * 4)

    def test_a_card_is_never_under_the_plate(self):
        self.ask("billing")
        for theme, w, h in LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*self.theme(theme, w, h), *self.at("billing"), {"until": "!!document.querySelector('#main .card')", "ms": 5000}, PLACED, {"sleep": 700}, {"eval": OVER}, *self.shot(f"card-{theme}-{w}"))
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[]])

    def test_it_starts_from_the_menu_and_the_cross_takes_it_away(self):
        real = "import('/ext/dive/main.js').then((m) => { window.R = m.dive; })"
        state = "[document.querySelector('.live-nav').getAttribute('aria-pressed'), R.on, !!document.querySelector('.dive'), document.documentElement.classList.contains('dive-on')]"
        # the browser here has no microphone to give: the start waits, and the cross is pressed meanwhile
        got = self.page(*self.off(), js(real), {"until": "!!window.R", "ms": 8000}, js("navigator.mediaDevices.getUserMedia = () => new Promise(() => {})"), {"eval": "document.querySelectorAll('form.composer .live-key').length"},
                        {"eval": state}, {"mclick": "#navmenu"}, {"mclick": ".live-nav"}, PLACED, {"eval": state}, {"eval": "document.getElementById('nav-extra').hidden"},
                        {"mclick": ".dive-off"}, {"eval": state}, {"mclick": "#navmenu"}, {"mclick": ".live-nav"}, {"mclick": "#navmenu"}, {"mclick": ".live-nav"}, {"eval": state})
        said = [g["eval"] for g in got if "eval" in g]
        off, on = ["false", False, False, False], ["true", True, True, True]
        self.assertEqual([x for x in said if isinstance(x, list)], [off, on, off, off])   # the same item turns it off too
        self.assertEqual([x for x in said if x is True or x == 0], [0, True])   # no button in the field; the menu closed by itself

    def test_the_cross_works_while_the_hub_acts(self):
        got = self.page(*self.at(), PLACED, js("D.runner.start([D.acts.open('billing'), D.acts.write('billing', 'x')])"), {"mclick": ".dive-off"},
                        {"eval": "[D.on, !!document.querySelector('.dive')]"}, {"sleep": 700}, {"eval": "location.hash"})
        self.assertEqual((got[-3]["eval"], got[-1]["eval"]), ([False, False], "#/s/design"))

    def test_what_is_said_is_not_printed(self):
        got = self.page(*self.at(), js("(D.hear.speech(true), D.hear.live('mum I will call you back'))"), {"eval": f"[{MODE}, {LINE}]"},
                        js("(D.hear.speech(false), D.hear.final('mum I will call you back'))"), {"eval": f"[{MODE}, {LINE}]"}, js("plan(['ignore', '', ''])"), {"eval": f"[{MODE}, {LINE}]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [["listening", "Listening|"], ["thinking", "Deciding|"], ["answer", "I took that as not for me|Do it"]])

    def test_the_examples_come_once_and_then_by_the_question_mark(self):
        hint = "document.querySelector('.dive-hint').hidden"
        got = self.page(*self.off(), js("localStorage.removeItem('hub.dive.hinted')"), js("D.turn(true)"), PLACED, {"eval": f"[{hint}]"}, js("(D.turn(false), D.turn(true))"), PLACED,
                        {"eval": f"[{hint}]"}, {"mclick": ".dive-help"}, {"eval": f"[{hint}]"}, js("D.runner.start([D.acts.open('billing')])"), {"eval": f"[{hint}]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[False], [True], [False], [True]])

    def test_the_reason_it_is_off_says_what_to_press_and_esc_is_the_pages_again(self):
        got = self.page(*self.at(), js("D.turn(false, 'mic_denied')"), PLACED, {"sleep": 400}, {"eval": f"[{MODE}, {LINE}, document.documentElement.classList.contains('dive-on')]"}, *self.shot("denied"),
                        {"mclick": ".dive-press"}, {"eval": "[D.on]"}, js("D.turn(false, 'no_wall')"), PLACED, {"eval": "[document.querySelectorAll('.dive-press').length]"},
                        {"mclick": ".dive-off"}, {"eval": "[D.on, !!document.querySelector('.dive')]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)],
                         [["off", "The browser gives this page no microphone|Allow it next to the page's address Turn on again", False], [True], [0], [False, False]])

    def test_the_press_of_a_reason_is_whole_on_a_phone(self):
        # cut off with the second line of the text, "Turn on again" was not there at all
        got = self.page({"size": [390, 844]}, *self.at(), js("D.turn(false, 'mic_denied')"), PLACED, {"sleep": 200},
                        {"eval": "(() => { const b = document.querySelector('.dive-press'), r = b.getBoundingClientRect(); return [document.elementFromPoint(r.x + 8, r.y + r.height / 2) === b]; })()"})
        self.assertEqual(got[-1]["eval"], [True])

    def test_the_wave_follows_the_voice(self):
        loud = """import('/ext/dive/cloud.js').then((m) => { window.C = m.createCloud({ el: D.hub.el, t: D.hub.t, onStop() {}, onClose() {}, onName() {} });
          C.on(); C.show({ mode: 'listening', word: 'x', sign: 'wave', line: '', more: '' }); })"""
        bars = "[C.root.hasAttribute('data-hear'), C.root.querySelector('.dive-sign > b:nth-child(2)').getBoundingClientRect().height > 10]"
        got = self.page(*self.off(), js(loud), {"until": "!!window.C", "ms": 3000}, {"sleep": 200}, {"eval": bars}, js("C.level(0.1)"), {"sleep": 200}, {"eval": bars}, js("C.level(0)"), {"sleep": 900}, {"eval": bars})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[False, False], [True, True], [False, False]])

    def test_over_a_modal_window_the_plate_takes_the_press(self):
        for theme, w, h in LOOKS:
            with self.subTest(f"{theme} {w}"):
                got = self.page(*self.theme(theme, w, h), *self.at(), PLACED, js("document.getElementById('confirm-dlg').showModal()"), {"sleep": 500},
                                {"eval": "(() => { const r = document.querySelector('.dive-off').getBoundingClientRect(); return [!!document.elementFromPoint(r.x + 16, r.y + 16)?.closest('.dive-off')]; })()"},
                                js("document.getElementById('confirm-dlg').close()"), {"sleep": 100}, {"eval": "[document.querySelector('.dive').parentNode === document.body]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[True], [True]])

    def test_in_the_phone_app_it_keeps_off_the_status_bar(self):
        app = "Object.defineProperty(navigator, 'userAgent', { configurable: true, get: () => 'Mozilla/5.0 (iPhone) AgentsHub/1.0 (iOS) AgentsHubSwitch/1' });"
        for name in ("billing", ""):   # a session, the list of sessions
            with self.subTest(name or "list"):
                steps = [{**x, "init": app} if x.get("go", "about:blank") != "about:blank" else x for x in self.at(name)]
                if not name:
                    steps = [{**x, "go": x["go"].split("#")[0] + "#/"} if x.get("go", "about:blank") != "about:blank" else x for x in steps]
                got = self.page({"size": [390, 844]}, {"safe": {"top": 47, "bottom": 34}}, *steps, PLACED, {"sleep": 400}, {"eval": OVER}, *self.shot(f"app-{name or 'list'}"),
                                {"eval": "(() => { const r = document.querySelector('.dive-cloud').getBoundingClientRect(); return [r.top >= 47, r.bottom <= 844 - 34]; })()"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[], [True, True]])

    def test_a_change_of_the_session_does_not_dissolve_over_the_plate(self):
        # main dissolves as a layer of its own (html.vt-pane): the plate vanished under it at every "open billing"
        got = self.page(*self.at(), PLACED, js("document.documentElement.classList.add('vt-pane')"),
                        {"eval": "[getComputedStyle(document.getElementById('main')).viewTransitionName, getComputedStyle(document.querySelector('.dive')).viewTransitionName]"})
        self.assertEqual(got[-1]["eval"], ["pane", "dive"])

    def test_on_other_pages_it_keeps_off_what_can_be_pressed(self):
        free = """(() => { const c = document.querySelector('.dive-cloud').getBoundingClientRect(), hit = [];
          const look = (doc, dx, dy) => { for (const n of doc.querySelectorAll('button, input, select, a[href]')) { const r = n.getBoundingClientRect();
            if (n.closest('.dive') || !n.offsetWidth || !n.checkVisibility() || n.closest('#list')) continue;
            if (r.left + dx < c.right && c.left < r.right + dx && r.top + dy < c.bottom && c.top < r.bottom + dy) hit.push(n.outerHTML.slice(0, 80)); } };
          look(document, 0, 0); for (const f of document.querySelectorAll('iframe')) { const r = f.getBoundingClientRect(); if (r.width) look(f.contentDocument, r.x, r.y); } return hit; })()"""
        for theme, w, h in (("clean", 1300, 820), ("clean", 1024, 820), ("clean", 390, 844), ("classic", 1300, 820), ("classic", 390, 844)):
            with self.subTest(f"{theme} {w}"):
                pages = [x for hsh in ("settings/general", "settings/theme", "schedule", "x/files", "") for x in (js(f"location.hash = '#/{hsh}'"), {"sleep": 1200}, {"eval": free})]
                got = self.page(*self.theme(theme, w, h), *self.at(), PLACED, *pages)
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[]] * 5)

    def shot(self, name):
        return [{"shot": os.path.join(SHOTS, f"plate-{name}.png")}] if SHOTS else []


def load_tests(loader, _standard, _pattern):
    # the tests of the page this class stands on are run in their own file
    names = [n for n in loader.getTestCaseNames(Look) if n in vars(Look)]
    return unittest.TestSuite(Look(n) for n in names)


if __name__ == "__main__":
    unittest.main()
