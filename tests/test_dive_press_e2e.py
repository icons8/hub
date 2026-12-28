"""Voice control presses anything on the page by its words (modules/web/bundled/dive/controls.js); what a press does decides
whether it is the voice's: every control of every section is pressed here as the voice would, and the page must not send
the hub one write beyond the short list of the reversible ones."""
import json
import unittest

from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.test_dive_e2e import js

WRITES = """(() => { window.wrote = []; const f = window.fetch; window.fetch = (u, o) => { if ((o?.method || 'GET') !== 'GET') wrote.push(new URL(u, location).pathname + ' ' + (o.body || '')); return f(u, o); }; })()"""
# each control in turn: a step of the runner, its end, and back to the page it was on
ALL = """import('/ext/dive/controls.js').then(async (m) => { const at = location.hash, done = window.pressed = []; confirm = alert = () => false;
  for (const title of m.controls().filter((c) => c.option === undefined).map((c) => c.title)) {
    const c = m.controls().find((x) => x.title === title);
    if (!c || /^#[/]s[/]/.test(c.node.getAttribute('href') || '')) continue;
    window.pressing = title; await m.press(c, null, 'yours').run(); done.push(title);
    for (const d of document.querySelectorAll('dialog[open]')) d.close('');
    if (location.hash !== at) { location.hash = at; await new Promise((r) => setTimeout(r, 120)); }
  }
  window.over = 1; })"""


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Press(D.Dive):
    def sweep(self, at):
        got = self.page(*self.at(), js(WRITES), js(f"location.hash = {json.dumps(at)}"), {"sleep": 700}, js(ALL),
                        {"until": "window.over === 1", "ms": 45000}, {"sleep": 300}, {"eval": "[pressed.length, wrote]"})
        n, wrote = got[-1]["eval"]
        self.assertTrue(got[-3]["until"])
        self.assertGreater(n, 1)
        bad = [w for w in wrote if w.split(" ")[0] not in ("/api/seen", "/api/hold", "/api/session/model", "/api/session/effort", "/api/send/receipt", "/api/paths")
               and w != '/api/setup/run {"step":"doctor"}'
               and not (w.startswith("/api/settings/set") and json.loads(w.split(" ", 1)[1])["key"] in ("language", "timezone", "sidebar.roles"))]
        self.assertEqual(bad, [])
        self.assertFalse([e["type"] for e in self.spooled() if not any(x in e["type"] for x in ("seen", "model", "effort", "settings.changed"))])


# one test per place: each is a page of its own, and they run side by side
for at in ("s/billing", "schedule", "settings/general", "settings/theme", "settings/plugins", "settings/accounts", "settings/about", "settings/modules", "settings/secrets"):
    setattr(Press, "test_no_control_writes_what_is_the_persons_" + at.replace("/", "_"), lambda self, at=at: self.sweep("#/" + at))
for name in [k for k in dir(D.Dive) if k.startswith("test_")]:   # its helpers only, not its tests again
    setattr(Press, name, None)


@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Words(D.Dive):
    def test_a_tab_a_switch_and_a_menu_item_are_pressed_by_their_words(self):
        got = self.page(*self.at(), js("phrase('press Detailed')"), {"until": "!!document.querySelector('#main [aria-pressed=true]') && [...document.querySelectorAll('#main [aria-pressed=true]')].some((b) => b.textContent.trim() === 'Detailed')", "ms": 4000},
                        js("phrase('undo')"), {"until": "[...document.querySelectorAll('#main [aria-pressed=true]')].some((b) => b.textContent.trim() === 'Brief')", "ms": 4000},
                        js("phrase('open settings look')"), {"until": "location.hash === '#/settings/theme'", "ms": 4000}, {"sleep": 400},
                        js("phrase('turn on large pictures')"), {"sleep": 600}, {"eval": "[asked.length, document.querySelector('.dive-state').textContent]"})
        self.assertEqual(got[-1]["eval"], [0, "Pressed “Large pictures”"])

    def test_what_a_press_would_do_decides_not_its_words(self):
        # a plugin's button with an innocent caption that deletes, and one that only draws
        put = """(() => { const add = (text, go) => { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.onclick = go; document.querySelector('#main .head, #main header, #main').append(b); };
          add('Tidy up', () => fetch('/api/session/remove', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify({ sessions: ['maps'] }) }).then((r) => { window.answer = r.status; }));
          add('Paint blue', () => { window.blue = 1; }); })()"""
        got = self.page(*self.at(), js(put), js("phrase('press tidy up')"), {"until": "document.querySelector('.dive-first').textContent.startsWith('Only')", "ms": 4000},
                        js("phrase('press paint blue')"), {"until": "window.blue === 1", "ms": 4000}, {"eval": "[window.answer, asked.length]"})
        self.assertEqual(got[-1]["eval"], [403, 0])
        self.assertFalse([e for e in self.spooled() if "remove" in e["type"]])

    def test_a_control_drawn_anew_is_pressed_by_its_present_state_and_only_when_it_is_the_one(self):
        put = """(() => { const box = document.createElement('div'); box.id = 'box'; document.querySelector('#main').append(box); window.hits = [];
          window.draw = (rows) => { box.innerHTML = ''; for (const [text, on] of rows) { const b = document.createElement('button'); b.type = 'button'; b.textContent = text; b.setAttribute('aria-pressed', on); b.onclick = () => hits.push(text + on); box.append(b); } };
          draw([['Loud', false], ['Copy it', false], ['Paint', false]]); })()"""
        step = "(import('/ext/dive/controls.js').then((m) => { const c = m.controls().find((x) => x.title === %s); D.runner.start([m.press(c, true, 'x', () => m.alone(c.id))]); draw(%s); }), 1)"
        for title, rows, hits in (("Paint", [["Paint", False]], ["Paintfalse"]), ("Loud", [["Loud", True]], []), ("Copy it", [["Copy it", False], ["Copy it", False]], [])):
            with self.subTest(title):
                got = self.page(*self.at(), js(put), {"eval": step % (json.dumps(title), json.dumps(rows))}, {"sleep": 900}, {"eval": "hits"})
                self.assertEqual(got[-1]["eval"], hits)

    def test_what_the_page_asks_by_itself_is_not_taken_for_the_presss_doing(self):
        put = """(() => { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Paint blue'; const ask = (u, d) => fetch(u, { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: JSON.stringify(d) });
          b.onclick = () => { ask('/api/paths', { items: [] }); ask('/api/setup/run', { step: 'doctor' }); window.blue = 1; }; document.querySelector('#main').append(b); })()"""
        got = self.page(*self.at(), js(put), js("phrase('press paint blue')"), {"until": "window.blue === 1", "ms": 4000}, {"sleep": 500}, {"eval": "document.querySelector('.dive-state').textContent"})
        self.assertEqual(got[-1]["eval"], "Pressed \u201cPaint blue\u201d")

    def test_the_send_button_and_a_deleting_one_are_shown_not_pressed(self):
        got = self.page(*self.at("billing"), js("(document.getElementById('msg').value = 'hi', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"),
                        {"sleep": 2100}, js("phrase('press send')"), {"sleep": 700}, {"eval": f"[{D.LINE}, document.getElementById('msg').value]"})
        self.assertIn("Only your own press", got[-1]["eval"][0])
        self.assertEqual(got[-1]["eval"][1], "hi")
        self.assertFalse([e for e in self.spooled() if e["type"] == "message.received"])

    def test_what_is_put_off_by_a_timer_is_under_the_guard_too(self):
        put = """(() => { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Tidy later';
          b.onclick = () => setTimeout(() => fetch('/api/queue/cancel', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: '{}' }).then((r) => { window.answer = r.status; }), 3200); document.querySelector('#main').append(b); })()"""
        got = self.page(*self.at(), js(put), js("phrase('press tidy later')"), {"until": "!!window.answer", "ms": 7000}, {"eval": "answer"})
        self.assertEqual(got[-1]["eval"], 403)

    def test_undo_takes_back_the_press_itself_and_nothing_near_it(self):
        two = """(() => { const box = document.createElement('div'); box.innerHTML = '<button type=button aria-pressed=true>Loud</button><button type=button>Open the drawer</button><button type=button>Turn off sounds</button>';
          window.hits = []; for (const b of box.children) b.onclick = () => hits.push(b.textContent); document.querySelector('#main').append(box); })()"""
        got = self.page(*self.at(), js(two), js("phrase('press open the drawer')"), {"until": "hits.length === 1", "ms": 4000}, {"sleep": 400}, js("phrase('undo')"), {"sleep": 300},
                        js("phrase('turn off sounds')"), {"until": "hits.length === 2", "ms": 4000}, {"eval": "hits"})
        self.assertEqual(got[-1]["eval"], ["Open the drawer", "Turn off sounds"])

    def test_the_persons_own_press_after_the_cross_is_theirs(self):
        got = self.page(*self.at(), js("phrase('press Detailed')"), {"sleep": 500}, js("D.turn(false)"),
                        js("fetch('/api/queue/cancel', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: '{}' }).then((r) => { window.answer = r.status; })"), {"until": "!!window.answer", "ms": 3000}, {"eval": "answer"})
        self.assertNotEqual(got[-1]["eval"], 403)

    def test_the_persons_own_press_right_after_the_voices_is_theirs(self):
        # the hand on the page lifts the guard at once, with the microphone still on
        put = """(() => { const b = document.createElement('button'); b.type = 'button'; b.textContent = 'Paint blue'; b.onclick = () => { window.blue = 1; }; document.querySelector('#main').append(b);
          window.write = () => fetch('/api/queue/cancel', { method: 'POST', headers: { 'X-Hub': '1', 'Content-Type': 'application/json' }, body: '{}' }).then((r) => { (window.answers ||= []).push(r.status === 403); }); })()"""
        hand = "document.querySelector('#main').dispatchEvent(new %s('%s', { bubbles: true }))"
        got = self.page(*self.at(), js(put), js("phrase('press paint blue')"), {"until": "window.blue === 1", "ms": 4000},
                        js(hand % ("WheelEvent", "wheel")), js("write()"), {"until": "answers?.length === 1", "ms": 1500}, {"mclick": "#main .feed"}, js("write()"), {"until": "answers.length === 2", "ms": 3000}, {"eval": "[...answers, D.on]"})
        self.assertEqual(got[-1]["eval"], [True, False, True])   # a scroll starts nothing: the guard stands
        # the voice has gone off by itself: the guard stands its time, and the person's click lifts it all the same
        got = self.page(*self.at(), js(put), js("phrase('press paint blue')"), {"until": "window.blue === 1", "ms": 4000}, js("D.turn(false, 'failed')"), js("write()"), {"until": "answers?.length === 1", "ms": 1500},
                        {"mclick": "#main .feed"}, js("write()"), {"until": "answers.length === 2", "ms": 1500}, {"eval": "[...answers, D.on]"})
        self.assertEqual(got[-1]["eval"], [True, False, False])


for name in [k for k in dir(D.Dive) if k.startswith("test_")]:
    setattr(Words, name, None)
