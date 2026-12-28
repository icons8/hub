"""Every phrase of voice control comes to something the person sees (spec d4041261). The owner said a command, the plate went
on saying "Listening" and nothing was done: the phrase had been taken for a talk nearby, its text had not come, or a noise in
the room had held the plan back, and not a word was said of it."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import os
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

js, LINE, MODE = D.js, D.LINE, D.MODE
SEE = {"eval": f"[{MODE}, {LINE}, location.hash]"}


def line(text, ms=3000):
    return {"until": f"({LINE}).startsWith({json.dumps(text)})", "ms": ms}


def lines(got):
    return [g["eval"] for g in got if isinstance(g.get("eval"), list)]


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Heard(D.Dive):
    def start(self):
        return self.at("design")

    def test_a_phrase_taken_for_a_talk_nearby_says_so_and_one_press_does_it(self):
        for text, first in (("he said open billing please", []), ("open the billing thing", [js("D.hear.answer({ no: asked.at(-1)[0], text: '-' })")])):   # by the page's own rule; by the model
            with self.subTest(text):
                got = self.page(*self.start(), js(f"phrase({json.dumps(text)})"), *first, line("I took that as not for me|Do it", 1500), {"eval": "[asked.length]"}, {"mclick": ".dive-press"},
                                {"until": f"asked.length === {len(first) + 1}", "ms": 2000}, {"eval": f"[asked.at(-1)[1], {MODE}]"},
                                # the person has said it is for the hub: the model's "people" counts for nothing now
                                js("D.hear.call({ no: asked.at(-1)[0], id: 'x', tool: 'open', args: { to: 'people', id: 'billing' } })"), {"until": "location.hash === '#/s/billing'", "ms": 4000})
                self.assertEqual(lines(got), [[len(first)], [text, "thinking"]])
                self.assertTrue(got[-1]["until"])

    def test_a_sound_with_no_words_is_told_of_and_takes_nothing_away(self):
        got = self.page(*self.start(), js("D.hear.speech(true)"), {"sleep": 700}, js("D.hear.speech(false)"), {"eval": f"[{MODE}, {LINE}]"}, line("Didn't catch that, say it again", 4500),
                        # an empty text, right away
                        *self.start(), js("(D.hear.speech(true), D.hear.live('ope'), D.hear.speech(false), D.hear.final(''))"), {"eval": f"[{LINE}]"},
                        # a knock is no phrase
                        *self.start(), js("(D.hear.speech(true), D.hear.speech(false), D.hear.final(' '))"), {"eval": f"[{LINE}]"},
                        # a chair moved while the hub works: the request goes on to its end
                        *self.start(), js("D.runner.start([D.acts.open('billing')])"), js("D.hear.speech(true)"), {"sleep": 700}, js("D.hear.speech(false)"),
                        {"until": "location.hash === '#/s/billing'", "ms": 6000})
        self.assertEqual(lines(got), [["thinking", "Deciding|"], ["Didn't catch that, say it again|"], ["Listening|"]])
        self.assertTrue(got[-1]["until"])

    def test_words_that_never_come_offer_to_connect_anew(self):
        sound = [js("D.hear.speech(true)"), {"sleep": 600}, js("(D.hear.speech(false), D.hear.live('a'), D.hear.final(''))")]
        got = self.page(*self.start(), *sound * 3, js("D.hear.speech(true)"), {"sleep": 600}, js("D.hear.speech(false)"), line("There is sound, but no words come through|Turn on again", 5000), {"mclick": ".dive-press"},
                        {"sleep": 300}, {"eval": f"[D.on, {LINE}]"})
        self.assertEqual(lines(got), [[True, "Listening|"]])

    def test_a_noise_without_an_end_does_not_hold_the_request(self):
        # music: the voice never "ends", the finished text does not come. The live words are the phrase, and it is done once
        got = self.page(*self.start(), js("(D.hear.speech(true), D.hear.live('Open billing'))"), {"until": f"({LINE}).startsWith('Listening')", "ms": 1500}, {"until": "location.hash === '#/s/billing'", "ms": 6000},
                        js("(location.hash = '#/s/design')"), {"until": "location.hash === '#/s/design'", "ms": 2000}, {"sleep": 200}, js("D.hear.final('Open billing.')"), {"sleep": 700}, SEE,
                        # its text has come, and somebody speaks on and on
                        js("(D.hear.speech(true), D.hear.final('Open maps.'), 1)"), {"until": "location.hash === '#/s/maps'", "ms": 5000})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        self.assertEqual(lines(got)[0][2], "#/s/design")

    def test_the_finished_text_after_the_live_words_were_taken_for_it(self):
        live = "(D.hear.speech(true), D.hear.live('{}'))"
        at = "[location.hash, asked.length]"
        got = self.page(*self.start(), js(live.format("Open billing")), {"until": "location.hash === '#/s/billing'", "ms": 6000}, {"sleep": 500},
                        js("D.hear.final('Open maps.')"), {"until": "location.hash === '#/s/maps'", "ms": 4000}, js("D.undo()"), {"sleep": 500}, {"eval": at},   # heard otherwise: the first one was taken back
                        # the same words once more are a request of their own
                        *self.start(), js(live.format("Open billing")), {"until": "location.hash === '#/s/billing'", "ms": 6000}, js("(location.hash = '#/s/design')"), {"sleep": 700},
                        js("D.hear.live('Open billing')"), js("D.hear.final('Open billing.')"), {"until": "location.hash === '#/s/billing'", "ms": 4000},
                        # the end of a phrase whose beginning went with the text before it is not a request
                        *self.start(), js("(D.hear.speech(true), D.hear.live('Open maps'), D.hear.live(' tell design to'), D.hear.final('Open maps.'), D.hear.live(' open billing'))"),
                        {"until": f"({LINE}).includes(\"Didn't catch that\")", "ms": 6000}, {"eval": at})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        self.assertEqual(lines(got), [["#/s/design", 0], ["#/s/maps", 0]])

    def test_a_plan_waits_while_what_was_said_against_it_is_weighed(self):
        slow = js("(window.hits = 0, D.runner.start([{ id: 'open', name: 'maps', run: () => new Promise((r) => setTimeout(r, 300)), check: () => true }, { id: 'open', name: 'billing', run() { hits += 1; }, check: () => hits > 0 }]))")
        got = self.page(*self.start(), slow, js("phrase('I meant the other one leave this alone')"), {"sleep": 3000}, {"eval": "[hits, D.runner.state().mode]"},
                        *self.start(), slow, js("D.hear.speech(true)"), {"until": "hits === 1", "ms": 4000})   # a voice that goes on and on holds it for a moment only
        self.assertEqual(lines(got), [[0, "frozen"]])
        self.assertTrue(got[-1]["until"])

    def test_what_stands_on_the_plate_keeps_its_presses(self):
        noise = [js("D.hear.speech(true)"), {"sleep": 600}, js("(D.hear.speech(false), D.hear.final(''))")]
        got = self.page(*self.start(), js("D.ask('For whom?', 'Say a name or press it: ' + D.named('billing'), null, (n) => { window.picked = n; })"), *noise, {"eval": f"[{LINE}]"}, {"mclick": ".dive-more .dive-name"}, {"eval": "[window.picked]"},
                        # the keys under the person's fingers are no words
                        *self.start(), js("D.hear.speech(true)"), {"sleep": 600}, js("document.body.dispatchEvent(new KeyboardEvent('keydown', { key: 'a', bubbles: true }))"), js("D.hear.speech(false)"), {"sleep": 3300}, {"eval": f"[{LINE}]"})
        self.assertEqual(lines(got), [["For whom?|Didn't catch that, say it again. Say a name or press it: billing"], ["billing"], ["Listening|"]])

    def test_an_end_without_a_text_says_nothing_and_loses_no_words(self):
        # the recognizer closes a phrase and then once more with nothing in it: "I did not catch that" came up after each of them
        got = self.page(*self.start(), js("phrase('make it nicer here somehow')"), js("(D.hear.live(' somehow'), D.hear.final(''))"), {"sleep": 200}, {"eval": f"[{LINE}, asked.length]"},
                        # words of a new phrase, and its text is lost: they are the phrase
                        {"sleep": 1700}, js("(D.hear.speech(true), D.hear.live('sort out the build'), D.hear.speech(false, 900, 0), D.hear.final(''))"), {"until": "asked.length === 2", "ms": 6000}, {"eval": "asked.at(-1)"})
        self.assertEqual(lines(got)[0], ["Deciding|", 1])
        self.assertEqual(got[-1]["eval"][1], "sort out the build")

    def test_what_is_over_does_not_come_back(self):
        live = "(D.hear.speech(true), D.hear.live('{}'))"
        got = self.page(*self.start(), js("D.runner.start([D.acts.open('billing')])"), js("D.stop()"), js("D.say({ line: 'The north is cut' })"), {"sleep": 5600}, js("D.redraw()"), {"eval": f"[{LINE}]"},
                        # done by its live words, and its text comes when the next phrase has begun with the same word
                        *self.start(), js(live.format("Open billing")), {"until": "location.hash === '#/s/billing'", "ms": 6000}, js("(location.hash = '#/s/design')"), {"sleep": 700}, js("D.hear.live('Open')"), js("D.hear.final('Open billing.')"),
                        {"sleep": 2600}, {"eval": "[location.hash]"},
                        # a question asked meanwhile is not against the plan
                        *self.start(), js("(window.hits = 0, D.runner.start([{ id: 'open', name: 'maps', run: () => new Promise((r) => setTimeout(r, 300)), check: () => true }, { id: 'open', name: 'billing', run() { hits += 1; }, check: () => hits > 0 }]))"),
                        js("phrase('what is there in the schedule for tomorrow')"), {"until": "hits === 1", "ms": 4000})
        self.assertEqual(lines(got), [["Listening|"], ["#/s/design"]])
        self.assertTrue(got[-1]["until"])

    def test_go_on_works_after_an_answer_was_read(self):
        got = self.page(*self.start(), js("D.runner.start([D.acts.open('billing')])"), js("D.stop()"), js("D.say({ line: 'The north is cut' })"), {"sleep": 5600}, js("phrase('go on')"), {"until": "location.hash === '#/s/billing'", "ms": 4000})
        self.assertTrue(got[-1]["until"])

    def test_a_silent_model_is_told_of_with_the_words_themselves(self):
        got = self.page(*self.start(), js("phrase('make it nicer here somehow')"), {"eval": f"[{MODE}]"}, {"until": f"({LINE}).startsWith(\"ChatGPT didn't answer|\u00abmake it nicer here somehow\u00bb\")", "ms": 14_500})
        self.assertEqual(lines(got), [["thinking"]])
        self.assertTrue(got[-1]["until"])

    def test_a_word_with_nothing_to_answer_is_not_met_with_silence(self):
        for text in ("yes", "no", "stop", "go on", "send", "undo"):
            with self.subTest(text):
                got = self.page(*self.start(), js(f"phrase({json.dumps(text)})"), {"sleep": 1400}, {"eval": f"[{LINE}]"})
                self.assertNotIn(lines(got)[0][0], ("Listening|", "|"))

    def test_an_answer_that_was_read_does_not_come_back(self):
        got = self.page(*self.start(), js("D.say({ line: 'The north is cut' })"), {"sleep": 5600}, {"eval": f"[{LINE}]"}, js("D.redraw()"), {"eval": f"[{LINE}]"})
        self.assertEqual(lines(got), [["Listening|"]] * 2)

    def test_the_log_has_how_each_phrase_ended_and_no_word_of_it(self):
        go = self.start()
        go[-3] = {"eval": go[-3]["eval"].replace("hear() {},", "hear() {}, log: (x) => (window.logged ||= []).push(x),")}
        got = self.page(*go, js("phrase('Open billing')"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"sleep": 700}, js("phrase('he said open maps')"), js("phrase('make it nicer here somehow')"),
                        js("D.hear.answer({ no: asked.at(-1)[0], text: '?' })"), {"sleep": 200}, js("phrase('what about the weather')"), js("D.hear.answer({ no: asked.at(-1)[0], text: 'It is not in the hub.' })"), {"sleep": 200},
                        js("D.turn(false)"), {"eval": "logged.map((x) => [x.k, x.len || 0, x.how, x.rule || ''].join(' '))"})
        self.assertEqual(lines(got), [["on 0  ", "phrase 12 answer open", "phrase 17 not_mine retold", "phrase 26 unheard model", "phrase 22 answer model", "off 0 asked "]])


class Log(unittest.TestCase):
    def test_a_press_by_voice_does_not_hold_the_voices_own_requests(self):
        # the page lets only the listed writes out right after such a press: the line of the log was lost, and the press could be taken for a refused one
        from modules.web import diveweb
        with open(os.path.join(os.path.dirname(diveweb.__file__), "bundled", "dive", "controls.js"), encoding="utf-8") as f:
            listed = f.read().split("const HARMLESS", 1)[1].split("]", 1)[0]
        self.assertEqual([p for p in diveweb.PATHS if f'"{p}"' not in listed], [])

    def test_no_word_gets_into_the_line(self):
        from modules.web import diveweb
        self.assertEqual(diveweb.line({"k": "phrase", "n": 3, "len": 24, "wait": 1840, "ms": 2100, "how": "not_mine", "rule": "retold", "text": "open maps"}),
                         "phrase 3: 24 characters, text 1840 ms after the voice, not_mine by retold in 2100 ms")
        self.assertEqual(diveweb.line({"k": "phrase", "n": "maps", "len": True, "how": "open maps", "rule": ["maps"], "ms": -5}),
                         "phrase 0: 0 characters, text 0 ms after the voice, other by other in 0 ms")
        self.assertTrue(diveweb.line({"k": "phrase", "how": "done", "rule": "model", "first": 780, "pieces": 2, "pause": 900, "alike": True, "kind": "open"})
                        .endswith("done by model in 0 ms, seen at 780 ms, the live words the same, 2 pieces, up to 900 ms apart, tool open"))
        self.assertTrue(diveweb.line({"k": "phrase", "first": "maps", "pieces": ["maps"], "alike": "maps", "kind": "maps"}).endswith("in 0 ms, tool other"))
        self.assertEqual([diveweb.line(x) for x in ({"k": "on"}, {"k": "off", "how": "quiet"}, {"k": "off", "how": "maps"}, {"k": "sound", "ms": 900}, {"k": "maps"}, {})],
                         ["on", "off (quiet)", "off (other)", "a sound of 900 ms, no words came of it", "", ""])


def load_tests(loader, _standard, _pattern):
    """The tests of the class this one stands on run in its own module."""
    own = unittest.TestSuite(Heard(n) for n in loader.getTestCaseNames(Heard) if n in vars(Heard))
    return unittest.TestSuite([own, loader.loadTestsFromTestCase(Log)])
