"""With a session open the words are said to it (spec d4704025). The owner opened a session and talked to it by voice, and
every phrase was taken apart into commands of the page; of thirteen phrases two reached a session, and each took five
seconds. Now a phrase that is not plainly for the page goes to the open session as it was said."""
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
# the ears tell how long it has been silent: the live words are acted on before the finished text. The model that decides says of
# every phrase that it is work for the session; `mute` — it says nothing by itself (test_dive_screen_e2e)
QUIET = js("(D.turn(false), window.since = performance.now(), D = make({ steady: { hold: 0, think: 0, swap: 0 }, ears: (on) => ({ start: async () => '', hear() {}, stop() {}, drop: (no) => gone.push(no), log: (x) => (window.logged ||= []).push(x),"
           " ask: async (no, text, ctx) => { window.sees_ = ctx; asked.push([no, text]); if (!window.mute) setTimeout(() => D.hear.line({ no, text: 'pass billing' }), 30); return {}; }, quiet: () => (window.talks ? 0 : performance.now() - since) }) }), D.turn(true))")
SENT = {"eval": "sent"}
# whom a phrase is said to with "billing" open: to it, to the page itself
TO_SESSION = (
    "open the second part of the report and mend it", "find where it breaks", "no without this", "why is it so slow",
    "yes go on", "make it shorter and drop the table", "show me the logs of the last hour",
    "close this task and begin the next one", "open the settings file and look at the port", "give me three options",
    "what are you doing now", "are you done", "wait check the numbers first", "undo the last change in the code",
    "press the sign in button in the browser and tell me what happens", "turn on type checking in the project",
    "search the web for how others do it", "go on", "yes", "no", "put it back as it was in the last version",
    "tell me when you finish", "ask me if something is not clear", "remind me of it tomorrow",
    "go down the list and check each item", "what is the next step", "switch to the other branch", "open a pull request",
    "show me what came out", "look at what maps has said and take it into account", "what is new in this version",
    "turn off debugging", "okay and now the same for french", "he said the button has moved mend it")
TO_PAGE = (
    "open maps", "show the schedule", "go back", "close it", "scroll down", "to the end", "who is waiting for me",
    "who is working", "how much of the limit is left", "what is design doing", "open settings", "next", "stop", "to the list")


def say(live, final=None, after=1200, still=700):
    """A phrase as the ears bring it: the sound, the live words, the silence, the finished text `after` ms later."""
    out = [js(f"(window.talks = true, D.hear.speech(true), D.hear.live({json.dumps(live)}))"), {"sleep": 200}, js(f"(window.talks = false, since = performance.now() - {still}, D.hear.speech(false, 900, {still}))")]
    return out + ([] if final == "" else [{"sleep": after}, js(f"D.hear.final({json.dumps(final or live)})")])


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Passed(D.Dive):
    HUB = js("D.hub.snapshot().sessions.push({ name: 'hub', kind: 'hub', state: 'ready', status: 'idle' })")

    def start(self, name="billing"):
        return [*self.at(name), QUIET, WIRE, {"sleep": 200}]

    def evals(self, *steps, name="billing"):
        return [g["eval"] for g in self.page(*self.start(name), *steps) if isinstance(g.get("eval"), list)]

    def test_what_is_said_with_a_session_open_goes_to_it(self):
        got = self.evals({"eval": f"[{STATE}]"}, *say("Make the table shorter", "Make the table shorter."), {"eval": f"[{MODE}, {STATE}]"}, {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": f"[{STATE}]"}, SENT)
        self.assertEqual(got, [["Listening, for billing"], ["sending", "Passing to billing"], ["Passed to billing"], [["billing", "Make the table shorter.", "sent"]]])

    def test_the_words_of_commands_inside_a_request_are_the_sessions(self):
        for text in ("Open the second part of the report and mend it", "Find where it breaks", "No, without this", "Yes, go on", "Why is it so slow", "Wait, check the numbers first", "Show me the logs", "Yes", "No", "Go on", "Send it", "Undo", "Open it and find the error", "Let maps go out at nine"):
            with self.subTest(text):
                got = self.evals(*say(text), {"until": "sent.length", "ms": 5000}, {"eval": "[sent, location.hash]"})
                self.assertEqual(got, [[[["billing", text, "sent"]], "#/s/billing"]])

    def test_whom_each_phrase_is_said_to(self):
        got = self.evals({"eval": f"{json.dumps(TO_SESSION)}.filter((x) => D.whom(x) !== 'billing')"}, {"eval": f"{json.dumps(TO_PAGE)}.filter((x) => D.whom(x) !== '')"})
        self.assertEqual(got, [[], []])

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
        for steps in ([*say("Make the table shorter", after=300), {"until": f"{MODE} === 'sending'", "ms": 2000}, {"mclick": ".dive-side"}],
                      # pressed before the finished text has come
                      [*say("Make the table shorter", ""), {"until": f"{MODE} === 'sending'", "ms": 2000}, {"mclick": ".dive-side"}, {"sleep": 300}, js("D.hear.final('Make the table shorter')")]):
            with self.subTest(len(steps)):
                got = self.evals(self.HUB, *steps, {"until": "sent.length", "ms": 1200}, {"sleep": 2000}, SENT)
                self.assertEqual(got, [[["hub", "Make the table shorter", "sent"]]])

    def test_one_thing_stands_at_the_right_while_the_person_speaks_into_the_ring(self):
        see = "[document.querySelector('.dive-state').textContent, ['.dive-side', '.dive-help'].filter((q) => document.querySelector(q).offsetWidth).join()]"
        got = self.evals(self.HUB, *say("Make the table shorter"), {"until": f"{MODE} === 'sending'", "ms": 2000}, js("(D.hear.speech(true), D.hear.live('yes'))"), {"sleep": 100}, {"eval": see}, js("D.stop()"), {"sleep": 200}, {"eval": see})
        self.assertEqual(got[0], ["Listening", ".dive-side"])
        self.assertEqual(got[1][1], ".dive-help")

    def test_a_message_whose_fate_is_not_known_keeps_its_words_and_its_number(self):
        got = self.evals(js("(window.ids = [], window.asks = window.fetch, window.fetch = (u, o) => { if (o?.method === 'POST' && String(u).startsWith('/api/send')) { ids.push(JSON.parse(o.body).client_id); if (ids.length === 1) return Promise.reject(new TypeError('x')); }"
                            " if (String(u).startsWith('/api/send/receipt')) return Promise.resolve(new Response('{}', { status: 500 })); return asks(u, o); })"),
                         *say("Make the table shorter"), {"until": "ids.length === 1", "ms": 4000}, {"sleep": 200}, {"mclick": ".dive-state"}, {"until": f"({LINE}).startsWith(\"I don't know\")", "ms": 24_000}, {"eval": f"[{LINE}]"}, {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 3000}, {"sleep": 200}, {"eval": f"[ids[0] === ids[1], sent[0][1], {LINE}]"})
        self.assertEqual(got, [["I don't know whether billing got it: \u00abMake the table shorter\u00bb|Pass to billing"], [True, "Make the table shorter", "Passed to billing|"]])

    def test_two_phrases_do_not_lose_each_other(self):
        # the text of the first one never comes: it is on the plate or in the field, and the second one goes
        got = self.evals(*say("Make the table shorter", ""), {"sleep": 2600}, *say("Check the refunds for November", ""), {"sleep": 1500}, js("D.hear.final('Check the refunds for November.')"), {"until": "sent.length", "ms": 9000}, {"sleep": 300},
                         {"eval": "[sent.map((x) => x[1]), document.getElementById('msg').value]"})
        self.assertEqual(got, [[["Check the refunds for November."], "Make the table shorter"]])

    def test_a_request_of_the_page_said_next_does_not_lose_the_words_before_it(self):
        # the text of the first phrase never comes, that of the second one does: a request the page does by itself
        got = self.page(*self.start(), *say("Make the table shorter", ""), {"sleep": 3400}, *say("Open maps"), {"until": "location.hash === '#/s/maps'", "ms": 4000},
                        {"until": f"({LINE}).includes('Make the table shorter')", "ms": 9000}, {"eval": "sent.length"})
        self.assertEqual([got[-3]["until"], got[-2]["until"], got[-1]["eval"]], [True, True, 0])

    def test_words_on_their_way_stay_in_the_field_when_the_voice_goes_off_by_itself(self):
        two = [*say("Make the table shorter", ""), {"sleep": 2600}, *say("Check the refunds for November", ""), {"sleep": 900}]
        empty = js("D.acts.write('billing', '').run()")   # the browser keeps the draft of the scene before
        value = {"eval": "[document.getElementById('msg').value, sent.length]"}
        self.assertEqual(self.evals(empty, *two, js("D.turn(false, 'failed')"), {"sleep": 200}, value), [["Make the table shorter Check the refunds for November", 0]])
        # the field has words of the person's own: these are on the plate; another session is open by then
        got = self.evals(empty, js("D.acts.write('billing', 'my own words').run()"), *say("Make the table shorter", ""), {"sleep": 900}, js("D.turn(false, 'failed')"), {"sleep": 200}, value, {"eval": f"[({LINE}).includes('\u00abMake the table shorter\u00bb')]"},
                         # and offered once more when the voice is on again
                         js("D.turn(true)"), {"sleep": 400}, {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 4000}, SENT)
        self.assertEqual(got, [["my own words", 0], [True], [["billing", "Make the table shorter", "sent"]]])
        got = self.evals(empty, *say("Make the table shorter", ""), {"sleep": 900}, js("location.hash = '#/s/maps'"), {"sleep": 700}, js("D.turn(false, 'failed')"), js("location.hash = '#/s/billing'"), {"sleep": 900}, value)
        self.assertEqual(got, [["Make the table shorter", 0]])
        # the page loads anew
        self.assertEqual(self.evals(empty, *say("Make the table shorter", ""), {"sleep": 900}, {"go": "about:blank"}, *self.start(), value), [["Make the table shorter", 0]])
        # the first one is with the hub already and is refused after the second one has taken the field
        got = self.evals(empty, self.HUB, js("(answers = (b) => ({ ok: false, receipt: 'refused', error: 'billing is gone', client_id: b.client_id }), window.asks = window.fetch, window.fetch = async (u, o) => { if (o?.method === 'POST' && String(u).startsWith('/api/send')) await new Promise((r) => setTimeout(r, 3500)); return asks(u, o); })"),
                         *say("Make the table shorter", after=300), {"until": f"document.querySelector('.dive-side').hidden && {MODE} === 'sending'", "ms": 5000}, *say("Check the refunds for November", ""), {"sleep": 700}, js("D.turn(false, 'failed')"), {"until": "sent.length", "ms": 6000}, {"sleep": 300}, value,
                         js("(answers = null, sent.length = 0, D.turn(true))"), {"sleep": 400}, {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 6000}, {"eval": "sent.map((x) => x.slice(0, 2))"})
        self.assertEqual(got, [["Check the refunds for November", 1], [["billing", "Make the table shorter"]]])
        # the person's own cross says that they are not wanted
        self.assertEqual(self.evals(empty, *say("Make the table shorter", ""), {"sleep": 900}, js("D.turn(false)"), {"sleep": 200}, value), [["", 0]])

    def test_the_words_go_to_the_session_that_was_open_when_they_were_said(self):
        got = self.evals(*say("Make the table shorter", ""), js("location.hash = '#/s/maps'"), {"sleep": 1200}, js("D.hear.final('Make the table shorter.')"), {"until": "sent.length", "ms": 5000}, SENT)
        self.assertEqual(got, [[["billing", "Make the table shorter.", "sent"]]])
        # none was: they are for the model, whatever has been opened since
        got = self.page(*self.at("billing"), QUIET, WIRE, js("(window.mute = true, location.hash = '#/settings/general')"), {"sleep": 600}, *say("Sort out why the build fell", ""), {"sleep": 300}, js("location.hash = '#/s/maps'"), {"sleep": 900}, js("D.hear.final('Sort out why the build fell.')"), {"sleep": 2500}, {"eval": "[sent.length, asked.length > 0]"})
        self.assertEqual(got[-1]["eval"], [0, True])

    def test_a_question_about_another_session_is_not_said_to_this_one(self):
        got = self.evals(js("window.mute = true"), *say("What has naps said about refunds", "What has maps said about refunds?"), {"sleep": 2000}, {"eval": "[sent.length, asked.length > 0]"})
        self.assertEqual(got, [[0, True]])

    def test_a_cough_in_another_session_does_not_change_whom_it_was_said_to(self):
        got = self.evals(*say("Make the table shorter", ""), {"sleep": 300}, js("location.hash = '#/s/maps'"), {"sleep": 1600}, js("D.hear.speech(true)"), {"sleep": 100}, js("(D.hear.speech(false, 60, 0), D.hear.final('Make the table shorter.'))"), {"until": "sent.length", "ms": 6000}, SENT)
        self.assertEqual(got, [[["billing", "Make the table shorter.", "sent"]]])

    def test_a_correction_later_on_takes_the_place_of_what_waits(self):
        got = self.evals(*say("Drop the table", ""), {"sleep": 3400}, *say("No, keep the table and shorten it", after=700), {"until": "sent.length", "ms": 6000}, {"sleep": 1800}, SENT)
        self.assertEqual(got, [[["billing", "No, keep the table and shorten it", "sent"]]])

    def test_a_stop_after_the_message_has_gone_does_not_say_stopped(self):
        got = self.evals(self.HUB, js("(window.asks = window.fetch, window.fetch = async (u, o) => { if (o?.method === 'POST' && String(u).startsWith('/api/send')) await new Promise((r) => setTimeout(r, 1500)); return asks(u, o); })"), *say("Make the table shorter", after=300),
                         {"until": f"document.querySelector('.dive-side').hidden && {MODE} === 'sending'", "ms": 5000}, js("(D.hear.speech(true), D.hear.live('stop'))"), {"sleep": 100}, {"eval": f"[{LINE}]"}, js("D.hear.speech(false)"), {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": f"[{STATE}]"})
        self.assertEqual(got, [["It can't be stopped now|"], ["Passed to billing"]])

    def test_after_no_during_the_ring_the_next_words_go(self):
        got = self.evals(*say("Make the table shorter"), {"until": f"{MODE} === 'sending'", "ms": 2000}, *say("No"), {"sleep": 1800}, SENT, *say("Check the refunds"), {"until": "sent.length", "ms": 5000}, SENT)
        self.assertEqual(got, [[], [["billing", "Check the refunds", "sent"]]])

    def test_nothing_the_model_failed_at_is_lost(self):
        got = self.page(*self.at("billing"), js("location.hash = '#/settings/general'"), {"sleep": 500}, WIRE, self.HUB, js("phrase('sort out why the build fell')"),
                        js("line('', 'failed')"), {"sleep": 200}, {"eval": LINE}, {"sleep": 6500}, {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 4000}, SENT)
        self.assertEqual("No answer came|\u00absort out why the build fell\u00bb Pass to the hub", got[-5]["eval"])
        self.assertEqual(got[-1]["eval"], [["hub", "sort out why the build fell", "sent"]])

    def test_the_log_tells_when_the_plate_said_whom_it_goes_to(self):
        got = self.evals(*say("Make the table shorter"), {"until": "sent.length", "ms": 4000}, {"sleep": 200}, {"eval": "logged.filter((x) => x.k === 'phrase').map((x) => [x.how, x.rule, x.act > 0 && x.act < 1500, x.ms < 4500])"})
        self.assertEqual(got, [[["done", "direct", True, True]]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits the page's, and those run in their own modules."""
    return unittest.TestSuite(Passed(n) for n in Passed.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
