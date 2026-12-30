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

    def test_any_switch_of_settings_is_switched_the_ones_that_open_the_hub_too(self):
        box = "[...document.querySelectorAll('input[type=checkbox]')].find((n) => /ask me/i.test(n.closest('label')?.textContent || ''))"
        got = self.does("#/settings/general", {"eval": f"(window.box = {box}, window.was = box.checked, [!!box])"}, *self.after("allow all", "press " + "Don't ask me"), {"eval": f"[wrote.length, wrote[0]?.[0], wrote[0]?.[1].key, box.checked === was, {NOTE}]"}, js("wrote.length = 0"),
                        js("location.hash = '#/settings/plugins'"), {"sleep": 1500}, *self.after("no Flow", "switch flow | off"), {"eval": "[wrote]"})
        self.assertEqual(got[0], [True])
        self.assertEqual(got[1], [1, "/api/settings/set", "permissions.auto_allow", False, "Pressed \u201cDon't ask me \u201cAllow?\u201d\u201d|"])
        self.assertEqual(got[2], [[["/api/plugins/toggle", {"name": "flow", "enabled": False}]]])

    # the row "Voice" of Settings -> Modules, with two models to choose and one to download
    VOICE = js("""(window.f1 = window.fetch, window.chose = '', window.fetch = (u, o) => {
      const p = new URL(u?.url || u, location.href).pathname, m = (id, name, more) => ({ id, name, size: 6e8, here: true, ...more });
      if (p !== '/api/voice/local') return f1(u, o);
      if (o?.method === 'POST') { const b = JSON.parse(o.body); wrote.push([p, b]); chose = b.model || chose; }
      return Promise.resolve(new Response(JSON.stringify({ on: true, keeps: true, model: chose || 'a', name: 'Alpha', models: [m('a', 'Alpha'), m('b', 'Beta'), m('c', 'Gamma', { here: false }), m('cloud', 'ChatGPT', { cloud: true, act: null })] }), { status: 200 })); })""")

    def test_of_several_choose_the_one_of_the_named_row_is_pressed_and_a_bare_one_is_asked_about(self):
        # "let us take GPT": the model wrote the bare caption, and there were as many of them as models
        got = self.does("#/settings/theme", self.VOICE, js("location.hash = '#/settings/modules'"), {"until": "document.querySelectorAll('.voice-list .btn').length > 2", "ms": 15000}, js("document.querySelector('.mod-voice').open = true"), {"sleep": 400},
                        {"eval": "[D.screen.rows().flat(3).join(' ').match(/(Select|Install) \\/ (Beta|Gamma|ChatGPT)/g)]"},
                        js("(phrase('take GPT'), window.n1 = asked.length, line('press Select'))"), {"until": "asked.length > n1", "ms": 4000}, {"eval": "[wrote.length, sees.did]"},
                        js("line('press Select / ChatGPT')"), {"until": "wrote.length", "ms": 4000}, {"until": f"{NOTE} !== ''", "ms": 4000}, {"eval": f"[wrote, {NOTE}]"},
                        js("(wrote.length = 0, phrase('no, Beta'), line('choose Voice model | Beta'))"), {"until": "wrote.length", "ms": 4000}, {"eval": "[wrote]"})
        self.assertEqual(got[0], [["Select / Beta", "Select / ChatGPT", "Install / Gamma"]])
        self.assertEqual(got[1], [0, ["press Select: several fit it: Select / Beta; Select / ChatGPT. Name one of them"]])
        self.assertEqual(got[2], [[["/api/voice/local", {"on": True, "model": "cloud"}]], "Pressed \u201cSelect / ChatGPT\u201d|"])
        self.assertEqual(got[3], [[["/api/voice/local", {"on": True, "model": "b"}]]])

    def test_the_row_goes_on_counting_after_a_look_that_failed(self):
        # the page's server restarted in the middle of a download: the row stood at its number for good, and its switch threw
        load = js("""(window.f1 = window.fetch, window.looks = 0, window.fetch = (u, o) => {
          if (new URL(u?.url || u, location.href).pathname !== '/api/voice/local') return f1(u, o);
          looks += 1;
          if (looks === 3) return Promise.reject(new TypeError('no network'));
          return Promise.resolve(new Response(JSON.stringify({ on: false, keeps: true, model: '', models: [{ id: 'a', name: 'Alpha', size: 6e8, here: false }],
            job: { step: 'voice', state: 'running', model: 'a', progress: [looks * 1e8, 9e8] } }), { status: 200 })); })""")
        got = self.does("#/settings/theme", load, js("location.hash = '#/settings/modules'"), {"until": "looks > 3 && / of 900 MB/.test(document.querySelector('.voice-now')?.textContent.replace(/\\u00a0/g, ' ') || '')", "ms": 20000},
                        {"sleep": 300}, {"eval": "[looks > 3, Number(document.querySelector('.voice-now').textContent.match(/(\\d+)\\D+900/)[1]) >= 400]"})
        self.assertEqual(got, [[True, True]])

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

    def test_the_keys_the_voice_presses_itself_are_not_the_persons_hand(self):
        # Enter in a field, and Esc that closes a menu, were taken for the person's: the rest of the answer was dropped as after a "stop"
        got = self.does("design", *self.after("the menu", "menu maps"), *self.after("close it and open billing", "close", "open billing"), {"eval": "[!!document.querySelector('.gpop'), location.hash]"},
                        js("(window.entered = 0, document.getElementById('filter').addEventListener('keydown', (e) => { entered += e.key === 'Enter'; e.preventDefault(); e.stopPropagation(); }))"),
                        *self.after("look for it and open maps", "type Find a session | zz", "enter", "type Find a session |", "open maps"), {"until": "location.hash === '#/s/maps'", "ms": 6000}, {"eval": "[entered, location.hash, document.getElementById('filter').value]"})
        self.assertEqual(got, [[False, "#/s/billing"], [1, "#/s/maps", ""]])

    def test_stop_said_while_the_page_is_looked_at_drops_the_phrase(self):
        got = self.does("design", js("(phrase('large pictures'), window.n1 = asked.length, line('open set-theme\\nlook'))"), {"until": "location.hash === '#/settings/theme'", "ms": 4000}, js("D.stop()"), {"sleep": 2500}, {"eval": "[asked.length - n1]"},
                        js("(phrase('the moon'), line('open set-about\\npress Moon'))"), {"until": "location.hash === '#/settings/about'", "ms": 4000}, js("(window.n2 = asked.length, D.stop())"), {"sleep": 3500}, {"eval": "[asked.length - n2]"})
        self.assertEqual(got, [[0], [0]])

    def test_words_in_a_field_of_numbers_save_nothing(self):
        # the browser makes them "", and the setting was saved as 0
        got = self.does("#/settings/general", {"eval": "(window.num = [...document.querySelectorAll('input[type=number]')].find((n) => n.closest('label')?.textContent.includes('Parallelism')), [num.value !== ''])"}, js("window.num0 = num.value"),
                        *self.after("ten", "type Parallelism | ten of them"), {"eval": f"[wrote.length, num.value === num0, {NOTE}]"}, *self.after("nothing", "type Parallelism |"), {"eval": "[wrote.length, num.value === num0]"})
        self.assertEqual([got[0], got[1][:2], got[2]], [[True], [0, True], [0, True]])

    def test_a_number_with_its_thousands_apart_is_that_number_and_what_may_be_empty_is_cleared(self):
        got = self.does("#/settings/general", *self.after("the rest", "unfold Advanced"), *self.after("a thousand", "type Attachments from the page and the app up to, MB | 1,000"), {"eval": "[wrote.at(-1)[1].value]"}, *self.after("more", "type Attachments from the page and the app up to, MB | 1 500"), {"eval": "[wrote.at(-1)[1].value]"},
                        *self.after("no threshold", "type Coordinator and specialists, tokens | 200000", "type Coordinator and specialists, tokens |", wait=1800), {"eval": "[wrote.at(-2)[1].value, wrote.at(-1)[1].value]"})
        self.assertEqual(got, [[1000], [1500], [200000, ""]])

    def test_what_a_deed_is_said_to_have_done_is_its_own(self):
        # the refusal of one deed was counted against the next, and a request the page makes by itself against a press
        fail = js("window.fetch = ((f) => (u, o) => (o?.method === 'POST' && (String(u).includes('settings/set') || String(u).includes('bus/act')) ? Promise.resolve(new Response('{\"error\": \"no\"}', { status: 400 })) : f(u, o)))(window.fetch)")
        got = self.does("#/settings/general", fail, *self.after("two hundred", "type Parallelism | 200"), {"eval": "(phrase('and'), line('open set-theme'), [...sees.did])"}, {"sleep": 1200}, *self.after("small pictures", "switch Large pictures | off"),
                        {"eval": "(phrase('and'), line('ok'), [...sees.did])"}, *self.after("the hubs", "press External hubs"), {"eval": "(phrase('and'), line('ok'), [...sees.did])"})
        self.assertEqual(got, [["not done: type Parallelism: no"], ["switch Large pictures: it is so already, nothing was pressed"], ["done: press External hubs"]])

    def test_a_value_the_hub_does_not_take_is_not_said_to_be_done(self):
        refuse = js("window.fetch = ((f) => (u, o) => (o?.method === 'POST' && String(u).includes('settings/set') ? new Promise((r) => setTimeout(() => r(new Response('{\"error\": \"no\"}', { status: 400 })), 700)) : f(u, o)))(window.fetch)")
        got = self.does("#/settings/general", refuse, *self.after("two hundred", "type Parallelism | 200", wait=1600), {"eval": f"[{NOTE}.includes('is not filled in') || {NOTE}.includes('Nothing has changed')]"})
        self.assertEqual(got, [[True]])

    def test_the_button_that_is_named_is_shown_not_another_that_has_its_word(self):
        # Send of the message field is the person's own; a button with "send" in its caption was pressed instead
        got = self.does("design", js("(window.hit = 0, document.querySelector('#main .head').append(Object.assign(document.createElement('button'), { textContent: 'Send a copy', onclick: () => { hit += 1; } })), window.cap = document.querySelector('form.composer .send').getAttribute('aria-label') || document.querySelector('form.composer .send').title)"),
                        {"eval": "[!!cap]"}, js("(phrase('send'), line('press ' + cap))"), {"sleep": 900}, {"eval": f"[hit, JSON.stringify({AIM}) === JSON.stringify({BOX}(document.querySelector('form.composer .send'))), {NOTE}]"},
                        *self.after("the copy", "press Send a copy"), {"eval": "[hit]"})
        self.assertEqual(got, [[True], [0, True, "Only your own press can do this|"], [1]])

    def test_two_that_nothing_tells_apart_are_numbered_and_the_bare_name_is_the_one_in_sight(self):
        put = js("""(window.hits = [], document.querySelector('#main').insertAdjacentHTML('beforeend', '<div id="two" style="position:fixed;inset:80px 80px auto;height:200px;overflow:auto;z-index:9;background:#fff"><button>Keep it</button><div style="height:900px"></div><button>Keep it</button></div>'),
          [...document.querySelectorAll('#two button')].forEach((b, i) => { b.onclick = () => hits.push(i); }), document.getElementById('two').scrollTop = 9999)""")
        got = self.does("design", put, {"eval": "[D.screen.rows().flat(3).join(' ').match(/Keep it \\d/g).sort()]"}, *self.after("keep", "press Keep it"), {"eval": "[...hits]"}, *self.after("the upper one", "press Keep it 1"), {"eval": "[...hits]"})
        self.assertEqual(got, [[["Keep it 1", "Keep it 2"]], [1], [1, 0]])

    def test_a_group_dissolved_by_voice_comes_back_whole_and_its_name_is_no_session(self):
        got = self.does("design", js("window.g = [...document.querySelectorAll('#list .sgroup-hw')].find((n) => n.getClientRects().length).querySelector('.gt').textContent"), js("(phrase('its menu'), line('menu group ' + g))"), {"sleep": 700},
                        {"eval": f"[!!document.querySelector('.gpop'), document.querySelectorAll('.dive-name').length, {NOTE}.includes(g)]"}, *self.after("ungroup", "press Ungroup"),
                        {"eval": "[wrote.length, wrote[0][0], wrote[0][1].layout.groups.some((x) => x.title === g)]"}, js("(D.runner.state(), 1)"))
        self.assertEqual(got, [[True, 0, True], [1, "/api/layout", False]])

    def test_a_deed_on_the_page_and_a_message_that_waits_to_leave_do_not_hinder_each_other(self):
        # the words for maps stand on the plate for their time; meanwhile a group is folded and a field written in: both are done at once,
        # the plate goes on showing the words, and they leave - once
        head = "[...document.querySelectorAll('#list .sgroup-h')].find((n) => n.getClientRects().length)"
        turn = [js("D.turn(false)"), js("window.leaves = 2500")]
        got = self.does("design", js(f"window.name_ = {head}.querySelector('.gt').textContent"), *turn, {"eval": """(import('/ext/dive/main.js').then((m) => { window.D = m.createDive(m.dive.hub, { ears: () => ({ start: async () => '', hear() {}, stop() {}, log() {},
              ask: async (no, text, ctx) => { window.sees = ctx; asked.push([no, text]); return {}; }, drop() {} }), swap: 0, wait: 2500 }); D.turn(true); }), 1)"""}, {"sleep": 600},
                        js("(phrase('maps, begin with the east'), line('pass maps'))"), {"sleep": 200}, js("(phrase('and fold the list'), line('fold ' + name_))"), {"sleep": 500},
                        {"eval": f"[sent.length, {head}.getAttribute('aria-expanded'), document.querySelector('.dive').innerText.includes('begin with the east'), !!{AIM}]"},
                        *self.after("look for zz", "type Find a session | zz", wait=600), {"eval": "[sent.length, document.getElementById('filter').value]"}, {"until": "sent.length", "ms": 9000}, {"sleep": 1500}, {"eval": "[sent]"})
        self.assertEqual(got, [[0, "false", True, True], [0, "zz"], [[["maps", "maps, begin with the east", "sent"]]]])

    ASK = "[document.querySelector('.dive-goes')?.textContent, document.querySelector('.dive-go > span')?.textContent, wrote.length]"
    LONG = js("window.leaves = 1500")   # ms it stands on the plate in this test: time to look at it and to keep it back

    def waits(self, *steps, name="maps"):
        go = f"http://127.0.0.1:{self.port}/#/s/{name}"
        return [g["eval"] for g in self.page({"go": "about:blank"}, {"go": go}, *D.UP[:2], self.LONG, *D.UP[2:], D.WIRE, KEEP, {"sleep": 500}, *steps) if isinstance(g.get("eval"), list)]

    def test_what_stops_something_stands_on_the_plate_first_with_a_press_that_says_what_it_does(self):
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        busy = {"until": "D.hub.snapshot().sessions.find((s) => s.name === 'maps').state === 'busy'", "ms": 6000}
        got = self.waits(busy, js("(phrase('stop it'), line('act interrupt maps'))"), {"sleep": 300}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 5000}, {"sleep": 400}, {"eval": f"[wrote, {NOTE}]"},
                         js("(wrote.length = 0, phrase('compact it'), line('act compact'))"), {"sleep": 300}, {"eval": self.ASK}, {"mclick": ".dive-cancel"}, {"sleep": 2200}, {"eval": "[wrote.length]"}, *said("and", "ok"), {"eval": "[sees.did]"})
        self.assertEqual(got[0], ["maps: Stop turn", "Stop turn", 0])
        self.assertEqual(got[1], [[["/api/interrupt", {"session": "maps"}]], "Pressed \u201cStop turn\u201d|"])
        self.assertEqual(got[2:4], [["maps: compact the conversation", "Compact the conversation", 0], [0]])
        self.assertIn("act compact maps was taken back before it was done", got[4][0])

    def test_no_said_to_it_keeps_it_back_and_a_card_and_the_way_out_go_by_the_same_line(self):
        self.ev("turn.started", "billing", marker=None, prompt_head="x")
        self.ev("permission.requested", "billing", request_id="r-b", tool="AskUserQuestion", input={"questions": [{"question": "How?", "header": "Card", "options": [{"label": "Mail", "description": ""}]}]})
        card = {"until": "D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending?.length", "ms": 6000}
        got = self.waits(card, js("(phrase('put maps to sleep'), line('act sleep maps'))"), {"sleep": 300}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 2200}, {"eval": "[wrote.length]"},
                         js("(phrase('close the card'), line('act dismiss billing'))"), {"until": "wrote.length", "ms": 6000}, {"eval": "[wrote]"},
                         js("(wrote.length = 0, phrase('I am away for three hours'), line('act away 3'))"), {"sleep": 300}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 6000}, {"eval": "[wrote]"},
                         js("(wrote.length = 0, phrase('restart the hub'), line('act restart'))"), {"sleep": 300}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 2200}, {"eval": "[wrote.length]"})
        self.assertEqual(got, [["maps: Put to sleep", "Put to sleep", 0], [0], [[["/api/question/dismiss", {"session": "billing", "request_id": "r-b"}]]], ["Go away, 3 hours", "Go away", 0], [[["/api/away", {"hours": 3}]]], ["Restart the hub", "Restart the hub", 0], [0]])

    def test_what_waits_is_one_however_often_it_is_said_and_undo_after_it_takes_back_nothing_older(self):
        got = self.waits(*said("no Flow", "open set-plugins"), {"sleep": 1500}, js("(phrase('off with it'), line('switch flow | off'))"), {"until": "wrote.length", "ms": 4000}, {"sleep": 500},
                         js("(wrote.length = 0, phrase('compact maps'), line('act compact maps'))"), {"sleep": 300}, js("(phrase('well, compact it'), line('act compact maps'))"), {"until": "wrote.length", "ms": 6000}, {"sleep": 2200}, {"eval": "[wrote]"},
                         *said("undo that", "undo"), {"sleep": 700}, {"eval": f"[wrote.length, {NOTE}]"})
        self.assertEqual(got, [[[["/api/session/compact", {"session": "maps"}]]], [1, "Nothing has changed|"]])

    def test_a_card_is_not_closed_under_their_hand_nor_another_that_came_in_its_place(self):
        ask = {"tool": "AskUserQuestion", "input": {"questions": [{"question": "How?", "header": "Card", "options": [{"label": "Mail", "description": ""}]}]}}
        self.ev("turn.started", "billing", marker=None, prompt_head="x")
        self.ev("permission.requested", "billing", request_id="r-b", **ask)
        card = {"until": "D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending?.length && document.querySelector('.ask-card')", "ms": 6000}
        got = self.waits(card, js("(phrase('close the card'), line('act dismiss billing'))"), {"sleep": 300}, {"mclick": ".ask-card legend"}, {"sleep": 2400}, {"eval": "[wrote.filter((w) => /dismiss/.test(w[0])).length]"},
                         js("(phrase('close the card'), D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending[0].request_id = 'r-new', line('act dismiss billing'))"), {"sleep": 200}, *said("and", "ok"), {"eval": "[...sees.did].slice(-1)"}, name="billing")
        self.assertEqual(got, [[0], ["act dismiss billing: the card has changed since they spoke: read them the new one"]])

    def test_their_message_is_taken_out_of_the_queue_and_a_strangers_is_not(self):
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        self.ev("message.received", None, to="maps", text="Count the north too", channel="web", owner=True)
        self.ev("message.received", None, to="maps", text="And the west", channel="telegram", member={"name": "Ann"})
        there = {"until": "document.querySelectorAll('.strip-row[data-k=queue]').length > 0", "ms": 8000}
        got = self.waits(there, js("(phrase('take it back'), line('act unqueue maps'))"), {"sleep": 300}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 6000},
                         {"eval": "[wrote[0][0], wrote[0][1].session, D.hub.snapshot().messages[wrote[0][1].id]?.state]"})
        self.assertEqual(got, [["maps: Remove: Count the north too", "Remove", 0], ["/api/queue/cancel", "maps", "queued"]])

    def test_what_cannot_be_taken_back_stands_on_the_plate_and_then_that_very_request_goes(self):
        # a button of the page, as any plugin may have one; "Cancel" or "no" - the page is told that it did not go
        put = js("""(window.told = [], document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div class="sp-row" id="rows"><span>Tile painter</span><button>Drop it</button><button>Reload both</button></div>'),
          document.querySelectorAll('#rows button')[0].onclick = async () => { const r = await fetch('/api/plugins/remove', { method: 'POST', body: JSON.stringify({ name: 'tile-painter' }) }); told.push([r.status, await r.json()]); },
          document.querySelectorAll('#rows button')[1].onclick = async () => { for (const session of ['maps', 'billing']) { const r = await fetch('/api/session/reload', { method: 'POST', body: JSON.stringify({ session }) }); told.push(r.status); } })""")
        got = self.waits(put, js("(phrase('drop the painter'), line('press Drop it'))"), {"sleep": 700}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 2200}, {"eval": f"[wrote.length, told, {NOTE}]"}, *said("and", "ok"), {"eval": "[...sees.did]"},
                         js("(told.length = 0, phrase('drop it after all'), line('press Drop it'))"), {"until": "told.length", "ms": 6000}, {"sleep": 300}, {"eval": f"[wrote, told, {NOTE}]"},
                         js("(wrote.length = 0, told.length = 0, phrase('reload both'), line('press Reload both'))"), {"until": "told.length > 1", "ms": 6000}, {"eval": "[wrote]"}, *said("undo it", "undo"), {"sleep": 500}, {"eval": f"[wrote.length, {NOTE}]"},
                         # the loop goes on after a refusal: what it writes next is kept back with the first, also when the voice is turned off meanwhile
                         js("(wrote.length = 0, told.length = 0, window.leaves = 9000, phrase('both once more'), line('press Reload both'))"), {"sleep": 300}, js("phrase('no')"), {"until": "told.length > 1", "ms": 3000}, {"sleep": 300}, {"eval": "[wrote.length, told]"},
                         js("(told.length = 0, phrase('both'), line('press Reload both'))"), {"sleep": 600}, *said("find zz", "type Find a session | zz"), {"until": "document.getElementById('filter').value === 'zz' && !D.runner.busy()", "ms": 5000}, {"sleep": 500}, js("phrase('no')"), {"until": "told.length > 1", "ms": 3000}, {"sleep": 1200}, {"eval": "[wrote.length, told]"},
                         js("(told.length = 0, phrase('both'), line('press Reload both'))"), {"sleep": 700}, js("D.turn(false)"), {"until": "told.length > 1", "ms": 3000}, {"sleep": 300}, {"eval": "[wrote.length, told]"})
        self.assertEqual(got[6:], [[0, [403, 403]]] * 3)
        self.assertEqual(got[0], ["Drop it: tile-painter", "Drop it", 0])
        self.assertEqual(got[1], [0, [[403, {"error": "Stopped"}]], "Stopped|"])
        self.assertEqual(got[2], ["press Drop it / Tile painter was taken back before it was done"])
        self.assertEqual(got[3], [[["/api/plugins/remove", {"name": "tile-painter"}]], [[200, {"ok": True}]], "Pressed \u201cDrop it\u201d|"])
        self.assertEqual(got[4], [[["/api/session/reload", {"session": "maps"}], ["/api/session/reload", {"session": "billing"}]]])
        self.assertEqual(got[5], [2, "Nothing has changed|"])

    def test_the_pages_own_window_is_gone_through_and_the_plate_asks_alone(self):
        # "Unlink" of a session's menu opens "Remove from the list?" and that asked for a press of the person's own
        put = js("""(import('/static/js/dialogs.js').then((m) => { window.dlg = m; document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div class="sp-row"><span>A phone</span><button id="cut">Take off</button><button id="num">How many</button></div>');
          document.getElementById('cut').onclick = () => m.confirmDlg('Take it off', 'It will not open the hub any more', 'Take it off now', () => fetch('/api/connect/revoke', { method: 'POST', body: '{"device": "d1"}' }));
          document.getElementById('num').onclick = () => m.numberDlg('How many at once', '', Object.assign(document.createElement('input'), { type: 'number', ariaLabel: 'Workers' }), () => fetch('/api/session/parallel', { method: 'POST', body: '{}' })); }), 1)""")
        got = self.waits(put, {"until": "!!document.getElementById('num')", "ms": 4000}, js("(phrase('take the phone off'), line('press Take off'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 4000}, {"eval": self.ASK}, {"eval": "[document.getElementById('confirm-dlg').open]"},
                         {"until": "wrote.length", "ms": 6000}, {"eval": "[wrote]"}, js("(wrote.length = 0, window.n1 = asked.length, phrase('how many'), line('press How many'))"), {"until": "asked.length > n1 + 1", "ms": 5000},
                         {"eval": "[document.getElementById('confirm-dlg').open, sees.did.at(-1).includes('a window has opened'), sees.screen.flat(3).join(' ').includes('Workers')]"},
                         js("line('type Workers | 3\\npress Set')"), {"until": "wrote.length", "ms": 5000}, {"eval": "[wrote[0][0], document.querySelectorAll('.dive-goes').length]"})
        self.assertEqual(got, [["Take it off: A phone", "Take it off now", 0], [False], [[["/api/connect/revoke", {"device": "d1"}]]], [True, True, True], ["/api/session/parallel", 0]])

    def test_a_second_press_the_button_itself_asks_for_is_made_and_another_site_is_the_persons(self):
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div class="sp-row"><span>work</span><button id="go">Switch</button></div><a id="far" href="https://example.com/x" target="_blank">Read the guide</a>'),
          document.getElementById('go').onclick = (e) => { const b = e.target; if (!b.dataset.sure) { b.dataset.sure = '1'; b.textContent = 'All sessions start anew. Switch?'; } else fetch('/api/accounts/use', { method: 'POST', body: '{"name": "work"}' }); })""")
        got = self.waits(put, js("(phrase('switch to work'), line('press Switch'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 4000}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 6000}, {"eval": "[wrote]"},
                         js("(wrote.length = 0, phrase('the guide'), line('press Read the guide'))"), {"until": f"{NOTE}.includes('another site') && !!{AIM}", "ms": 5000}, {"eval": f"[wrote.length, {NOTE}, !!{AIM}, D.screen.rows().flat(3).join(' ').includes('open another site')]"})
        self.assertEqual(got, [["Switch: work", "Switch", 0], [[["/api/accounts/use", {"name": "work"}]]], [0, "It opens another site, press it yourself|", True, True]])

    def test_one_request_for_two_sessions_is_two_and_a_setting_the_page_asks_about_waits(self):
        # the menus of two rows have one "Remove", and the second took the place of the first
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div class="sp-row"><span>One</span><button>Drop</button></div><div class="sp-row"><span>Gateway</span><button id="gw">Turn off</button></div><label><input type="checkbox" id="gs" checked>Through the gateway</label>'), window.whose = ['maps', 'billing'],
          document.querySelector('.sp-row button').onclick = () => { fetch('/api/session/remove', { method: 'POST', body: JSON.stringify({ session: whose.shift() }) }); },
          document.getElementById('gw').onclick = (e) => { if (!e.target.dataset.sure) e.target.dataset.sure = '1'; else fetch('/api/settings/set', { method: 'POST', body: '{"key": "gateway.enabled", "value": false}' }); },
          document.getElementById('gs').onchange = (e) => { if (!e.target.dataset.sure) { e.target.dataset.sure = '1'; e.target.checked = true; } else fetch('/api/settings/set', { method: 'POST', body: '{"key": "gateway.enabled", "value": false}' }); })""")
        got = self.waits(put, *said("drop both", "press Drop", "press Drop"), {"until": "wrote.length > 1", "ms": 9000}, {"eval": "[wrote]"}, js("(wrote.length = 0, phrase('the gateway off'), line('press Turn off'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 4000}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 5000}, {"eval": "[wrote[0][0]]"},
                         js("(wrote.length = 0, phrase('not through the gateway'), line('switch Through the gateway | off'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 5000}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 2000}, {"eval": "[wrote.length]"})
        self.assertEqual(got.pop(), [0])
        self.assertEqual(got.pop(), ["Through the gateway: Disable", "Disable", 0])   # which way a switch goes is said
        self.assertEqual(got, [[[["/api/session/remove", {"session": "maps"}], ["/api/session/remove", {"session": "billing"}]]], ["Turn off: Gateway", "Turn off", 0], ["/api/settings/set"]])

    def test_a_row_drawn_anew_late_has_unfolded_and_two_of_one_name_are_told_by_the_heading_over_them(self):
        # on a busy machine the page drew the unfolded row half a second later, and the voice said that it did not unfold; and "Model" of
        # each engine was named by the first row under its heading
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div><h3>Alpha</h3><div class="sp-row"><span class="sp-lb">Colour</span><select aria-label="Model"><option>one</option></select></div><div class="sp-row"><span class="sp-lb">Size</span><input type="checkbox" aria-label="Size"></div><h3>Beta</h3><div class="sp-row"><span class="sp-lb">Shape</span></div><div class="sp-row"><span class="sp-lb">Model</span><select aria-label="Model"><option>two</option></select></div></div><div class="sp-row"><span class="sp-lb">Lines</span><button id="more" aria-expanded="false">More of it</button></div>'),
          document.getElementById('more').onclick = (e) => setTimeout(() => e.target.setAttribute('aria-expanded', 'true'), 800))""")
        got = self.does("design", put, *self.after("more", "unfold More of it", wait=1800), {"eval": f"[document.getElementById('more').getAttribute('aria-expanded'), {NOTE}.startsWith('Unfolded')]"}, {"eval": "D.screen.rows().flat(3).join(' ').match(/Model \\/ [A-Za-z]+/g)"})
        self.assertEqual(got, [["true", True], ["Model / Colour", "Model / Beta"]])

    def test_a_slow_answer_to_the_first_press_does_not_leave_the_second_one_unasked(self):
        # the hub read the rights of a plugin for four seconds: the voice said that it could not tell, and nobody pressed "Install" the second time
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<div class="sp-row" id="inst"><span class="sp-lb">tiles</span><button>Install it</button></div>'), window.f5 = window.fetch,
          window.fetch = (u, o) => (String(o?.body).includes('preview') ? new Promise((ok) => setTimeout(() => ok(new Response('{}', { status: 200 })), 3500)) : f5(u, o)),
          document.querySelector('#inst button').onclick = async (e) => { await fetch('/api/plugins/install', { method: 'POST', body: '{"entry": "tiles@shop", "preview": true}' });
            e.target.closest('.sp-row').insertAdjacentHTML('beforeend', '<button data-sure="1">With these rights</button>'); document.querySelector('#inst [data-sure]').onclick = () => fetch('/api/plugins/install', { method: 'POST', body: '{"entry": "tiles@shop", "accept": true}' }); })""")
        got = self.waits(put, js("(phrase('install tiles'), line('press Install it'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 9000}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 5000}, {"eval": "[wrote]"})
        self.assertEqual(got, [["Install it: tiles@shop", "Install it", 0], [[["/api/plugins/install", {"entry": "tiles@shop", "accept": True}]]]])

    def test_what_a_press_goes_on_to_write_waits_though_another_one_has_left_and_their_words_go(self):
        # "Start anew" left the plate while the second press waited for an answer: its removal went with no plate at all
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<button id="b">Start anew</button><button id="two">Look and drop</button>'), window.f5 = window.fetch,
          window.fetch = (u, o) => (String(u).includes('/mod/tiles/look') ? new Promise((ok) => setTimeout(() => ok(new Response('{}', { status: 200 })), 1200)) : f5(u, o)),
          document.getElementById('b').onclick = () => fetch('/api/restart', { method: 'POST', body: '{"parts": []}' }),
          document.getElementById('two').onclick = async () => { await fetch('/api/mod/tiles/look', { method: 'POST', body: '{}' }); fetch('/api/mod/tiles/delete', { method: 'POST', body: '{"name": "north"}' }); })""")
        got = self.waits(put, *said("both", "press Start anew", "press Look and drop"), {"sleep": 700}, js("D.go()"), {"until": "wrote.length", "ms": 3000}, {"until": "document.querySelector('.dive-goes')?.textContent.includes('Look and drop')", "ms": 5000}, {"eval": "[wrote.map((w) => w[0])]"},
                         js("phrase('no')"), {"sleep": 300}, *said("maps, go on", "pass maps"), {"until": "sent.length", "ms": 6000}, {"eval": "[wrote.length, sent]"})
        self.assertEqual(got, [[["/api/restart"]], [1, [["maps", "maps, go on", "sent"]]]])

    def test_the_plate_says_to_whom_a_secret_goes_and_two_of_one_name_keep_it(self):
        put = js("""(D.hub.snapshot().bus = { contacts: [{ name: 'hub-x1', label: 'Ann of the maps' }] }, document.querySelector('#main').insertAdjacentHTML('afterbegin', '<button id="give">Give it</button><div><h3>Paired devices</h3><div class="sp-row"><span class="sp-lb">Phone</span><button>Unpair</button></div><div class="sp-row"><span class="sp-lb">Phone</span><button>Unpair</button></div></div>'),
          document.getElementById('give').onclick = () => fetch('/api/secrets/give', { method: 'POST', body: '{"name": "tiles-key", "contact": "hub-x1", "text": "x"}' }))""")
        got = self.waits(put, js("(phrase('give it'), line('press Give it'))"), {"until": "!!document.querySelector('.dive-goes')", "ms": 4000}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 400}, {"eval": "[D.screen.rows().flat(3).join(' ').match(/Unpair[^;]*/g)]"})
        self.assertEqual(got, [["Give it: tiles-key, Ann of the maps", "Give it", 0], [["Unpair / Phone 1", "Unpair / Phone 2"]]])

    def test_undo_that_waits_itself_is_not_said_to_be_done(self):
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<label><input type="checkbox" id="en">Second engine</label>'),
          document.getElementById('en').onchange = (e) => fetch('/api/engines', { method: 'POST', body: JSON.stringify({ do: e.target.checked ? 'allow' : 'deny', engine: 'codex' }) }))""")
        got = self.waits(put, *said("turn it on", "switch Second engine | on"), {"until": "wrote.length", "ms": 4000}, {"sleep": 600}, *said("undo", "undo"), {"until": "!!document.querySelector('.dive-goes')", "ms": 3000}, {"eval": self.ASK}, js("phrase('no')"), {"sleep": 1800}, {"eval": f"[wrote.length, {NOTE}]"})
        self.assertEqual(got, [["Second engine: Disable", "Disable", 1], [1, "Stopped|"]])

    def test_a_module_of_another_hand_waits_to_be_turned_on_and_is_turned_off_at_once(self):
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<label><input type="checkbox" id="mo">tile-server</label>'),
          document.getElementById('mo').onchange = (e) => fetch('/api/modules/enable', { method: 'POST', body: JSON.stringify({ name: 'tile-server', enabled: e.target.checked }) }))""")
        got = self.waits(put, *said("turn the tile server on", "switch tile-server | on"), {"until": "!!document.querySelector('.dive-goes')", "ms": 4000}, {"eval": self.ASK}, {"until": "wrote.length", "ms": 5000}, {"sleep": 500},
                         *said("and off", "switch tile-server | off"), {"until": "wrote.length > 1", "ms": 1200}, {"eval": "[wrote.map((w) => w[1].enabled), !!document.querySelector('.dive-goes')]"})
        self.assertEqual(got, [["tile-server: Enable", "Enable", 0], [[True, False], False]])

    def test_what_waits_does_not_go_when_the_voice_is_turned_off_or_told_to_stop(self):
        put = js("""(window.told = [], document.querySelector('#main').insertAdjacentHTML('afterbegin', '<button id="b">Start anew</button>'),
          document.getElementById('b').onclick = async () => { const r = await fetch('/api/restart', { method: 'POST', body: '{"parts": []}' }); told.push(r.status); })""")
        got = self.waits(put, *said("restart", "press Start anew"), {"sleep": 700}, {"eval": self.ASK}, js("D.stop()"), {"sleep": 2000}, {"eval": "[wrote.length, told]"}, *said("restart", "press Start anew"), {"sleep": 700}, js("D.turn(false)"), {"sleep": 2000}, {"eval": "[wrote.length, told]"})
        self.assertEqual(got, [["Start anew", "Start anew", 0], [0, [403]], [0, [403, 403]]])

    def test_an_executor_is_stopped_by_voice_and_a_switch_that_did_not_move_is_not_said_to_have(self):
        self.ev("session.requested", "maps-1", session_id="s-m1", cwd="/home/x/maps-1", executor=True, raised_by="maps", channel="cli", owner=True)
        self.ev("session.started", "maps-1", session_id="s-m1")
        there = {"until": "D.hub.snapshot().sessions.some((s) => s.name === 'maps-1')", "ms": 6000}
        put = js("""(document.querySelector('#main').insertAdjacentHTML('afterbegin', '<label><input type="checkbox" id="sw">Link hubs</label>'), document.getElementById('sw').onchange = (e) => { e.target.checked = false; })""")
        got = self.waits(there, put, *said("stop maps-1", "act sleep maps-1"), {"until": "wrote.length", "ms": 6000}, {"eval": "[wrote]"},
                         js("(window.n1 = asked.length, phrase('link the hubs'), line('switch Link hubs | on'))"), {"until": "asked.length > n1 + 1", "ms": 5000}, {"eval": "[sees.did.at(-1)]"})
        self.assertEqual(got, [[[["/api/session/stop", {"session": "maps-1"}]]], ["not done: switch Link hubs: it stands as it stood: look what the page asks for"]])

    def test_what_cannot_be_asked_says_why_and_its_buttons_are_not_named(self):
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        busy = {"until": "D.hub.snapshot().sessions.find((s) => s.name === 'maps').state === 'busy'", "ms": 6000}
        got = self.waits(busy, {"sleep": 500}, {"eval": "[D.screen.rows().flat(3).join(' ').match(/.{60}(Stop turn|Put to sleep).{30}/)?.[0] || '']"}, *said("stop design", "act interrupt design", "act unqueue maps", "act explode maps"), {"sleep": 400}, *said("and", "ok"), {"eval": "[wrote.length, ...sees.did]"})
        self.assertEqual(got, [[""], [0, "act interrupt design: no turn of it is running", "act unqueue maps: no message of theirs waits in its queue", "act explode maps: there is no such thing to ask"]])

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
