"""Voice control in Chrome (spec d4704025, the bundled plugin "dive"), without ears and without a model: a phrase is handed
to it as the ears would, and the model's answer as the server would bring it, a piece at a time. What the owner turned down in
the version before: it sent every phrase on to a session instead of answering, did one thing a phrase, printed their own
words back and filled the plate with words of its own. Here the model decides and the page does its lines in order."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest
from unittest import mock

from tests import test_web_e2e as E
from tests.fakes import cut

SHOTS = os.environ.get("HUB_TEST_SHOTS")
# the ears of the test: what is asked of the model is kept (asked, sees), nothing answers by itself
UP = [{"until": "document.querySelectorAll('#list li[data-s]').length > 1", "ms": 8000},
      {"until": "!!document.querySelector('.live-nav')", "ms": 8000},   # the plugin is up, its item in the ☰ menu
      {"eval": """import('/ext/dive/main.js').then((m) => { window.asked = []; window.gone = []; window.logged = [];
        window.D = m.createDive(m.dive.hub, { ears: () => ({ start: async () => '', hear() {}, stop() {}, log: (x) => logged.push(x),
          ask: async (no, text, ctx) => { window.sees = ctx; asked.push([no, text]); return window.unheard || {}; }, drop: (no) => gone.push(no) }), swap: 0 });
        window.phrase = (text) => { D.hear.speech(true); D.hear.live(text); D.hear.speech(false); D.hear.final(text); };
        window.part = (text, no) => D.hear.part({ no: no || asked.at(-1)[0], text });
        window.line = (text, why, no) => D.hear.line({ no: no || asked.at(-1)[0], text, why });
        return !!D; })"""},
      {"until": "!!window.D", "ms": 5000}, {"eval": "(D.turn(true), 1)"}]
# what leaves the page for a session, and how the core answers: accepted, or as window.answers says
WIRE = {"eval": """(window.sent = [], window.answers = null, window.fetched = window.fetch, window.fetch = (u, o) => { if (!String(u).startsWith('/api/send')) return fetched(u, o);
  if (o?.method !== 'POST') return Promise.resolve(new Response(JSON.stringify({ receipt: 'accepted' }), { status: 200 }));
  const b = JSON.parse(o.body); sent.push([b.session, b.text, b.spoken]); const a = window.answers?.(b) || { ok: true, receipt: 'accepted', client_id: b.client_id }; return Promise.resolve(new Response(JSON.stringify(a), { status: a.ok ? 200 : 409 })); }, 1)"""}
SIGN = "document.querySelector('.dive-sign').dataset.sign"
# what stands under the plate: its text and the small line or the press after it; "" — nothing
NOTE = "(document.querySelector('.dive-note').hasAttribute('data-on') ? document.querySelector('.dive-first').textContent + '|' + document.querySelector('.dive-more').textContent : '')"
LINE = NOTE
MODE = "document.querySelector('.dive').dataset.mode"


def js(code):
    return {"eval": f"({code}, 1)"}


def mode(want, ms=5000):
    return {"until": f"{MODE} === {json.dumps(want)}", "ms": ms}


def said(text, *lines):
    """A phrase and the whole answer of the model to it."""
    return [js(f"phrase({json.dumps(text)})"), js(f"line({json.dumps(chr(10).join(lines))})")]


@cut.needs("listen")   # a build without the ears has no such plugin (tests/test_bundled_plugins.py); the classes on this one go with it
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Dive(E.PageInChrome):
    def setUp(self):
        super().setUp()
        cfg = os.path.join(self.state, "hub.json")
        with open(cfg, "w") as f:
            json.dump({"update": {"enabled": False}, "language": "en", "extensions": {"dive": {"enabled": True}}}, f)
        env = mock.patch.dict(os.environ, {"HUB_CONFIG": cfg})
        env.start()
        self.addCleanup(env.stop)
        for n in ("maps", "billing", "design"):
            self.ev("session.requested", n, session_id="s-" + n, cwd="/home/x/" + n, channel="cli", owner=True)
            self.ev("session.started", n, session_id="s-" + n)

    def at(self, name="design"):
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"}, *UP, WIRE]

    def evals(self, *steps, name="design"):
        return [g["eval"] for g in self.page(*self.at(name), *steps) if isinstance(g.get("eval"), list)]

    def test_the_answer_grows_on_the_plate_and_their_words_are_not_there(self):
        got = self.evals(js("phrase('so what is going on')"), {"eval": f"[{SIGN}, {NOTE}]"},
                         js("part('say Maps has fin')"), {"eval": f"[{SIGN}, {NOTE}]"}, js("part('ished the tiles.\\nsay Billing waits')"), {"eval": f"[{NOTE}]"},
                         js("line('say Maps has finished the tiles.\\nsay Billing waits for you.')"), {"eval": f"[{SIGN}, {NOTE}, sent.length]"},
                         {"eval": "[document.querySelector('.dive').innerText.includes('going on'), [...document.querySelectorAll('.dive-cloud > *')].length]"})
        self.assertEqual(got, [["dots", ""], ["dots", "Maps has fin|"], ["Maps has finished the tiles. Billing waits|"],
                               ["wave", "Maps has finished the tiles. Billing waits for you.|", 0], [False, 2]])   # the plate: the sign and the cross

    def test_a_name_in_the_answer_opens_its_session(self):
        got = self.page(*self.at(), *said("what about billing", "say billing waits for the price list."), {"mclick": ".dive-name"},
                        {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"eval": "document.querySelector('.dive-name')?.textContent || ''"})
        self.assertEqual(got[-1]["eval"], "billing")

    def test_the_lines_are_done_in_their_order(self):
        # "open maps and tell it to rebuild": opened, then their words go to it, though it was not on the screen
        got = self.evals(*said("open maps and tell it to build the tiles anew", "open maps", "pass maps | build the tiles anew"),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": f"[location.hash, sent, {NOTE}]"})
        self.assertEqual(got, [["#/s/maps", [["maps", "build the tiles anew", "sent"]], "Opened maps. Sent to maps|"]])

    def test_work_goes_to_the_session_whole_as_it_was_said(self):
        text = "Make the table shorter, and why is it so slow, check that first"
        got = self.evals(*said(text, "pass billing"), {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": f"[sent, location.hash, {NOTE}]"})
        self.assertEqual(got, [[[["billing", text, "sent"]], "#/s/design", "Sent to billing|"]])

    def test_an_answer_and_the_words_passed_on_stand_together(self):
        got = self.evals(*said("why did the release stop", "say I do not see why, asking maps.", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": f"[sent, {NOTE}]"})
        self.assertEqual(got, [[[["maps", "why did the release stop", "sent"]], "I do not see why, asking maps.|Sent to maps"]])

    def test_words_wait_while_the_person_goes_on_and_leave_as_one_message(self):
        got = self.evals(js("phrase('Take the new price list')"), js("(D.hear.speech(true), D.hear.live('and'))"), js("line('pass billing', '', 1)"), {"sleep": 300}, {"eval": "[sent.length]"},
                         js("(D.hear.speech(false), D.hear.final('and send it to the client by Friday'))"), js("line('pass billing')"),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": "[sent]"})
        self.assertEqual(got, [[0], [[["billing", "Take the new price list and send it to the client by Friday", "sent"]]]])

    def test_a_phrase_said_in_two_pieces_goes_whole(self):
        got = self.evals(*said("Tell billing that", "..."), {"eval": f"[sent.length, {NOTE}]"}, *said("the price list is ready", "pass billing"),
                         {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[0, ""], [[["billing", "Tell billing that the price list is ready", "sent"]]]])

    def test_undo_keeps_back_the_words_that_have_not_left(self):
        got = self.evals(js("phrase('Delete the old tiles')"), js("(D.hear.speech(true), D.hear.live('no'))"), js("line('pass maps', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('no, give it to billing'))"), js("line('undo\\npass billing | Delete the old tiles')"),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": "[sent]"})
        self.assertEqual(got, [[[["billing", "Delete the old tiles", "sent"]]]])

    def test_stop_drops_what_was_not_done_and_the_words_stay_on_the_plate(self):
        got = self.evals(js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"),
                         js("(D.hear.live('wait'), D.hear.speech(false), D.hear.final('Wait.'))"), {"sleep": 400}, {"eval": f"[sent.length, asked.length, {NOTE}]"},
                         {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[0, 1, "Stopped: «Delete the old tiles»|Pass to maps"], [[["maps", "Delete the old tiles", "draft"]]]])

    def test_an_answer_about_a_phrase_that_was_stopped_is_not_done(self):
        got = self.evals(js("phrase('open billing')"), js("(D.hear.speech(true), D.hear.live('stop'), D.hear.speech(false), D.hear.final('Stop'))"),
                         js("line('open billing', '', 1)"), {"sleep": 500}, {"eval": f"[location.hash, asked.length, gone, {NOTE}]"})
        self.assertEqual(got, [["#/s/design", 1, [1], "Stopped|"]])

    def test_talk_nearby_and_a_remark_change_nothing(self):
        got = self.evals(*said("Mum, I will call you back", "-"), *said("I see", "ok"), {"sleep": 300}, {"eval": f"[location.hash, sent.length, {NOTE}, {SIGN}]"})
        self.assertEqual(got, [["#/s/design", 0, "", "wave"]])

    def test_no_answer_of_the_model_loses_no_words(self):
        got = self.evals(js("phrase('Make the table shorter')"), js("line('', 'failed')"), {"sleep": 400}, {"eval": f"[{NOTE}, sent.length]"},
                         {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got[0][1], 0)
        self.assertIn("«Make the table shorter»|Pass to design", got[0][0])
        self.assertEqual(got[1], [[["design", "Make the table shorter", "draft"]]])

    def test_a_name_that_is_not_here_sends_nothing(self):
        got = self.evals(*said("Tell the lawyers to check it", "pass lawyers", "open lawyers"), {"sleep": 400}, {"eval": f"[sent.length, location.hash, {NOTE}]"},
                         *said("and now", "ok"), {"eval": "[sees.did]"})
        self.assertEqual(got[0], [0, "#/s/design", "«Tell the lawyers to check it»|Pass to design"])
        self.assertEqual(got[1], [["pass lawyers: there is no such session, the words were not sent", "open lawyers: there is no such thing here"]])

    def test_a_refusal_of_the_core_is_told_and_the_words_stay(self):
        got = self.evals(js("window.answers = () => ({ ok: false, error: 'maps is not here any more' })"), *said("Build it", "pass maps"),
                         {"until": f"{NOTE} !== ''", "ms": 5000}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [["maps is not here any more: «Build it»|Pass to maps"]])

    def test_the_model_is_told_the_screen_and_what_became_of_its_lines(self):
        got = self.evals(*said("open billing", "open billing"), {"until": "location.hash === '#/s/billing'", "ms": 5000}, {"sleep": 300},
                         *said("and what is there", "say Nothing yet."), {"eval": "[sees.did, sees.screen[0], sees.screen.some((r) => r.join('').includes('the session billing')), sees.screen.some((r) => r.join('').includes('to-settings'))]"})
        self.assertEqual(got, [[["done: open billing"], ["SCREEN"], True, True]])

    def test_the_secrets_are_not_read_to_the_model(self):
        got = self.evals(js("location.hash = '#/settings/secrets'"), {"sleep": 500}, js("phrase('what is here')"), {"eval": "[sees.screen]"})
        self.assertEqual(got, [[[["SCREEN"], ["On the screen: the secrets. It is not read."]]]])

    def test_send_said_alone_sends_the_field_without_the_model(self):
        got = self.page(*self.at("billing"), js("D.runner.start([D.acts.write('billing', 'check the refunds')])"), {"until": "document.getElementById('msg').value !== ''", "ms": 4000}, {"sleep": 300},
                        js("phrase('send')"), {"sleep": 600}, {"eval": f"[asked.length, document.getElementById('msg').value, {NOTE}]"})
        # the core of this test takes no words sent by voice: the page says so, and the field is as it was
        self.assertEqual(got[-1]["eval"], [0, "check the refunds", "Send it with the button|"])

    def test_esc_and_a_press_on_the_sign_stop_what_is_being_done(self):
        self.ev("turn.started", "design", marker=None, prompt_head="x")
        got = self.page(*self.at(), js("D.run([D.acts.open('billing'), D.acts.write('billing', 'x')])"), {"until": "document.querySelector('.dive').hasAttribute('data-aim')", "ms": 4000},
                        {"eval": SIGN}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{SIGN}, D.on, document.getElementById('msg')?.value || '']"}, {"key": "Escape"}, {"sleep": 300})
        self.assertEqual((got[-6]["eval"], got[-3]["eval"]), ("stop", ["wave", True, ""]))
        self.assertFalse([e for e in self.spooled() if "interrupt" in e["type"]], "the late Esc went to the session")

    def test_the_cross_turns_it_off_and_the_log_has_numbers_only(self):
        got = self.page(*self.at(), *said("so what is going on", "say All is quiet."), {"sleep": 200}, {"mclick": ".dive-off"}, {"sleep": 300},
                        {"eval": "[D.on, !!document.querySelector('.dive'), logged.map((x) => x.k), logged.find((x) => x.k === 'phrase').kind, JSON.stringify(logged).includes('quiet')]"})
        self.assertEqual(got[-1]["eval"], [False, False, ["on", "phrase", "off"], "say", False])

    def test_snapshots(self):
        if not SHOTS:
            self.skipTest("HUB_TEST_SHOTS is not set")
        self.ev("turn.started", "billing", marker=None, prompt_head="x")
        self.ev("session.said", "billing", text="The refunds of November are counted: 214, two do not match the bank. The letter to the bank is ready and waits for your word.")
        states = (("listening", []), ("thinking", [js("phrase('so what is going on')")]),
                  ("answer", said("so what is going on", "say maps has finished the tiles of the north, the south takes two more hours. billing has counted the refunds and waits for your word about the letter to the bank. Nothing else needs you now.")),
                  ("passed", [*said("Build it", "pass maps"), {"until": "sent.length", "ms": 5000}]),
                  ("kept", [js("phrase('Make the table shorter and drop the last column')"), js("line('', 'failed')")]))
        for theme in ("classic", "clean"):
            for look in ("light", "dark"):
                for width in (390, 1400):
                    for name, steps in states:
                        self.page({"go": "about:blank"}, {"local": {"hub.theme": json.dumps({"id": f"core:{theme}"})}}, *self.at("billing"), *steps, {"sleep": 500},
                                  {"shot": os.path.join(SHOTS, f"dive-{name}-{theme}-{look}-{width}.png"), "theme": look, "width": width, "height": 700})
