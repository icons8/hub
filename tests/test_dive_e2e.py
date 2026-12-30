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
        window.D = m.createDive(m.dive.hub, { ears: () => ({ start: async () => '', hear() {}, stop() {}, log: (x) => logged.push(x), patience: () => window.patience ?? 35000, device: () => 'Desk Microphone', trace: (x) => (window.traced ||= []).push(x),
          read: async (path, cwd) => { (window.reads ||= []).push([path, cwd]); return { data: window.file || { ok: false, why: 'none' } }; },
          ask: async (no, text, ctx, file) => { window.sees = ctx; asked.push([no, text]); (window.files ||= []).push(file || ''); return window.unheard || {}; }, drop: (no) => gone.push(no) }), wait: window.leaves ?? 200, swap: 0 });   // leaves - ms what is about to leave stands on the plate: not the five seconds in every test (tests/test_dive_hold_e2e.py)
        window.phrase = (text) => { D.hear.speech(true); D.hear.speech(false); D.hear.final(text); };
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
# ... of what is about to leave (waitview.js) - to whom and what goes, and that the last words were not made out
NOTE = ("(!document.querySelector('.dive-note').hasAttribute('data-on') ? '' : document.querySelector('.dive-goes')"
        " ? document.querySelector('.dive-goes').textContent + '|' + (document.querySelector('.dive-lost')?.textContent || '')"
        " : document.querySelector('.dive-first').textContent + '|' + document.querySelector('.dive-more').textContent)")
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
        # the steps import the plugin's main file by hand and need the very module the page runs: one address
        self.enterContext(mock.patch("core.pluginver.stamped", lambda folder, main: main))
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

    def test_an_answer_that_has_ended_goes_away_by_itself_and_one_still_coming_does_not(self):
        got = self.evals(js("phrase('so what is going on')"), js("part('say All is quiet.')"), js("window.was = setTimeout"), {"sleep": 7000}, {"eval": f"[{NOTE}]"},
                         js("line('say All is quiet.')"), {"sleep": 7000}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [["All is quiet.|"], [""]])

    def test_a_phrase_goes_to_the_model_once_by_its_text_and_a_sound_without_words_is_no_phrase(self):
        # the ears tell the text of every sound, in the order of the sounds: "" of a cough. The model is asked by the text
        # alone, once; the end of a voice by itself asks nothing
        for cough in ("", "D.hear.speech(true), D.hear.speech(false), D.hear.final(''), "):
            for words in ("tell design to wait", "Tell Design to wait, please."):
                with self.subTest(cough=bool(cough), words=words):
                    got = self.evals(js(f"({cough}D.hear.speech(true), D.hear.speech(false))"), {"sleep": 800}, {"eval": "[asked.length]"},
                                     js(f"D.hear.final({json.dumps(words)})"), {"sleep": 300}, {"eval": "[asked.length]"},
                                     js("asked.forEach(([no]) => line('pass design', '', no))"), {"until": "sent.length", "ms": 9000}, {"sleep": 1200}, {"eval": "[sent, gone]"})
                    self.assertEqual(got, [[0], [1], [[["design", words, "sent"]], []]])

    def test_the_texts_of_two_sounds_in_a_row_are_two_phrases_and_what_waits_goes_after_the_last(self):
        # the second phrase began before the text of the first came: both texts come later, in their order
        got = self.evals(js("(D.hear.speech(true), D.hear.speech(false), D.hear.speech(true), D.hear.final('tell design to wait'))"), js("line('pass design')"), {"sleep": 400},
                         {"eval": "[asked.length, sent.length]"}, js("(D.hear.speech(false), D.hear.final('what about billing'))"), js("line('say billing waits.')"),
                         {"until": "sent.length", "ms": 5000}, {"eval": "[asked.map((x) => x[1]), sent]"})
        self.assertEqual(got, [[1, 0], [["tell design to wait", "what about billing"], [["design", "tell design to wait", "sent"]]]])

    def test_a_sound_that_was_not_made_out_is_no_silence_the_words_that_waited_stay_and_the_plate_says_so(self):
        # the recognition failed on what they said next, and that was told as a sound with no words: "tell design to wait", then
        # "no, not yet" that nobody made out - and the first went. A phrase that failed was lost without a word on the plate
        got = self.evals(js("phrase('tell design to wait')"), js("D.hear.speech(true)"), js("line('pass design', '', 1)"), js("(D.hear.speech(false), D.hear.missed())"), {"sleep": 1500},
                         {"eval": f"[sent.length, {NOTE}]"}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}]"},
                         *said("and", "ok"), {"eval": "[sees.did]"})
        self.assertEqual(got, [[0, "design: tell design to wait|I didn't make out the last words"], ["Not sent: “tell design to wait”|Send to design"],
                               [["a phrase of the person was not made out and is lost", "the words for design were taken back before they left"]]])

    def test_the_beginning_of_a_long_speech_whose_end_was_not_made_out_stands_under_the_plate_and_nothing_is_done_by_it(self):
        # the whole dictation was lost with its end. Nobody knows how it ended, so the model is not asked and nothing goes: what
        # was made out stands under the plate, and the person's press sends it
        got = self.evals(js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed(false, 'tell design to rebuild the south'))"), {"sleep": 600},
                         {"eval": f"[asked.length, sent.length, {NOTE}]"}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[0, 0, "I didn't make that out, say it again|"], ["Not sent: \u201ctell design to rebuild the south\u201d|Send to design"]])

    def test_two_muffled_sounds_in_a_row_and_the_plate_says_that_the_microphone_hears_them_so_and_which_it_is(self):
        # a microphone behind a closed lid: nothing of what they said was made out, the plate asked to say it again every time,
        # and they went on talking into nothing. Said again, such a sound is not made out either: the microphone is the thing
        muffled = "(D.hear.speech(true), D.hear.speech(false), D.hear.missed(false, '', 'muffled'))"
        got = self.evals(js(muffled), {"sleep": 300}, {"eval": f"[{NOTE}]"}, js(muffled), {"sleep": 300}, {"eval": f"[{NOTE}, asked.length]"},
                         *said("what is new", "say All is quiet."), js(muffled), {"sleep": 300}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [["I didn't make that out, say it again|"], ["The microphone sounds muffled, I can't make out the words: Desk Microphone|", 0],
                               ["I didn't make that out, say it again|"]])   # words came through in between: one such sound is no microphone

    def test_what_the_model_answers_about_a_phrase_after_a_sound_that_was_not_made_out_does_not_leave_by_itself(self):
        got = self.evals(js("phrase('tell design to wait')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), js("line('pass design', '', 1)"), {"sleep": 1500},
                         {"eval": "[sent.length]"}, *said("tell design to wait till Friday", "pass design"), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": "[sent]"})
        self.assertEqual(got, [[0], [[["design", "tell design to wait till Friday", "sent"]]]])   # said again: it goes as ever

    def test_a_sound_whose_text_never_comes_is_not_made_out_and_nothing_goes_while_it_is_waited_for(self):
        # the page let go after 12 s while the server may take 30: the text came after that, when the words before it had left
        got = self.evals(js("window.patience = 2500"), js("phrase('tell design to wait')"), js("D.hear.speech(true)"), js("line('pass design', '', 1)"), js("D.hear.speech(false)"),
                         {"sleep": 3000}, {"eval": f"[sent.length, {NOTE}]"}, {"sleep": 2500}, {"eval": f"[sent.length, {NOTE}]"})
        self.assertEqual(got, [[0, "design: tell design to wait|"], [0, "design: tell design to wait|I didn't make out the last words"]])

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
        # ... and the session the words went to is on the screen now: the window follows the talk (follow.js)
        self.assertEqual(got, [[[["billing", text, "sent"]], "#/s/billing", "Sent to billing|"]])

    def test_the_same_line_twice_in_an_answer_is_one_message(self):
        got = self.evals(*said("Build it", "pass maps", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 400}, {"eval": "[sent]"})
        self.assertEqual(got, [[[["maps", "Build it", "sent"]]]])

    def test_an_answer_and_the_words_passed_on_stand_together(self):
        got = self.evals(*said("why did the release stop", "say I do not see why, asking maps.", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": f"[sent, {NOTE}]"})
        self.assertEqual(got, [[[["maps", "why did the release stop", "sent"]], "I do not see why, asking maps.|Sent to maps"]])

    def test_words_wait_while_the_person_goes_on_and_leave_as_one_message(self):
        got = self.evals(js("phrase('Take the new price list')"), js("D.hear.speech(true)"), js("line('pass billing', '', 1)"), {"sleep": 300}, {"eval": "[sent.length]"},
                         js("(D.hear.speech(false), D.hear.final('and send it to the client by Friday'))"), js("line('pass billing')"),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": "[sent]"})
        self.assertEqual(got, [[0], [[["billing", "Take the new price list and send it to the client by Friday", "sent"]]]])

    def test_a_phrase_said_in_two_pieces_goes_whole(self):
        got = self.evals(*said("Tell billing that", "..."), {"eval": f"[sent.length, {NOTE}]"}, *said("the price list is ready", "pass billing"),
                         {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[0, ""], [[["billing", "Tell billing that the price list is ready", "sent"]]]])

    def test_a_phrase_the_model_waits_the_end_of_is_asked_again_as_whole_when_nothing_is_added(self):
        # the model took a whole phrase for a broken one and answered "...": its end never came, and the page was silent for good
        text = "I want the south to be ready and laid out by Friday without reminders"
        got = self.evals(*said(text, "..."), {"sleep": 1200}, {"eval": "[asked.length]"}, {"until": "asked.length === 2", "ms": 4000}, {"eval": "[asked, sees.did]"},
                         js("line('pass maps')"), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": "[sent, asked.length]"})
        self.assertEqual(got, [[1], [[[1, text], [2, text]], ["nothing was added to the phrase you waited the end of: it is whole as it stands, here it is again"]],
                               [[["maps", text, "sent"]], 2]])

    def test_a_phrase_that_does_go_on_is_not_asked_again_and_one_waited_for_twice_stands_under_the_plate(self):
        # they go on within the wait: the end comes as the next phrase, as before
        got = self.evals(*said("Tell billing that", "..."), {"sleep": 800}, js("D.hear.speech(true)"), {"sleep": 3000}, {"eval": "[asked.length]"},
                         js("(D.hear.speech(false), D.hear.final('the price list is ready'))"), js("line('pass billing')"), {"until": "sent.length", "ms": 5000}, {"sleep": 2800}, {"eval": "[sent, asked.length]"})
        self.assertEqual(got, [[1], [[["billing", "Tell billing that the price list is ready", "sent"]], 2]])
        # asked again as whole, the model waits once more: the words are not lost and the plate is not empty
        got = self.evals(*said("Tell billing that", "..."), {"until": "asked.length === 2", "ms": 5000}, js("line('...')"), {"sleep": 3500}, {"eval": f"[asked.length, sent.length, {NOTE}]"})
        self.assertEqual(got, [[2, 0, "Not sent: “Tell billing that”|Send to design"]])

    def test_the_end_of_a_phrase_that_is_with_the_model_before_the_model_waits_for_it_is_put_to_it(self):
        # the second piece was asked while the first was still being read: the wait ran out all the same, the first piece was
        # asked once more by itself, and the session got the second one alone
        got = self.evals(js("phrase('Tell billing that')"), js("phrase('the price list is ready')"), js("line('...', '', 1)"), {"sleep": 3500}, {"eval": "[asked.length]"},
                         js("line('pass billing', '', 2)"), {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[2], [[["billing", "Tell billing that the price list is ready", "sent"]]]])

    def test_a_phrase_whose_end_failed_on_its_way_is_not_lost(self):
        # what they said next did not reach the model: it is no end of anything, and the first piece is waited for as ever
        got = self.evals(js("phrase('Tell billing that')"), js("(window.unheard = { error: 'no', data: { why: 'failed' } }, phrase('the price list is ready'))"), {"sleep": 300}, js("(window.unheard = null, line('...', '', 1))"),
                         {"until": "asked.length === 3", "ms": 5000}, {"eval": "[asked.at(-1)[1]]"})
        self.assertEqual(got, [["Tell billing that"]])

    def test_a_plan_that_waited_behind_one_that_failed_ends_too(self):
        # its end was told to nobody: everything the model said after it waited for good, until a "stop"
        got = self.evals(js("window.ends = []"), js("D.run([{ id: 'open', run: () => new Promise((r) => setTimeout(r, 300)), check: () => false }]).then(() => ends.push('first'))"),
                         js("D.run([{ id: 'open', run() {}, check: () => true }]).then(() => ends.push('second'))"), {"until": "ends.length === 2", "ms": 3000}, {"eval": "[ends]"})
        self.assertEqual(got, [[["first", "second"]]])

    def test_words_for_a_session_not_opened_yet_outlive_a_reload_under_their_number(self):
        # the voice laid them into a field the page had not drawn: nothing kept them. And the hub that had not said what became of
        # them may have them all the same: sent from the field they were a second message
        got = self.evals(js("window.answers = (b) => (window.first ||= b.client_id, { ok: false, receipt: 'refused', error: 'no' })"), *said("tell billing to rebuild the south", "pass billing | rebuild the south"),
                         {"until": f"{NOTE}.includes('Not sent')", "ms": 5000}, js("D.turn(false, 'again')"), {"sleep": 700},
                         js("import('/static/js/drafts.js').then((m) => { window.drafts = m; })"), {"until": "!!window.drafts", "ms": 3000},
                         {"eval": "[JSON.parse(localStorage.getItem('hub.drafts') || '{}').billing?.text || '', drafts.unsent.get('billing')?.client_id === first]"})
        self.assertEqual(got, [["rebuild the south", True]])

    def test_the_same_words_left_for_two_sessions_keep_each_its_own_number(self):
        got = self.evals(js("window.answers = (b) => ((window.ids_ ||= {})[b.session] = b.client_id, { ok: false, receipt: 'refused', error: 'no' })"),
                         *said("let maps and billing rebuild the south", "pass maps | rebuild the south", "pass billing | rebuild the south"), {"until": "sent.length === 2", "ms": 6000}, {"sleep": 500}, js("D.turn(false, 'again')"),
                         js("import('/static/js/drafts.js').then((m) => { window.drafts = m; })"), {"until": "!!window.drafts", "ms": 3000},
                         {"eval": "['maps', 'billing'].map((n) => drafts.unsent.get(n)?.client_id === ids_[n])"})
        self.assertEqual(got, [[True, True]])

    def test_one_news_is_said_at_a_time_and_only_that_one_is_taken_for_said(self):
        # both parts were asked for theirs, and the one nobody saw was told to the core as shown
        parts = "[() => ({ news: (free) => (free ? { line: 'maps has answered', press() {}, tally: true } : null), show: (v) => { window.little = v; } }), () => ({ news: (free) => { if (free) window.both = 1; return free ? { line: 'an errand is done' } : null; } })]"
        got = self.evals({"eval": f"import('/ext/dive/main.js').then((m) => {{ D.turn(false); window.N = m.createDive(m.dive.hub, {{ ears: () => ({{ start: async () => '', hear() {{}}, stop() {{}} }}), parts: {parts} }}); N.turn(true); return 1; }})"},
                         {"until": "window.little?.line === 'maps has answered'", "ms": 5000}, {"eval": "[!!window.both, little.press]"})
        self.assertEqual(got, [[False, None]])   # (and the small window is given no press that has no name)

    def test_the_wait_for_the_end_of_a_phrase_outlives_a_cough_and_a_sound_that_was_not_made_out(self):
        # a sound began in the wait and had no words in it: the wait was never begun again, and the phrase stayed without an answer
        got = self.evals(*said("Tell billing that the price", "..."), {"sleep": 500}, js("D.hear.speech(true)"), {"sleep": 2500}, js("(D.hear.speech(false), D.hear.final(''))"),
                         {"sleep": 800}, {"eval": "[asked.length]"}, {"until": "asked.length === 2", "ms": 4000}, js("line('pass billing')"), {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[1], [[["billing", "Tell billing that the price", "sent"]]]])
        # not made out: nobody knows whether it was the end. The beginning is not lost: it stands under the plate
        got = self.evals(*said("Tell billing that the price", "..."), {"sleep": 500}, js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), {"sleep": 3500},
                         {"eval": f"[asked.length, sent.length, {NOTE}]"}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[1, 0, "I didn't make that out, say it again|"], ["Not sent: “Tell billing that the price”|Send to design"]])

    def test_a_phrase_the_model_waits_the_end_of_after_a_sound_that_was_not_made_out_is_not_asked_again(self):
        # the sound came before the model's "...": asked again, the phrase had a new number, past the mark of that sound, and its words left by themselves
        got = self.evals(js("phrase('Tell billing that the price')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), js("line('...', '', 1)"), {"sleep": 3500},
                         {"eval": "[asked.length, sent.length]"}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[1, 0], ["Not sent: “Tell billing that the price”|Send to design"]])

    def test_stop_and_esc_end_the_wait_for_the_end_of_a_phrase(self):
        # in those seconds nothing looked busy: Esc did nothing, "stop" went to the model as a phrase, and the phrase was asked again
        for how, stop in (("esc", {"key": "Escape"}), ("the word", js("(D.hear.speech(true), D.hear.speech(false), D.hear.final('Stop'))"))):
            with self.subTest(how):
                got = self.evals(*said("Tell billing that the price", "..."), {"sleep": 400}, stop, {"sleep": 3500}, {"eval": f"[asked.length, sent.length, {NOTE}]"},
                                 {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}]"})
                self.assertEqual(got, [[1, 0, "Stopped|"], ["Not sent: “Tell billing that the price”|Send to design"]])

    def test_the_talk_is_told_for_the_owners_trace_what_was_heard_what_the_plate_said_and_what_went(self):
        got = self.evals(*said("so what is going on", "say All is quiet."), {"sleep": 300}, js("(D.hear.speech(true), D.hear.speech(false), D.hear.final(''))"),
                         *said("tell maps to build the south", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 400},
                         js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), {"sleep": 300}, {"eval": "[traced.map((x) => [x.k, x.text ?? '', x.to ?? ''])]"})
        self.assertEqual(got, [[[["heard", "so what is going on", ""], ["plate", "All is quiet.", ""], ["heard", "", ""], ["heard", "tell maps to build the south", ""],
                                 ["plate", "maps: tell maps to build the south", ""], ["sent", "tell maps to build the south", "maps"], ["plate", "Sent to maps", ""], ["missed", "", ""], ["plate", "I didn't make that out, say it again", ""]]]])

    def test_a_file_the_model_asks_for_is_read_by_the_hub_and_the_phrase_is_said_to_it_once_more(self):
        # "open that file and tell me what is in it": the voice answered that it does not read files
        got = self.evals(js("window.file = { ok: true, name: 'plan.md', place: 'design/docs/plan.md', chars: 40, cut: false, open: '#/design/docs/plan.md', file: 'f-1' }"),
                         *said("what is in the plan of design", "read docs/plan.md"), {"until": "asked.length === 2", "ms": 4000},
                         {"eval": "[asked, reads.map(([path, cwd]) => [path, cwd[0]]), sees.did, files]"},
                         js("line('read docs/plan.md\\nsay The south is cut in double size.')"), {"sleep": 500}, {"eval": f"[asked.length, reads.length, {NOTE}]"},
                         *said("and", "ok"), {"eval": "[sees.did]"})
        text = "what is in the plan of design"
        # (the folder of the session on the screen is looked in first; the phrase asked anew names the file by its mark)
        self.assertEqual(got, [[[[1, text], [2, text]], [["docs/plan.md", "/home/x/design"]], ["read design/docs/plan.md: its text is given to you below"], ["", "f-1"]],   # whose file it is, not its name alone
                               [2, 1, "The south is cut in double size.|"],   # one file a phrase: the second "read" reads nothing
                               [["read docs/plan.md: one file a phrase, and its text has been given to you"]]])
        # a file that "Files" would not open: the model is told so with the phrase, and tells the person
        got = self.evals(*said("what is in the keys file", "read .env"), {"until": "asked.length === 2", "ms": 4000}, {"eval": "[sees.did]"}, name="maps")
        self.assertEqual(got, [[["read .env: there is no such file that Files opens"]]])

    def test_undo_keeps_back_the_words_that_have_not_left(self):
        got = self.evals(js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('no, give it to billing'))"), js("line('undo\\npass billing | Delete the old tiles')"),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 200}, {"eval": "[sent]"})
        self.assertEqual(got, [[[["billing", "Delete the old tiles", "sent"]]]])

    def test_stop_drops_what_was_not_done_and_the_words_stay_on_the_plate(self):
        got = self.evals(js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('Wait.'))"), {"sleep": 400}, {"eval": f"[sent.length, asked.length, {NOTE}]"},
                         {"key": "Escape"}, {"sleep": 400}, {"eval": f"[{NOTE}]"},   # "Stopped" is read: the words that did not go stand there
                         {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[0, 1, "Stopped|"], ["Not sent: “Delete the old tiles”|Send to maps"], [[["maps", "Delete the old tiles", "draft"]]]])

    def test_an_answer_about_a_phrase_that_was_stopped_is_not_done(self):
        got = self.evals(js("phrase('open billing')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.final('Stop'))"),
                         js("line('open billing', '', 1)"), {"sleep": 500}, {"eval": f"[location.hash, asked.length, gone, {NOTE}]"})
        self.assertEqual(got, [["#/s/design", 1, [1], "Stopped|"]])

    def test_talk_nearby_and_a_remark_change_nothing(self):
        got = self.evals(*said("Mum, I will call you back", "-"), *said("I see", "ok"), {"sleep": 300}, {"eval": f"[location.hash, sent.length, {NOTE}, {SIGN}]"})
        self.assertEqual(got, [["#/s/design", 0, "", "wave"]])

    def test_no_answer_of_the_model_loses_no_words(self):
        got = self.evals(js("phrase('Make the table shorter')"), js("line('', 'failed')"), {"sleep": 400}, {"eval": f"[{NOTE}, sent.length]"},
                         {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got[0][1], 0)
        self.assertEqual(got[0][0], "Not sent: “Make the table shorter”|Send to design")
        self.assertEqual(got[1], [[["design", "Make the table shorter", "draft"]]])

    def test_a_name_that_is_not_here_sends_nothing(self):
        got = self.evals(*said("Tell the lawyers to check it", "pass lawyers", "open lawyers"), {"sleep": 400}, {"eval": f"[sent.length, location.hash, {NOTE}]"},
                         *said("and now", "ok"), {"eval": "[sees.did]"})
        self.assertEqual(got[0], [0, "#/s/design", "Not sent: “Tell the lawyers to check it”|Send to design"])
        self.assertEqual(got[1], [["pass lawyers: there is no such session, the words were not sent", "open lawyers: there is no such thing here"]])

    def test_a_refusal_of_the_core_is_told_and_the_words_stay(self):
        got = self.evals(js("window.answers = () => ({ ok: false, error: 'maps is not here any more' })"), *said("Build it", "pass maps"),
                         {"until": f"{NOTE}.includes('Not sent')", "ms": 5000}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [["maps is not here any more. Not sent: “Build it”|Send to maps"]])

    def test_words_that_did_not_go_stay_through_the_answers_that_come_after(self):
        # they stood in the one place the plate has, and the next answer took it: the words and their press were gone
        got = self.evals(js("phrase('Make the table shorter')"), js("line('', 'failed')"), *said("so what is going on", "say All is quiet."), {"eval": f"[{NOTE}]"},
                         {"mclick": ".dive-shut"}, {"sleep": 400}, {"eval": f"[{NOTE}]"}, *said("I see", "ok"), {"eval": f"[{NOTE}]"},
                         {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": f"[sent, {NOTE}]"})
        self.assertEqual(got[:3], [["All is quiet.|"], ["Not sent: “Make the table shorter”|Send to design"], ["Not sent: “Make the table shorter”|Send to design"]])
        self.assertEqual(got[3], [[["design", "Make the table shorter", "draft"]], "Sent to design|"])

    def test_turned_off_the_words_that_have_not_gone_lie_in_the_field_of_their_session(self):
        # the cross, "off" or a reload dropped them without a word: those that waited for the end of the speech, and a phrase still with the model
        got = self.page(*self.at("billing"), js("phrase('Take the new price list')"), js("D.hear.speech(true)"), js("line('pass billing', '', 1)"), {"mclick": ".dive-off"}, {"sleep": 400},
                        {"eval": "[D.on, sent.length, document.getElementById('msg').value]"}, js("document.getElementById('msg').value = ''"),
                        js("(document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })), D.turn(true))"), {"sleep": 300},
                        js("phrase('And send it to the client')"), js("phrase('voice off')"), {"sleep": 400}, {"eval": "[D.on, sent.length, document.getElementById('msg').value]"})
        self.assertEqual((got[-8]["eval"], got[-1]["eval"]), ([False, 0, "Take the new price list"], [False, 0, "And send it to the client"]))

    def test_words_that_have_gone_are_not_offered_again_when_the_answer_breaks_off(self):
        got = self.evals(js("phrase('Build it')"), js("part('pass maps\\nsay I ha')"), {"until": "sent.length", "ms": 5000}, js("line('', 'slow')"), {"sleep": 400},
                         {"eval": f"[sent, {NOTE}, !!document.querySelector('.dive-press')]"})
        self.assertEqual(got, [[[["maps", "Build it", "sent"]], "Sent to maps|", False]])

    FILE = "window.file = { ok: true, name: 'plan.md', place: 'design/docs/plan.md', chars: 40, cut: false, open: '#/design/docs/plan.md', file: 'f-1' }"

    def test_what_stands_after_a_read_in_the_same_answer_is_done_once_by_the_answer_to_the_phrase_asked_anew(self):
        # "read the plan and tell maps to start": the pass after the read was done, and done again when the phrase was asked
        # anew with the file - maps got the words twice
        got = self.evals(js(self.FILE), js("phrase('read the plan and tell maps to start')"), js("line('read docs/plan.md\\npass maps | start by the plan')"),
                         {"until": "asked.length === 2", "ms": 4000}, {"sleep": 1200}, {"eval": "[sent.length]"},
                         js("line('say South first.\\npass maps | start by the plan')"), {"until": "sent.length", "ms": 5000}, {"sleep": 1200}, {"eval": "[sent]"})
        self.assertEqual(got, [[0], [[["maps", "start by the plan", "sent"]]]])

    def test_a_phrase_asked_anew_for_a_file_after_a_sound_that_was_not_made_out_still_sends_nothing_by_itself(self):
        # what they said after the phrase was not made out, and may have been a "no". The read asked the phrase anew under a
        # new number, past that mark: "tell maps" went by itself
        got = self.evals(js(self.FILE), js("phrase('look into the plan and tell maps to build it')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"),
                         js("line('read docs/plan.md', '', 1)"), {"until": "asked.length === 2", "ms": 4000}, js("line('pass maps | build it')"), {"sleep": 1500},
                         {"key": "Escape"}, {"sleep": 300}, {"eval": f"[sent.length, {NOTE}]"})
        self.assertEqual(got, [[0, "Not sent: \u201cbuild it\u201d|Send to maps"]])

    def test_the_file_of_a_session_they_name_is_looked_for_in_its_folder_first(self):
        # "the readme of billing" while another session is on the screen: the model read "README.md", the page looked in the
        # folder of the session shown first, and the file of that one was read - "not the one I asked for"
        got = self.evals(js(self.FILE), *said("what is in the readme of billing", "read billing | README.md"), {"until": "asked.length === 2", "ms": 4000},
                         {"eval": "[reads.map(([path, cwd]) => [path, cwd.slice(0, 2)])]"})
        self.assertEqual(got, [[[["README.md", ["/home/x/billing", "/home/x/design"]]]]])   # then that of the session on the screen
        got = self.evals(js(self.FILE), *said("what is in the readme", "read README.md"), {"until": "asked.length === 2", "ms": 4000}, {"eval": "[reads[0][1][0]]"})
        self.assertEqual(got, [["/home/x/design"]])

    def test_what_stands_after_a_read_that_is_refused_is_still_done(self):
        # a read that reads nothing (the file has been given, or it was not found twice) asks no phrase anew - and what stood
        # after it in the answer was dropped all the same: the words for a session went nowhere, without a word about it
        got = self.evals(js(self.FILE), js("phrase('read the plan and tell maps to start')"), js("line('read docs/plan.md')"), {"until": "asked.length === 2", "ms": 4000},
                         js("line('say South first.\\nread README.md\\npass maps | start by the plan')"), {"until": "sent.length", "ms": 5000}, {"sleep": 800},
                         {"eval": "[asked.length, reads.length, sent]"})
        self.assertEqual(got, [[2, 1, [["maps", "start by the plan", "sent"]]]])
        got = self.evals(js("window.file = null"), js("phrase('read the plan and tell maps to start')"), js("line('read plan.md')"), {"until": "asked.length === 2", "ms": 4000},
                         js("line('read docs/plan.md')"), {"until": "asked.length === 3", "ms": 4000},
                         js("line('read doc/plan.md\\npass maps | start by the plan')"), {"until": "sent.length", "ms": 5000}, {"sleep": 800}, {"eval": "[reads.length, sent]"})
        self.assertEqual(got, [[2, [["maps", "start by the plan", "sent"]]]])

    def test_a_file_not_found_may_be_asked_for_once_more_and_what_is_refused_then_is_told_not_silent(self):
        # the model corrected the path with a second read: it was refused as "one file a phrase", nothing was said and the
        # plate stayed empty
        got = self.evals(js("window.file = null"), *said("what is in the plan", "read plan.md"), {"until": "asked.length === 2", "ms": 4000}, {"eval": "[sees.did]"},
                         js(self.FILE), js("line('read docs/plan.md')"), {"until": "asked.length === 3", "ms": 4000}, {"eval": "[reads.length, files, sees.did]"},
                         js("line('say The south goes first.')"), {"sleep": 400}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[["read plan.md: there is no such file that Files opens"]], [2, ["", "", "f-1"], ["read design/docs/plan.md: its text is given to you below"]],
                               ["The south goes first.|"]])
        # ... not found twice: a third read reads nothing, and with no word of the model's the plate says so
        got = self.evals(js("window.file = null"), *said("what is in the plan", "read plan.md"), {"until": "asked.length === 2", "ms": 4000},
                         js("line('read docs/plan.md')"), {"until": "asked.length === 3", "ms": 4000}, js("line('read doc/plan.md')"), {"sleep": 600},
                         {"eval": f"[asked.length, reads.length, {NOTE}]"})
        self.assertEqual(got, [[3, 2, "I couldn't read that file|"]])

    def test_what_is_said_to_an_executor_goes_to_whoever_reads_for_it(self):
        # the core sends words said aloud to an executor nowhere: its lead reads them
        got = self.evals(js("D.hub.snapshot().sessions.find((s) => s.name === 'maps').relay = 'billing'"), *said("Build it", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 200},
                         {"eval": f"[sent, {NOTE}]"})
        self.assertEqual(got, [[[["billing", "Build it", "sent"]], "Sent to billing|"]])

    def test_words_wait_also_while_the_text_of_what_was_said_next_has_not_come(self):
        # the sound has ended, its text is a second away: "undo" in it must still find the words here
        got = self.evals(js("phrase('Delete the old tiles')"), js("(D.hear.speech(true), D.hear.speech(false))"), js("line('pass maps', '', 1)"), {"sleep": 400}, {"eval": "[sent.length]"},
                         js("D.hear.final('Undo.')"), {"sleep": 400}, {"eval": f"[sent.length, asked.length, {NOTE}]"})
        self.assertEqual(got, [[0], [0, 1, "Not sent: “Delete the old tiles”|Send to maps"]])

    def test_another_line_of_the_answer_does_not_push_the_words_out_while_the_person_speaks(self):
        got = self.evals(js("phrase('Take the new price list')"), js("D.hear.speech(true)"), js("line('pass billing\\nopen billing', '', 1)"), {"until": "location.hash === '#/s/billing'", "ms": 5000},
                         {"eval": "[sent.length]"}, js("(D.hear.speech(false), D.hear.final('and send it by Friday'))"), js("line('pass billing')"), {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[0], [[["billing", "Take the new price list and send it by Friday", "sent"]]]])

    def test_what_was_talked_over_goes_as_one_message_the_model_writes_and_names_the_phrases_it_is_made_of(self):
        # "all right, let maps do it": the session got the bare phrase and knew nothing of what had been talked over
        wire = js("(window.saidNo = [], window.fetched9 = window.fetch, window.fetch = (u, o) => { if (String(u).startsWith('/api/send') && o?.method === 'POST') saidNo.push(JSON.parse(o.body).said?.no); return fetched9(u, o); })")
        text = "Rebuild the tiles of the south in double size and keep the old ones until Friday; see m1234 for the sizes that were agreed."
        got = self.evals(wire, *said("the south looks blurred", "say It is cut at the usual size."), *said("Mum, I will call you back", "-"), *said("then double it, and keep the old ones till Friday", "say Noted."),
                         *said("all right, let maps do it", f"pass maps | {text}"), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": f"[sent, saidNo, {NOTE}]"})
        self.assertEqual(got, [[[["maps", text, "sent"]], [[1, 3, 4]], "Sent to maps: Rebuild the tiles of the south in double size and keep the old ones\u2026|"]])

    SAID_NO = js("(window.saidNo = [], window.fetched9 = window.fetch, window.fetch = (u, o) => { if (String(u).startsWith('/api/send') && o?.method === 'POST') saidNo.push(JSON.parse(o.body).said?.no); return fetched9(u, o); })")

    def test_a_phrase_that_went_to_one_session_is_not_among_the_words_of_an_errand_for_another(self):
        # "billing, take the big model and roll it out", then "let maps do it": the core read both as the person's word in the message for maps
        got = self.evals(self.SAID_NO, *said("billing, roll the refunds out", "pass billing"), {"until": "sent.length === 1", "ms": 5000},
                         *said("the south looks blurred", "say It is cut at the usual size."), *said("let maps double it", "pass maps | Rebuild the tiles of the south in double size."),
                         {"until": "sent.length === 2", "ms": 5000}, *said("and tell billing all of it", "pass billing | Roll the refunds out; the tiles of the south are being doubled."),
                         {"until": "sent.length === 3", "ms": 5000}, {"sleep": 300}, {"eval": "[sent.map((x) => x[0]), saidNo]"})
        # the errand for maps: without the phrase that went to billing; the next one for billing: without what went to maps, and
        # without what billing has had already - a phrase is the person's word behind one message, not behind every one after it
        self.assertEqual(got, [[["billing", "maps", "billing"], [[1], [2, 3], [4]]]])

    def test_one_answer_that_hands_the_talk_to_two_sessions_names_its_phrases_in_both(self):
        # "let maps and billing double it": the first message took the phrases, the phrase of now too, and the second named none
        got = self.evals(self.SAID_NO, *said("the south looks blurred", "say It is cut at the usual size."),
                         *said("let maps and billing double it", "pass maps | Rebuild the tiles of the south in double size.", "pass billing | Count what the south costs in double size."),
                         {"until": "sent.length === 2", "ms": 6000}, {"sleep": 300}, {"eval": "[sent.map((x) => x[0]), saidNo]"})
        self.assertEqual(got, [[["maps", "billing"], [[1, 2], [1, 2]]]])

    def test_a_phrase_that_was_stopped_is_not_among_the_words_of_an_errand(self):
        got = self.evals(self.SAID_NO, js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('Stop'))"), {"sleep": 400}, {"eval": "[sent.length]"}, {"key": "Escape"},
                         *said("the south looks blurred", "say It is cut at the usual size."), *said("let maps double it", "pass maps | Rebuild the tiles of the south in double size."),
                         {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": "[sent.map((x) => x[1]), saidNo]"})
        self.assertEqual(got, [[0], [["Rebuild the tiles of the south in double size."], [[2, 3]]]])   # "stop" itself is no phrase of the talk

    def test_a_phrase_that_was_taken_back_is_among_the_words_of_what_takes_its_place_and_of_nothing_after(self):
        # "delete the old tiles... no, give it to billing": the words that go to billing instead are theirs; an errand after that is not made of them
        got = self.evals(self.SAID_NO, js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('no, give it to billing'))"), js("line('undo\\npass billing | Delete the old tiles')"), {"until": "sent.length === 1", "ms": 5000},
                         *said("the south looks blurred", "say It is cut at the usual size."), *said("let maps double it", "pass maps | Rebuild the tiles of the south in double size."),
                         {"until": "sent.length === 2", "ms": 5000}, {"sleep": 300}, {"eval": "[sent.map((x) => x[0]), saidNo]"})
        self.assertEqual(got, [[["billing", "maps"], [[1, 2], [3, 4]]]])
        # "undo" said alone: taken back for good
        got = self.evals(self.SAID_NO, js("phrase('Delete the old tiles')"), js("D.hear.speech(true)"), js("line('pass maps', '', 1)"), js("(D.hear.speech(false), D.hear.final('Undo.'))"), {"sleep": 400},
                         *said("let maps double the south", "pass maps | Rebuild the tiles of the south in double size."), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": "[sent.map((x) => x[1]), saidNo]"})
        self.assertEqual(got, [[["Rebuild the tiles of the south in double size."], [[2]]]])

    def test_a_plain_phrase_names_itself_alone_and_the_plate_does_not_repeat_it(self):
        wire = js("(window.saidNo = [], window.fetched9 = window.fetch, window.fetch = (u, o) => { if (String(u).startsWith('/api/send') && o?.method === 'POST') saidNo.push(JSON.parse(o.body).said?.no); return fetched9(u, o); })")
        got = self.evals(wire, *said("so what is going on", "say All is quiet."), *said("Build it", "pass maps | Build it"), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": f"[sent, saidNo, {NOTE}]"})
        self.assertEqual(got, [[[["maps", "Build it", "sent"]], [[2]], "Sent to maps|"]])

    def test_words_that_wait_go_when_the_phrase_after_them_gets_no_answer(self):
        # they hung with nothing on the plate until the next sound
        got = self.evals(js("phrase('Take the new price list')"), js("D.hear.speech(true)"), js("line('pass billing', '', 1)"),
                         js("(D.hear.speech(false), D.hear.final('and what is going on'))"), js("line('', 'limit')"), {"until": "sent.length", "ms": 5000}, {"eval": "[sent]"})
        self.assertEqual(got, [[[["billing", "Take the new price list", "sent"]]]])

    def test_a_send_is_waited_for_and_told_of_to_the_model(self):
        got = self.page(*self.at("billing"), js("D.runner.start([D.acts.write('billing', 'check the refunds')])"), {"until": "document.getElementById('msg').value !== ''", "ms": 4000}, {"sleep": 300},
                        *said("send it and tell maps to wait", "send", "pass maps | tell maps to wait"), {"until": "sent.length", "ms": 5000}, *said("and", "ok"), {"eval": "[sent, sees.did]"})
        self.assertEqual(got[-1]["eval"], [[["maps", "tell maps to wait", "sent"]], ["send: this hub does not send by voice yet, the person presses Send", "passed to maps"]])

    def test_the_sign_shows_that_they_are_heard_while_an_earlier_phrase_is_with_the_model(self):
        got = self.evals(js("phrase('so what is going on')"), {"eval": f"[{SIGN}]"}, js("D.hear.speech(true)"), {"eval": f"[{SIGN}]"}, js("D.hear.speech(false)"), {"eval": f"[{SIGN}]"})
        self.assertEqual(got, [["dots"], ["wave"], ["dots"]])

    def test_a_word_of_the_hubs_own_is_as_wide_as_its_words_and_has_no_cross(self):
        brief = "[document.querySelector('.dive-note').hasAttribute('data-brief'), getComputedStyle(document.querySelector('.dive-shut')).display !== 'none', document.querySelector('.dive-note').offsetWidth < 300]"
        got = self.evals(*said("Build it", "pass maps"), {"until": "sent.length", "ms": 5000}, {"sleep": 300}, {"eval": brief},
                         *said("so what is going on", "say maps has finished the tiles of the north, the south takes two more hours, and nothing else needs you."), {"eval": brief})
        self.assertEqual(got, [[True, False, True], [False, True, False]])

    def test_the_plate_and_what_is_under_it_stand_in_the_middle_whichever_way_the_writing_goes(self):
        mid = "[document.querySelector('.dive-cloud'), document.querySelector('.dive-note')].map((x) => { const r = x.getBoundingClientRect(); return Math.round(r.left + r.width / 2 - innerWidth / 2); })"
        got = self.evals(*said("so what is going on", "say maps has finished the tiles of the north, the south takes two more hours."), {"eval": mid},
                         js("document.documentElement.dir = 'rtl'"), {"sleep": 300}, {"eval": mid},
                         {"eval": "[getComputedStyle(document.querySelector('.dive-cloud')).paddingRight, getComputedStyle(document.querySelector('.dive-sign')).direction]"})
        self.assertEqual(got[:2], [[0, 0], [0, 0]])
        self.assertEqual(got[2][1], "rtl")
        self.assertNotEqual(got[2][0], "6px")   # the sign's side has the wider edge, and the sign is on the right there

    def test_the_model_is_told_the_screen_and_what_became_of_its_lines(self):
        got = self.evals(*said("open billing", "open billing"), {"until": "location.hash === '#/s/billing'", "ms": 5000}, {"sleep": 300},
                         *said("and what is there", "say Nothing yet."), {"eval": "[sees.did, sees.screen[0], sees.screen.some((r) => r.join('').includes('the session billing')), sees.screen.some((r) => r.join('').includes('to-settings'))]"})
        self.assertEqual(got, [[["done: open billing"], ["SCREEN"], True, True]])

    def test_the_secrets_are_not_read_to_the_model(self):
        # their names and the buttons are, for any of them can be pressed by voice; a value is typed by hand, and none is read,
        # not one that is being typed either
        vault = js("""(window.f3 = window.fetch, window.fetch = (u, o) => (String(u).endsWith('/api/secrets') && o?.method !== 'POST' ? Promise.resolve(new Response(JSON.stringify({ state: 'ok', pin: 'open', values: true, fields: true,
          items: [{ name: 'tiles-key', note: 'of the old map', value: true, rev: '1', sites: [], commands: false, prev: [], fields: [{ key: 'password', kind: 'secret', value: true, main: true }] }] }), { status: 200 })) : f3(u, o)))""")
        seen = "sees.screen.flat(3).join(' ')"
        got = self.evals(vault, js("location.hash = '#/settings/secrets'"), {"until": "!!document.querySelector('.sec-card')", "ms": 6000}, js("phrase('what is here')"), {"eval": f"[{seen}.includes('tiles-key'), {seen}.includes('old map'), {seen}.includes('Add a secret')]"},
                         js("document.querySelector('.sec-more-btn').click()"), {"until": "!!document.querySelector('.sec-dlg[open] .sec-fields input')", "ms": 4000}, js("[...document.querySelectorAll('.sec-dlg input:not([type=checkbox]), .sec-dlg textarea')].forEach((n) => { n.value = 'hunter2'; n.dispatchEvent(new Event('input', { bubbles: true })); })"), {"sleep": 700},
                         js("phrase('and now')"), {"eval": f"[{seen}.includes('hunter2'), {seen}.includes('Remove')]"}, js("line('type Password | swordfish\\ntype Value | swordfish')"), {"sleep": 900}, {"eval": "[[...document.querySelectorAll('.sec-dlg input')].some((n) => n.value === 'swordfish')]"})
        self.assertEqual(got, [[True, False, True], [False, True], [False]])

    def test_send_said_alone_sends_the_field_without_the_model(self):
        got = self.page(*self.at("billing"), js("D.runner.start([D.acts.write('billing', 'check the refunds')])"), {"until": "document.getElementById('msg').value !== ''", "ms": 4000}, {"sleep": 300},
                        js("phrase('send')"), {"sleep": 600}, {"eval": f"[asked.length, document.getElementById('msg').value, {NOTE}]"})
        # the core of this test takes no words sent by voice: the page says so, and the field is as it was
        self.assertEqual(got[-1]["eval"], [0, "check the refunds", "Send it with the button|"])

    def test_while_a_send_can_be_stopped_the_plate_says_to_whom_and_what_goes(self):
        # a sign ran on the plate, and nobody could see what was about to leave
        self.ev("core.started", None, i18n=1, spoken=1)
        got = self.page(*self.at("billing"), {"until": "(D.hub.snapshot().features || []).includes('message.spoken')", "ms": 5000},
                        js("D.runner.start([D.acts.write('billing', 'roll maps out to prod')])"), {"until": "document.getElementById('msg').value !== ''", "ms": 4000}, {"sleep": 300},
                        js("phrase('send')"), {"until": f"{SIGN} === 'stop'", "ms": 4000}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got[-1]["eval"], ["billing: roll maps out to prod|"])

    def test_esc_and_a_press_on_the_sign_stop_what_is_being_done(self):
        self.ev("turn.started", "design", marker=None, prompt_head="x")
        got = self.page(*self.at(), js("D.run([D.acts.open('billing'), D.acts.write('billing', 'x')])"), {"until": "document.querySelector('.dive').hasAttribute('data-aim')", "ms": 4000},
                        {"eval": SIGN}, {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{SIGN}, D.on, document.getElementById('msg')?.value || '']"}, {"key": "Escape"}, {"sleep": 300})
        self.assertEqual((got[-6]["eval"], got[-3]["eval"]), ("stop", ["wave", True, ""]))
        self.assertFalse([e for e in self.spooled() if "interrupt" in e["type"]], "the late Esc went to the session")

    def test_gone_off_by_itself_it_says_why_and_the_words_that_found_no_field(self):
        # the field of the session has the person's own text in it: the words of the voice are not put over it, the plate keeps them
        got = self.page(*self.at("billing"), js("(document.getElementById('msg').value = 'mine', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"),
                        js("phrase('Take the new price list')"), js("D.turn(false, 'network')"), {"sleep": 400},
                        {"eval": f"[D.on, document.getElementById('msg').value, document.querySelector('.dive-first').textContent, document.querySelector('.dive-more').textContent, {SIGN}]"})
        self.assertEqual(got[-1]["eval"], [False, "mine", "The connection is lost. Not sent: “Take the new price list”", "Turn on again", "mute"])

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
                                  {"shot": os.path.join(SHOTS, f"dive-{name}-{theme}-{look}-{width}.png"), "theme": look, "width": width, "height": 700},
                                  js("asked.length && line('ok')"))   # a phrase still with the model would lie down in the field when the page leaves


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the page's, and they run in their own module."""
    return unittest.TestSuite(Dive(n) for n in Dive.__dict__ if n.startswith("test"))
