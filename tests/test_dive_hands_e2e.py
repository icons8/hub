"""Voice control does on the page what a hand does (spec d4704025, line 71): folds, chooses, writes, opens a row's menu, scrolls
to a place, changes the settings that can be put back - and what is dangerous it only shows (modules/web/bundled/dive/deeds.js,
travel.js, guard.js, rights.js). The model's lines are given as it would write them; the writes of the page are kept, not sent."""
import tests  # noqa: F401 - keep the machine's settings out
import json
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

js, said, NOTE = D.js, D.said, D.NOTE
# what the page wants to write, and what it is told: each is taken
KEEP = js("""(window.wrote = [], window.f0 = window.fetch, window.fetch = (u, o) => { const p = new URL(u?.url || u, location.href).pathname;
  if ((o?.method || 'GET') === 'GET' || /send|seen|hold|paths/.test(p)) return f0(u, o); wrote.push([p, JSON.parse(o.body || '{}')]); return Promise.resolve(new Response('{"ok": true}', { status: 200 })); })""")
DID = "(asked.length = 0, phrase('and'), line('ok'), sees.did)"
AIM = "(() => { const d = document.querySelector('.dive'), l = document.querySelector('.dive-light').getBoundingClientRect(); return d.hasAttribute('data-aim') ? [Math.round(l.x), Math.round(l.y), Math.round(l.width), Math.round(l.height)] : null; })()"
BOX = "((n) => { const r = n.getBoundingClientRect(); return [Math.round(r.x), Math.round(r.y), Math.round(r.width), Math.round(r.height)]; })"


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Hands(D.Dive):
    def at(self, name="design"):
        go = name if name.startswith("#") else f"#/s/{name}"
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/{go}"}, *D.UP, D.WIRE, KEEP, {"sleep": 500}]

    def does(self, where, *steps):
        """The answers of the eval steps that give a list."""
        return [g["eval"] for g in self.page(*self.at(where), *steps) if isinstance(g.get("eval"), list)]

    def after(self, text, *lines, wait=900):
        return [*said(text, *lines), {"sleep": wait}]

    def test_a_setting_is_changed_and_undo_puts_it_back(self):
        got = self.does("#/settings/general", *self.after("name it Lab", "type Hub name | Lab"), {"eval": f"[wrote.at(-1), {NOTE}]"}, *self.after("put it back", "undo"), {"eval": "[wrote.at(-1)[1].value, wrote.length]"},
                        *self.after("ten at once", "type Parallelism | 10"), {"eval": "[wrote.at(-1)]"},
                        *self.after("the clock of Paris", "choose Time zone | Europe/Paris"), {"eval": f"[wrote.at(-1), {NOTE}]"}, *self.after("undo it", "undo"), {"eval": "[wrote.at(-1)[1].key, wrote.at(-1)[1].value !== 'Europe/Paris']"})
        self.assertEqual(got[0][0], ["/api/settings/set", {"key": "title", "value": "Lab"}])
        self.assertIn("Filled in", got[0][1])
        self.assertEqual(got[1][1], 2)
        self.assertNotEqual(got[1][0], "Lab")
        self.assertEqual(got[2], [["/api/settings/set", {"key": "executors.parallel", "value": 10}]])
        self.assertEqual(got[3][0], ["/api/settings/set", {"key": "timezone", "value": "Europe/Paris"}])
        self.assertEqual(got[4], ["timezone", True])

    def test_a_switch_is_put_as_wanted_and_the_state_copied_from_the_screen_is_no_wish(self):
        # the model wrote the caption as the screen has it, "(off)" and all, and the page took it for "turn it off"
        switch = "[...document.querySelectorAll('input[type=checkbox]')].find((n) => n.closest('label')?.textContent.includes('Large pictures'))"
        got = self.does("#/settings/theme", {"eval": f"(window.sw = {switch}, [sw?.checked])"}, *self.after("show pictures large", "press Large pictures (off)"), {"eval": "[sw.checked]"},
                        *self.after("undo", "undo"), {"eval": "[sw.checked]"}, *self.after("off with it", "switch Large pictures | off"), {"eval": f"[sw.checked, {NOTE}]"}, {"eval": f"[...{DID}]"},
                        *self.after("on then", "switch Large pictures | on"), {"eval": "[sw.checked]"})
        self.assertEqual(got[:4], [[False], [True], [False], [False, "Nothing has changed|"]])
        self.assertEqual(got[4], ["switch Large pictures: it is so already, nothing was pressed"])
        self.assertEqual(got[5], [True])

    def test_what_is_dangerous_is_not_done_and_the_light_shows_it(self):
        # a switch of a setting that opens the hub: refused, it stands as it stood; a plugin's switch goes
        box = "[...document.querySelectorAll('input[type=checkbox]')].find((n) => /ask me/i.test(n.closest('label')?.textContent || ''))"
        got = self.does("#/settings/general", {"eval": f"(window.box = {box}, window.was = box.checked, [!!box])"}, *self.after("allow all", "press " + "Don't ask me"), {"eval": f"[wrote.length, box.checked === was, {NOTE}, !!{AIM}]"},
                        js("location.hash = '#/settings/plugins'"), {"sleep": 1500}, *self.after("no Flow", "switch flow | off"), {"eval": "[wrote]"})
        self.assertEqual(got[0], [True])
        self.assertEqual(got[1], [0, True, "Only your own press can do this|", True])
        self.assertEqual(got[2], [[["/api/plugins/toggle", {"name": "flow", "enabled": False}]]])

    def test_groups_of_the_list_fold_and_a_row_has_its_menu(self):
        head = "[...document.querySelectorAll('#list .sgroup-h')].find((n) => n.getClientRects().length)"
        got = self.does("design", js(f"(window.h = {head}, window.name_ = h.querySelector('.gt').textContent)"), {"eval": "[h.getAttribute('aria-expanded')]"}, js("(phrase('fold it'), line('fold ' + name_))"), {"sleep": 700},
                        {"eval": f"[{head}.getAttribute('aria-expanded'), {NOTE}.includes('Folded')]"}, *self.after("back", "undo"), {"eval": f"[{head}.getAttribute('aria-expanded')]"},
                        *self.after("the menu of maps", "menu maps"), {"eval": "[!!document.querySelector('.gpop'), document.querySelector('.gpop .gpop-t').textContent, D.screen.rows().flat(3).join(' ').includes('Move to')]"},
                        *self.after("close", "close"), {"eval": "[!!document.querySelector('.gpop')]"})
        self.assertEqual(got, [["true"], ["false", True], ["true"], [True, "maps", True], [False]])

    def test_scrolling_goes_to_a_place_a_little_or_in_the_list(self):
        for n in range(40):
            self.ev("session.said", "design", text=f"Step {n} of the plan is ready.\n\nIt took a while, and the next one is on its way.\n\nNothing else to tell.")
        feed = "document.querySelector('#main .feed')"
        got = self.does("design", {"until": f"{feed}.scrollHeight > {feed}.clientHeight * 2", "ms": 8000}, *self.after("the top", "scroll top"), {"eval": f"[{feed}.scrollTop]"}, *self.after("a bit down", "scroll down a little"), {"eval": f"[{feed}.scrollTop / {feed}.clientHeight]"},
                        *self.after("to the last answer", "scroll to the last answer"), {"eval": f"[(() => {{ const r = [...document.querySelectorAll('#main .feed .row.out')].at(-1).getBoundingClientRect(); return r.top > 0 && r.top < innerHeight; }})()]"},
                        *self.after("to step 20", "scroll to Step 20 of the plan"), {"eval": f"[(() => {{ const n = [...document.querySelectorAll('#main .feed .row.out')].find((x) => x.textContent.includes('Step 20 of')), r = n.getBoundingClientRect(); return r.top > 0 && r.top < innerHeight; }})()]"},
                        *self.after("nowhere", "scroll to the moon", wait=3500), {"eval": f"[asked.length > 0]"})
        self.assertEqual(got[0], [0])
        self.assertAlmostEqual(got[1][0], 0.3, delta=0.05)
        self.assertEqual(got[2:4], [[True], [True]])

    def test_what_is_not_there_is_asked_about_once_more_with_the_screen_and_then_said(self):
        got = self.does("#/settings/theme", js("(phrase('the moon'), window.n1 = asked.length, line('press Moon'))"), {"until": "asked.length > n1", "ms": 4000}, {"eval": "[asked.at(-1)[1], sees.did]"},
                        js("line('press Moon')"), {"sleep": 900}, {"eval": f"[asked.length - n1, {NOTE}]"})
        self.assertEqual(got, [["the moon", ["press Moon: there is no such thing here"]], [1, "Nothing has changed|"]])

    def test_a_look_gives_the_phrase_again_with_the_screen_its_lines_have_made(self):
        got = self.does("design", js("(phrase('large pictures please'), window.n1 = asked.length, line('open set-theme\\nlook\\nsay never said'))"), {"until": "asked.length > n1", "ms": 6000},
                        {"eval": "[asked.at(-1)[1], sees.did, sees.screen.flat(3).join(' ').includes('Large pictures'), location.hash]"}, js("line('switch Large pictures | on')"), {"sleep": 800}, {"eval": f"[{NOTE}.includes('never'), asked.length - n1]"})
        self.assertEqual(got, [["large pictures please", ["done: open set-theme"], True, "#/settings/theme"], [False, 1]])

    def test_the_pointer_comes_to_what_is_done_and_is_not_drawn_to_what_is_not_seen(self):
        row = "document.querySelector('#list li[data-s=maps] > .srow')"
        got = self.does("design", js(f"window.box = {BOX}({row})"), js("(phrase('open maps'), window.t0 = performance.now(), addEventListener('hashchange', () => { window.took = performance.now() - t0; }, { once: true }), line('open maps'))"), {"until": "!!window.took", "ms": 4000},
                        {"eval": f"[JSON.stringify({AIM}) === JSON.stringify(box), took < 400]"}, {"sleep": 2000}, {"eval": f"[{AIM}]"},
                        js("(document.querySelector('aside').style.display = 'none', phrase('open billing'), line('open billing'))"), {"until": "location.hash.endsWith('billing')", "ms": 4000}, {"eval": f"[{AIM}]"})
        self.assertEqual(got, [[True, True], [None], [None]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Hands(n) for n in Hands.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
