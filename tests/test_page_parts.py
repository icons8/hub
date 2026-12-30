"""The one way a part of the page is drawn (static/js/parts.js), in Chrome: what is the same is not built, what changed changes in
the nodes that stand, an action is known by its key, the element under the mouse is the last to move, a theme's marks and a
plugin's nodes are left to their owners. The header of a chat is drawn by it (static/js/chathead.js)."""
import json
import os
import unittest
from unittest import mock

import tests  # noqa: F401 — hide the machine's settings
from tests.fakes.steadyhub import MOUSE, WATCH
from tests.test_web_e2e import PageInChrome

JS = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "modules", "web", "static", "js")
DRAWN = ("updates.js", "modules.js", "pluginlink.js", "settingrow.js", "keepopen.js", "codex.js", "engines.js", "limits.js", "accounts.js", "setrows.js",
         "chathead.js")   # the files whose nodes are built for parts.js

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
        self.assertEqual(got["other"], ["1", "new tip", True, "1", "clean-y"])   # only the tooltip changed: the mark is not of it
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

    def test_a_control_says_what_the_build_says_except_the_field_being_typed_in(self):
        # a tick the hub refused, a list picked and not taken, a button turned off by its action: the next build puts them right though
        # its markup is the one of the build before; a text being typed stays until the cursor leaves it
        form = ("window.form = (v) => P.live('form', () => { const f = document.createElement('div'), add = (tag, more) => { const n = Object.assign(document.createElement(tag), more); f.append(n); return P.on(n, 'change', tag + (more.type || ''), () => {}); };"
                " add('input', {type: 'checkbox', checked: v.tick}); add('input', {type: 'text', value: v.text}); add('button', {disabled: v.off, textContent: 'go'});"
                " const s = add('select', {}); for (const x of ['a', 'b']) s.append(new Option(x, x)); s.value = v.pick;"
                " const d = P.keptOpen(document.createElement('details')); d.open = v.open; P.on(d, 'toggle', 'd', () => {}); f.append(d); const e = document.createElement('details'); P.on(e, 'toggle', 'e', () => {}); f.append(e); return f; }, [{}]);"
                "window.now = () => { const [c, t] = host.querySelectorAll('input'), [d, e] = host.querySelectorAll('details'); return [c.checked, t.value, host.querySelector('button').disabled, host.querySelector('select').value, d.open, e.open]; };"
                "window.was = {tick: false, text: 'one', off: false, pick: 'a', open: true}; draw(form(was)); 1")
        person = ("(() => { const [c, t] = host.querySelectorAll('input'), [d, e] = host.querySelectorAll('details'); c.checked = true; t.value = 'mine'; host.querySelector('button').disabled = true;"
                  " host.querySelector('select').value = 'b'; d.open = false; e.open = true; return 1; })()")
        got = self.scratch({"eval": form}, {"eval": person}, ("changed", {"eval": "now()"}), ("same", {"eval": "(draw(form(was)), now())"}),
                           {"eval": person}, {"eval": "host.querySelectorAll('input')[1].focus(), 1"},
                           ("typing", {"eval": "(draw(form({...was, text: 'two'})), now())"}), {"eval": "document.activeElement.blur(), 1"},
                           ("left", {"eval": "(draw(form({...was, text: 'two'})), now())"}))
        self.assertEqual(got["changed"], [True, "mine", True, "b", False, True])
        self.assertEqual(got["same"], [False, "one", False, "a", True, True])   # the last block is nobody's to remember: as the person left it
        self.assertEqual(got["typing"], [False, "mine", False, "a", True, True])
        self.assertEqual(got["left"], [False, "two", False, "a", True, True])

    def test_a_switch_keeps_the_press_while_it_is_being_saved_and_goes_back_when_refused(self):
        setup = ("window.sw = (on) => P.live('sw', () => P.on(Object.assign(document.createElement('input'), {type: 'checkbox', checked: on}), 'change', 'sw', (n) => {"
                 " n.disabled = true; return new Promise((r) => { window.end = r; }); }), [{}]); draw(sw(false)); window.see = () => [at(0).checked, at(0).disabled]; 1")
        again = "(draw(sw(%s)), see())"
        got = self.scratch({"eval": setup}, {"eval": "at(0).click(), 1"}, ("saving", {"eval": again % "false"}), {"eval": "end(true), 1"}, {"sleep": 50},
                           ("late", {"eval": again % "false"}), ("came", {"eval": again % "true"}), ("elsewhere", {"eval": again % "false"}),
                           {"eval": "at(0).click(), 1"}, {"eval": again % "false"}, {"eval": "end(false), 1"}, {"sleep": 50}, ("refused", {"eval": again % "false"}))
        self.assertEqual(got["saving"], [True, True])        # the hub has not answered: a build between leaves it as pressed
        self.assertEqual(got["late"], [True, False])         # taken, the snapshot with it is on its way
        self.assertEqual(got["came"], [True, False])
        self.assertEqual(got["elsewhere"], [False, False])   # turned off from another device
        self.assertEqual(got["refused"], [False, False])

    def test_a_draw_inside_the_action_keeps_the_press_and_locks_the_control(self):
        # the action draws the page itself before its request has gone (the note turns to "…"): the build has the old tick and the lock
        setup = ("window.lock = false; window.sw = () => P.live('sw', () => P.on(Object.assign(document.createElement('input'), {type: 'checkbox', checked: false, disabled: lock}), 'change', 'sw', async (n) => {"
                 " lock = true; draw(sw()); window.in = [n.checked, n.disabled]; await new Promise((r) => { window.end = r; }); lock = false; draw(sw()); }), [{}]);"
                 # one that decides at once: what it draws holds
                 " window.no = (v) => P.live('no', () => P.on(Object.assign(document.createElement('input'), {type: 'checkbox', checked: v}), 'change', 'no', () => { draw(sw(), no(false)); }), [{}]);"
                 " draw(sw(), no(false)); 1")
        got = self.scratch({"eval": setup}, {"eval": "at(0).click(), 1"}, ("inside", {"eval": "[...window.in, at(0).checked, at(0).disabled]"}),
                           {"eval": "end(), 1"}, {"sleep": 50}, ("done", {"eval": "[at(0).checked, at(0).disabled]"}),
                           {"eval": "draw(sw(), no(false)), 1"}, ("at once", {"eval": "(at(1).click(), at(1).checked)"}))
        self.assertEqual(got["inside"], [True, True, True, True])
        self.assertEqual(got["done"], [True, False])
        self.assertEqual(got["at once"], False)

    def test_blocks_opened_at_once_stay_open_when_the_first_one_draws_the_page(self):
        # "toggle" comes a task after the press: the first block's draws the page while the second one's is still on its way
        block = ("window.open_ = {}; window.two = () => P.live('two', () => ['a', 'b'].map((k) => { const d = document.createElement('details'); d.open = !!open_[k];"
                 " return P.on(P.keptOpen(P.named(d, k)), 'toggle', k, (n) => { open_[k] = n.open; draw(two()); }); }), [{}]); draw(two()); 1")
        see = "[at(0).open, at(1).open, open_.a, open_.b]"
        got = self.scratch({"eval": block}, {"sleep": 50}, {"eval": "at(0).open = at(1).open = true, 1"}, {"sleep": 100}, ("both", {"eval": see}),
                           {"eval": "open_ = {}, draw(two()), 1"}, {"sleep": 100}, ("folded", {"eval": see}))
        self.assertEqual(got["both"], [True, True, True, True])
        self.assertEqual(got["folded"][:2], [False, False])   # the builder's word still closes them

    def test_a_link_and_an_option_are_never_written_into_another_one(self):
        # a press that began on the link of A would open B; a list would say another choice than the one made
        links = "window.links = (l) => P.live('l', () => { const d = document.createElement('div'); for (const [h, x] of l) { const a = document.createElement('a'); a.href = '#/' + h; a.textContent = x; d.append(a); } return d; }, [{}]); draw(links([['a', 'A 1'], ['b', 'B 1']])); window.a = at(0).children[0]; 1"
        pick = ("window.list = (l, v) => P.live('s', () => { const s = document.createElement('select'); for (const x of l) { const o = document.createElement('option'); o.value = x; o.textContent = x + l.length; s.append(o); } s.value = v; return P.on(s, 'change', 's', () => {}); }, [{}]);"
                " draw(list(['x', 'y'], 'y')); at(0).focus(); 1")
        got = self.scratch({"eval": links}, ("links", {"eval": "(draw(links([['b', 'B 2'], ['c', 'C 1'], ['a', 'A 1']])), [a.isConnected && a.textContent, [...at(0).children].map((n) => n.hash + n.textContent)])"}),
                           ("gone", {"eval": "(draw(links([['b', 'B 3'], ['c', 'C 2']])), a.isConnected)"}),
                           {"eval": pick}, ("list", {"eval": "(draw(list(['n', 'x', 'y'], 'y')), [at(0).value, at(0).selectedOptions[0].textContent, document.activeElement === at(0)])"}))
        self.assertEqual(got["links"], ["A 1", ["#/bB 2", "#/cC 1", "#/aA 1"]])
        self.assertEqual(got["gone"], False)
        self.assertEqual(got["list"], ["y", "y3", True])

    def test_a_themes_own_button_in_a_row_does_not_stop_the_controls_from_following_the_hub(self):
        got = self.scratch({"eval": "window.r = (on) => P.live('r', () => { const l = document.createElement('label'), c = Object.assign(document.createElement('input'), {type: 'checkbox', checked: on}); l.append(c); P.on(c, 'change', 'c', () => {}); return l; }, [{}]);"
                                    " draw(r(false)); at(0).prepend(Object.assign(document.createElement('button'), {__stays: true, textContent: 'mine'})); 1"},
                           ("on", {"eval": "(draw(r(true)), [at(0).querySelector('input').checked, at(0).firstChild.textContent])"}))
        self.assertEqual(got["on"], [True, "mine"])

    def test_the_manual_window_waits_for_its_count_and_goes_when_the_hub_has_another_value(self):
        setup = ("window.R = {key: 'codex.context_window', kind: 'enum', choices: ['auto', 'max', 'manual'], label: 'Window', value: 'auto', min: 50000};"
                 " window.fetch = () => new Promise((r) => { window.end = (error) => r(new Response(JSON.stringify(error ? {error} : {ok: true}), {status: error ? 400 : 200, headers: {'Content-Type': 'application/json'}})); });"
                 " import('/static/js/settingrow.js').then((m) => { window.dr = () => draw(P.live('w', () => m.settingRow(R), [{}])); dr(); window.ready = 1; }); 1")
        see = "(dr(), [host.querySelector('select').value, host.querySelector('input').hidden])"
        pick = "(() => { const s = host.querySelector('select'); s.value = '%s'; s.dispatchEvent(new Event('change')); return 1; })()"
        count = "(() => { const c = host.querySelector('input'); c.focus(); c.value = '%s'; c.blur(); c.dispatchEvent(new Event('change')); return 1; })()"
        got = self.scratch({"eval": setup}, {"until": "window.ready === 1", "ms": 8000}, {"eval": pick % "manual"}, ("chosen", {"eval": see}),
                           {"eval": count % "1000"}, ("saving", {"eval": see}), {"eval": "end('too small'), 1"}, {"sleep": 100}, ("refused", {"eval": see}),
                           {"eval": count % "90000"}, {"eval": "end(), 1"}, {"sleep": 100}, ("taken", {"eval": see}),
                           {"eval": "R = {...R, value: 90000}, 1"}, ("came", {"eval": see}), {"eval": "R = {...R, value: 'max'}, 1"}, {"sleep": 50}, ("elsewhere", {"eval": see}),
                           {"eval": pick % "manual"}, ("again", {"eval": see}), {"eval": "host.replaceChildren(), 1"}, ("left", {"eval": see}))
        for k in ("chosen", "saving", "refused", "taken", "came", "again"):
            self.assertEqual(got[k], ["manual", False], k)
        for k in ("elsewhere", "left"):
            self.assertEqual(got[k], ["max", True], k)

    def test_an_action_in_a_part_goes_through_on(self):
        # a listener put on a node by hand stays with the build it was made in: the standing node would do what it did before
        for name in DRAWN:
            with open(os.path.join(JS, name), encoding="utf-8") as f:
                code = f.read()
            self.assertNotRegex(code, r"\b(?!window\b|document\b)\w+\.addEventListener\(", name)
            self.assertNotRegex(code, r"\.on(click|keydown|input|change)\s*=", name)


class PluginSwitch(PageInChrome):
    def test_a_second_press_before_the_snapshot_takes_the_first_one_back(self):
        path, cfg = os.path.join(self.state, "plug-owl"), os.path.join(self.state, "hub.json")
        os.makedirs(path)
        with open(os.path.join(path, "hub-plugin.json"), "w") as f:
            json.dump({"name": "owl", "description": "Owl", "web": "main.js", "hub": "^1.3"}, f)
        with open(os.path.join(path, "main.js"), "w") as f:
            f.write("export default function register(hub) {}\n")
        with open(cfg, "w") as f:
            json.dump({"extensions": {"owl": {"path": path, "web": "main.js", "source": "acme/owl", "hub": "^1.3", "disabled": True}}}, f)
        self.enterContext(mock.patch.dict(os.environ, {"HUB_CONFIG": cfg}))
        self.ev("session.requested", "maps", session_id="s-m", cwd="/w")
        # the core takes each request, the snapshot with the new state does not come
        init = ("window.__sent = []; const f = window.fetch; window.fetch = (u, o) => (String(u).includes('/api/plugins/toggle')"
                " ? (__sent.push(JSON.parse(o.body)), Promise.resolve(new Response('{\"ok\": true}', {headers: {'Content-Type': 'application/json'}}))) : f(u, o));")
        sw = "[...document.querySelectorAll('.plugin-fold, .plugin-row, details, article')].filter((r) => r.querySelector('h4, .sp-lb')?.textContent === 'owl').map((r) => r.querySelector('input.switch')).find(Boolean)"
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/settings/plugins", "init": init}, {"until": f"!!{sw}", "ms": 15000},
                         {"eval": f"{sw}.click(), 1"}, {"sleep": 400}, ("on", {"eval": f"[{sw}.checked, {sw}.disabled]"}),
                         {"eval": f"{sw}.click(), 1"}, {"sleep": 400}, ("off", {"eval": f"[{sw}.checked, {sw}.disabled]"}), ("sent", {"eval": "__sent"}))
        self.assertEqual(got["on"]["eval"], [True, False])
        self.assertEqual(got["off"]["eval"], [False, False])
        self.assertEqual(got["sent"]["eval"], [{"name": "owl", "enabled": True}, {"name": "owl", "enabled": False}])


class FilesView(PageInChrome):
    def test_a_picture_written_over_takes_its_new_address_and_no_tile_is_put_in_anew(self):
        # the pictures are not on the disk: a failed one would give its place to a badge, which is not what is checked here
        lib = ("window.addEventListener('error', (e) => { if (e.target.tagName === 'IMG') e.stopImmediatePropagation(); }, true);"
               " window.items = (ts) => [['pier.png', ts], ['bay.png', 1000]].map(([n, at]) => ({key: n, name: n, path: '/w/' + n, api: '/w/' + n, kind: 'image', agent: 'maps', ts: at, size: 5}));"
               " window.at = 900; const f = window.fetch; window.fetch = (u, o) => (String(u).startsWith('/api/library') ? Promise.resolve(new Response(JSON.stringify({items: items(window.at), counts: {all: 2, image: 2},"
               " groups: {all: 2, sent: 0, agents: [{name: 'maps', n: 2}]}, page: 0, more: false, changed: 0}), {headers: {'Content-Type': 'application/json'}})) : f(u, o));")
        self.ev("session.requested", "maps", session_id="s-m", cwd="/w")
        img = "document.querySelectorAll('.flib-tile .flib-img')"
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/x/files", "init": lib}, {"until": f"{img}.length === 2", "ms": 15000},
                         {"eval": f"(window.was = [...{img}].map((i) => [i, i.src]), window.row = document.querySelector('.flib-group'), window.at = 901, 1)"},
                         {"eval": "(document.querySelector('.flib-tab').click(), document.querySelectorAll('.flib-tab')[1].click(), 1)"}, {"sleep": 700},
                         ("now", {"eval": f"[...{img}].map((i, k) => [i.isConnected && i === was[k][0], i.src === was[k][1]])"}), ("row", {"eval": "row.isConnected"}))
        self.assertEqual(got["now"]["eval"], [[True, False], [True, True]])   # [the same node, the same address]
        self.assertTrue(got["row"]["eval"])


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
        change = ("(() => { const S = __S; S.snap = {...S.snap, sessions: S.snap.sessions.map((s) => s.name === 'maps' ? {...s, %s} : s)}; __P.builtParts(); __m.render(); return __P.builtParts().filter((k) => !/^(row|f|msg):|^limits$/.test(k)); })()")   # the header's; an action draws the list whole
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": "!!document.querySelector('.head .chip.sched')", "ms": 15000},
                         {"eval": "Promise.all([import('/static/js/state.js'), import('/static/js/parts.js')]).then(([m, P]) => { window.__m = m; window.__S = m.S; window.__P = P; }), 1"},
                         {"until": "!!window.__P"}, ("nothing", {"eval": change % "gist: 'more'"}), ("state", {"eval": change % "state: 'busy', status: 'working'"}),
                         ("folder", {"eval": change % "minihub_dirty: 'uncommitted changes'"}))
        self.assertEqual(got["nothing"]["eval"], [])
        self.assertEqual(sorted(got["state"]["eval"]), ["meta", "pill", "stop-turn"])   # meta: a session at work is not asked what it waits for
        self.assertEqual(got["folder"]["eval"], ["meta"])

    def test_a_snapshot_builds_the_rows_of_the_sessions_it_changed_and_no_other(self):
        for name in ("maps", "docs", "tiles"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", channel="cli", owner=True)
            self.ev("session.started", name, session_id=f"s-{name}")
        for name in ("tiles-x", "tiles-y"):
            self.ev("session.requested", name, session_id=f"s-{name}", cwd="/w", executor=True, raised_by="tiles")
            self.ev("session.started", name, session_id=f"s-{name}")
        self.settle()
        rows = "__P.builtParts().filter((k) => /^(row|f):/.test(k)).sort()"
        change = ("(async () => { const S = __S, now = S.snap.sessions; S.snap = {...S.snap, sessions: now.map((s) => %s)}; __P.builtParts(); __m.renderSoon(); await __steady.drawn(); window.__built = " + rows + "; })(), window.__built = null, 1")
        built = {"until": "window.__built", "ms": 5000}
        got = self.named({"go": f"http://127.0.0.1:{self.port}/#/s/maps"}, {"until": "document.querySelectorAll('#list li[data-s]').length === 3", "ms": 15000},
                         {"eval": WATCH + "; Promise.all([import('/static/js/state.js'), import('/static/js/parts.js'), __steady.ready]).then(([m, P]) => { window.__m = m; window.__S = m.S; window.__P = P; }); 1"},
                         {"until": "!!window.__P"}, {"eval": "document.querySelector('#list .fork-toggle').click(), 1"}, {"until": "document.querySelectorAll('#list li[data-f]').length === 2"},
                         {"eval": change % "s"}, ("first", built), {"eval": change % "s"}, ("same", built),
                         {"eval": change % "s.name === 'docs' ? {...s, label: 'busy with it'} : s"}, ("one", built),
                         {"eval": change % "s.name === 'tiles-x' ? {...s, unread: true} : s"}, ("executor", built),
                         ("said", {"eval": "document.querySelector('#list li[data-s=docs] .lb').textContent"}),
                         {"eval": "(() => { const S = __S; const d = S.snap.sessions.find((s) => s.name === 'docs'); d.unread = true; return 1; })()"},   # what the page changes in a record itself
                         {"eval": change % "s"}, ("own", built))
        self.assertEqual(got["same"]["until"], [])
        self.assertEqual(got["one"]["until"], ["row:docs"])
        self.assertEqual(got["said"]["eval"], "busy with it")
        self.assertEqual(got["executor"]["until"], ["f:tiles-x", "row:tiles"])   # its own row and the counter of whoever raised it
        self.assertEqual(got["own"]["until"], ["row:docs"])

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
    mine = [c for c in list(globals().values()) if isinstance(c, type) and c.__module__ == __name__]
    return unittest.TestSuite(c(n) for c in mine for n in c.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
