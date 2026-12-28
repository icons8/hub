"""With a session open the words are said to it (spec d4704025). The owner opened a session and talked to it by voice, and
every phrase was taken apart into commands of the page; of thirteen phrases two reached a session, and each took five
seconds. Now a phrase that is not plainly for the page goes to the open session as it was said, with no model asked."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

js, LINE, MODE = D.js, D.LINE, D.MODE
STATE = "document.querySelector('.dive-state').textContent"
# what leaves the page, and how the core answers: accepted, or as window.answers says
WIRE = js("""(window.sent = [], window.answers = null, window.fetched = window.fetch, window.fetch = (u, o) => { if (!String(u).startsWith('/api/send')) return fetched(u, o);
  if (o?.method !== 'POST') return Promise.resolve(new Response(JSON.stringify({ receipt: 'accepted' }), { status: 200 }));
  const b = JSON.parse(o.body); sent.push([b.session, b.text, b.spoken]); const a = window.answers?.(b) || { ok: true, receipt: 'accepted', client_id: b.client_id }; return Promise.resolve(new Response(JSON.stringify(a), { status: a.ok ? 200 : 409 })); })""")
# the ears tell how long it has been silent: the live words are acted on before the finished text
QUIET = js("(D.turn(false), window.since = performance.now(), D = make({ steady: { hold: 0, think: 0 }, ears: (on) => ({ start: async () => '', hear() {}, stop() {}, tell() {}, drop: (no) => gone.push(no), log: (x) => (window.logged ||= []).push(x),"
           " ask: async (no, text) => { asked.push([no, text]); return {}; }, quiet: () => (window.talks ? 0 : performance.now() - since) }) }), D.turn(true))")
SENT = {"eval": "sent"}


def say(live, final=None, after=1200, still=700):
    """A phrase as the ears bring it: the sound, the live words, the silence, the finished text `after` ms later."""
    out = [js(f"(window.talks = true, D.hear.speech(true), D.hear.live({json.dumps(live)}))"), {"sleep": 200}, js(f"(window.talks = false, since = performance.now() - {still}, D.hear.speech(false, 900, {still}))")]
    return out + ([] if final == "" else [{"sleep": after}, js(f"D.hear.final({json.dumps(final or live)})")])


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Passed(D.Dive):
    def start(self, name="billing"):
        return [*self.at(name), QUIET, WIRE, {"sleep": 200}]

    def evals(self, *steps, name="billing"):
        return [g["eval"] for g in self.page(*self.start(name), *steps) if isinstance(g.get("eval"), list)]

    def test_what_is_said_with_a_session_open_goes_to_it(self):
        got = self.evals({"eval": f"[{STATE}]"}, *say("Make the table shorter", "Make the table shorter."), {"eval": f"[{MODE}, {STATE}, asked.length]"}, {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": f"[{STATE}]"}, SENT)
        self.assertEqual(got, [["Listening, for billing"], ["sending", "Passing to billing", 0], ["Passed to billing"], [["billing", "Make the table shorter.", "sent"]]])

    def test_the_words_of_commands_inside_a_request_are_the_sessions(self):
        for text in ("Open the second part of the report and mend it", "Find where it breaks", "No, without this", "Yes, go on", "Why is it so slow", "Wait, check the numbers first", "Show me the logs", "Yes"):
            with self.subTest(text):
                got = self.evals(*say(text), {"until": "sent.length", "ms": 5000}, {"eval": "[sent, asked.length, location.hash]"})
                self.assertEqual(got, [[[["billing", text, "sent"]], 0, "#/s/billing"]])

    def test_a_plain_request_of_the_page_is_the_pages(self):
        got = self.evals(*say("Open maps"), {"until": "location.hash === '#/s/maps'", "ms": 3000}, *say("Go back"), {"until": "location.hash === '#/s/billing'", "ms": 3000}, *say("Who is waiting for me"), {"sleep": 300}, {"eval": f"[{LINE}, sent.length]"},
                         *say("Stop"), {"sleep": 300}, {"eval": "[sent.length, asked.length]"})
        self.assertEqual((got[0][1], got[1]), (0, [0, 0]))

    def test_a_session_called_by_its_name_gets_the_words(self):
        for text, to in (("Tell maps to check the refunds", "maps"), ("Maps, check the refunds for November", "maps"), ("Tell him to stop", "billing"), ("Look at what maps has said about it", "billing")):
            with self.subTest(text):
                self.assertEqual(self.evals(*say(text), {"until": "sent.length", "ms": 5000}, SENT), [[[to, text, "sent"]]])

    def test_a_word_during_the_ring_makes_it_one_request_and_a_stop_ends_it(self):
        more = self.evals(*say("Make the table shorter", ""), {"until": f"{MODE} === 'sending'", "ms": 2000}, *say(" and send me the numbers", ""), {"sleep": 700}, js("D.hear.final('Make the table shorter and send me the numbers')"), {"until": "sent.length", "ms": 5000}, {"sleep": 1700}, SENT)
        self.assertEqual(more, [[["billing", "Make the table shorter and send me the numbers", "sent"]]])
        for stop in (js("D.hear.speech(true)"), js("D.hear.live('stop')")), (js("D.stop()"),), ({"mclick": ".dive-state"},):
            with self.subTest(len(stop)):
                got = self.evals(*say("Make the table shorter"), {"until": f"{MODE} === 'sending'", "ms": 2000}, *stop, {"sleep": 2500}, {"eval": "[sent.length, document.getElementById('msg').value]"})
                self.assertEqual(got, [[0, ""]])

    def test_a_knock_during_the_ring_loses_nothing(self):
        got = self.evals(*say("Make the table shorter"), {"until": f"{MODE} === 'sending'", "ms": 2000}, js("D.hear.speech(true)"), {"sleep": 300}, js("D.hear.speech(false, 60, 0)"), {"sleep": 300}, {"eval": "[sent.length]"}, {"until": "sent.length === 1", "ms": 5000}, SENT)
        self.assertEqual(got, [[0], [["billing", "Make the table shorter", "sent"]]])

    def test_the_finished_text_is_what_goes(self):
        # it says something else: shown; it is a request of the page: that is done and nothing goes; it is said to another one
        other = self.evals(*say("Make the tables order", "Make the table shorter."), {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": f"[sent[0][1], {LINE}]"})
        self.assertEqual(other, [["Make the table shorter.", "\u00abMake the table shorter.\u00bb|"]])
        page = self.evals(*say("Open naps please", "Open maps, please."), {"until": "location.hash === '#/s/maps'", "ms": 4000}, {"sleep": 2000}, SENT)
        self.assertEqual(page, [[]])
        whom = self.evals(*say("Mops check the refunds now", "Maps, check the refunds now."), {"until": "sent.length", "ms": 4000}, SENT)
        self.assertEqual(whom, [[["maps", "Maps, check the refunds now.", "sent"]]])

    def test_words_whose_text_never_comes_stay_in_the_field(self):
        got = self.evals(*say("Make the table shorter", ""), {"until": "document.getElementById('msg').value", "ms": 9000}, {"eval": f"[document.getElementById('msg').value, sent.length, {LINE}]"},
                         # and its text comes after all: it goes, and the field is empty again
                         js("D.hear.final('Make the table shorter.')"), {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": "[document.getElementById('msg').value, sent.length]"})
        self.assertEqual(got[0][:2], ["Make the table shorter", 0])
        self.assertIn("I didn't hear it to the end", got[0][2])
        self.assertEqual(got[1], ["", 1])

    def test_a_refused_message_leaves_the_words_in_the_field_or_on_the_plate(self):
        no = js("answers = (b) => ({ ok: false, receipt: 'refused', error: 'billing is gone', client_id: b.client_id })")
        got = self.evals(no, *say("Make the table shorter"), {"until": "sent.length", "ms": 4000}, {"sleep": 300}, {"eval": f"[document.getElementById('msg').value, {LINE}]"})
        self.assertEqual(got[0][0], "Make the table shorter")
        self.assertIn("billing is gone", got[0][1])
        full = self.evals(no, js("D.acts.write('billing', 'my own words').run()"), *say("Make the table shorter"), {"until": "sent.length", "ms": 4000}, {"sleep": 300}, {"eval": f"[document.getElementById('msg').value, {LINE}]"},
                          js("answers = null"), {"mclick": ".dive-press"}, {"until": "sent.length === 2", "ms": 5000}, SENT)
        self.assertEqual(full[0], ["my own words", "billing is gone: \u00abMake the table shorter\u00bb|Pass to billing"])
        self.assertEqual(full[1][1][:2], ["billing", "Make the table shorter"])

    def test_the_hub_instead_goes_at_once(self):
        got = self.evals(js("(D.hub.snapshot().sessions.push({ name: 'hub', kind: 'hub', state: 'ready', status: 'idle' }), 1)"), *say("Make the table shorter", after=300), {"until": f"{MODE} === 'sending'", "ms": 2000}, {"mclick": ".dive-side"}, {"until": "sent.length", "ms": 1200}, SENT)
        self.assertEqual(got, [[["hub", "Make the table shorter", "sent"]]])

    def test_nothing_the_model_failed_at_is_lost(self):
        got = self.page(*self.at("billing"), js("location.hash = '#/settings/general'"), {"sleep": 500}, WIRE, js("D.hub.snapshot().sessions.push({ name: 'hub', kind: 'hub', state: 'ready', status: 'idle' })"), js("phrase('sort out why the build fell')"),
                        js("D.hear.answer({ no: asked.at(-1)[0], text: '?' })"), {"sleep": 200}, {"eval": LINE}, {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 4000}, SENT)
        self.assertIn("sort out why the build fell|Pass to the hub".replace("fell|", "fell\u201d|"), got[-4]["eval"])
        self.assertEqual(got[-1]["eval"], [["hub", "sort out why the build fell", "sent"]])

    def test_the_log_tells_when_the_plate_said_whom_it_goes_to(self):
        got = self.evals(*say("Make the table shorter"), {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": "logged.filter((x) => x.k === 'phrase').map((x) => [x.how, x.rule, x.act > 0 && x.act < 1500, x.ms < 4500])"})
        self.assertEqual(got, [[["done", "direct", True, True]]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits the page's, and those run in their own modules."""
    return unittest.TestSuite(Passed(n) for n in Passed.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
