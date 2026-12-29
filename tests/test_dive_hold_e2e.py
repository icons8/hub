"""What is about to leave the hub by voice stands on the plate first (modules/web/bundled/dive/hold.js, waitview.js): five
seconds with the words, whom they are for, "Send" and "Cancel", the same for a message, an answer to a card and the field.
It ran past in a second and a half, a message had no such time at all, and a cough took the request away."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from tests import test_dive_e2e as D
from tests import test_dive_reply_e2e as R
from tests.fakes import cut

js, said, NOTE, SIGN = D.js, D.said, D.NOTE, D.SIGN
WAIT = "document.querySelector('.dive-wait')"
ON = {"until": f"!!{WAIT}", "ms": 5000}
COUGH = js("(D.hear.speech(true), D.hear.speech(false), D.hear.final('', true))")
LEFT = f"Number({WAIT}.style.getPropertyValue('--left'))"
MAPS = "maps: count the stations of the north|"


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Hold(R.Reply):
    def setUp(self):
        D.Dive.setUp(self)

    def at(self, name="design"):
        up = json.loads(json.dumps(D.UP).replace("window.leaves ?? 200", "undefined").replace("swap: 0", "swap: undefined"))
        return [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/{name}"}, *up, D.WIRE]

    ASKS = said("maps, count the stations of the north", "pass maps | count the stations of the north")

    def test_a_message_stands_five_seconds_with_whom_it_is_for_and_goes_by_itself(self):
        got = self.evals(*self.ASKS, ON, {"sleep": 3800}, {"eval": f"[{NOTE}, sent.length, {SIGN}, [...document.querySelectorAll('.dive-acts button > span')].map((x) => x.textContent)]"},
                         {"until": "sent.length", "ms": 4000}, {"sleep": 1500}, {"eval": f"[sent, {NOTE}, !!{WAIT}]"})
        self.assertEqual(got, [[MAPS, 0, "stop", ["Send", "Cancel"]], [[["maps", "count the stations of the north", "sent"]], "Sent to maps|", False]])

    def test_tab_the_button_and_the_word_let_it_go_at_once(self):
        for how, go in (("Tab", [{"key": "Tab"}]), ("the button", [{"mclick": ".dive-go"}]), ("the word", [js("phrase('Send it.')")])):
            with self.subTest(how):
                got = self.evals(*self.ASKS, ON, {"sleep": 400}, *go, {"until": "sent.length", "ms": 1500}, {"sleep": 5500}, {"eval": "[sent.length, asked.length]"})
                self.assertEqual(got, [[1, 1]])   # once, and the word is no phrase for the model

    def test_esc_the_button_and_the_word_keep_it_back_and_a_press_still_sends_it(self):
        for how, no in (("Esc", {"key": "Escape"}), ("the button", {"mclick": ".dive-cancel"}), ("cancel", js("phrase('Cancel')")), ("no", js("phrase('No, don\\'t send it.')"))):
            with self.subTest(how):
                got = self.evals(*self.ASKS, ON, {"sleep": 400}, no, {"sleep": 5600}, {"eval": f"[sent.length, asked.length, {NOTE}]"},
                                 {"mclick": ".dive-press"}, {"until": "sent.length", "ms": 3000}, {"eval": "[sent[0][2]]"})
                self.assertEqual(got, [[0, 1, "Not sent: \u201ccount the stations of the north\u201d|Send to maps"], ["draft"]])

    def test_tab_goes_through_the_fields_where_there_is_text_that_is_not_the_one_that_waits(self):
        typed = "(document.getElementById('msg').focus(), document.getElementById('msg').value = %s, document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"
        form = "(document.body.insertAdjacentHTML('beforeend', '<input id=\"form\">'), document.getElementById('form').focus())"
        got = self.evals(js(typed % "'half a letter'"), *self.ASKS, ON, {"sleep": 400}, {"eval": f"[{WAIT}.hasAttribute('data-tab')]"}, {"key": "Tab"}, {"sleep": 300},
                         {"eval": "[sent.length, document.activeElement.id !== 'msg']"}, js(form), {"sleep": 200}, {"eval": f"[{WAIT}.hasAttribute('data-tab')]"},
                         js(typed % "''"), {"sleep": 200}, {"eval": f"[{WAIT}.hasAttribute('data-tab')]"}, {"key": "Tab"}, {"until": "sent.length", "ms": 1500}, {"eval": "[sent.length]"})
        self.assertEqual(got, [[False], [0, True], [False], [True], [1]])

    def test_shift_tab_a_key_with_another_and_a_word_being_composed_are_not_send(self):
        key = "document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true, %s }))"
        got = self.evals(*self.ASKS, ON, {"sleep": 400}, {"eval": "[" + ", ".join(key % x for x in ("shiftKey: true", "ctrlKey: true", "altKey: true", "isComposing: true", "repeat: true")) + "]"},
                         {"sleep": 300}, {"eval": "[sent.length]"}, {"eval": "[" + key % "code: 'Tab'" + "]"}, {"sleep": 300}, {"eval": "[sent.length]"},
                         {"eval": "[" + key % "code: 'Tab'" + "]"})
        self.assertEqual(got, [[True, True, True, True, False], [0], [False], [1], [True]])   # nothing waits any more: Tab is the page's

    def test_a_cough_stops_the_time_and_it_goes_on(self):
        # "no words" a second after the request took it away: they said it all again two minutes later
        got = self.evals(js("phrase('maps, count the stations of the north')"), COUGH, js("line('pass maps | count the stations of the north', '', 1)"), ON, {"sleep": 1500},
                         js("D.hear.speech(true)"), {"sleep": 6000}, {"eval": f"[{NOTE}, sent.length, {SIGN}, {WAIT}.hasAttribute('data-paused'), {LEFT} < 0.85]"},
                         js("(D.hear.speech(false), D.hear.final('', true))"), {"sleep": 600}, {"eval": f"[{NOTE}, sent.length, {WAIT}.hasAttribute('data-paused')]"}, {"until": "sent.length", "ms": 4500}, {"eval": "[sent]"})
        self.assertEqual(got, [[MAPS, 0, "wave", True, True], [MAPS, 0, False], [[["maps", "count the stations of the north", "sent"]]]])

    def test_a_sound_at_the_very_end_leaves_time_to_say_no_once_more(self):
        got = self.evals(*self.ASKS, ON, {"sleep": 4000}, COUGH, {"sleep": 200}, COUGH, {"sleep": 1200}, {"eval": "[sent.length]"}, js("phrase('no')"), {"sleep": 2500}, {"eval": "[sent.length]"})
        self.assertEqual(got, [[0], [0]])

    def test_words_put_to_it_go_in_the_same_message_and_the_time_begins_anew(self):
        node = "(window.was = document.querySelector('.dive-go'), document.querySelector('.dive-line').getAnimations().forEach((x) => x.finish()))"
        got = self.evals(*self.ASKS, ON, {"sleep": 3500}, js(node), js("phrase('and of the south')"), {"sleep": 2500}, {"eval": f"[sent.length, {NOTE}, {SIGN}, sees.did[0].startsWith('NOT SENT YET')]"},
                         js("line('pass maps')"), {"sleep": 3000}, {"eval": f"[sent.length, {NOTE}, was.isConnected, document.querySelector('.dive-line').getAnimations().length]"},
                         {"until": "sent.length", "ms": 3500}, {"sleep": 500}, {"eval": "[sent]"})
        both = "count the stations of the north and of the south"
        self.assertEqual(got, [[0, MAPS, "wave", True], [0, f"maps: {both}|", True, 0], [[["maps", both, "sent"]]]])

    def test_a_request_that_waits_unseen_is_never_and_said_again_it_goes_once(self):
        # a new sound had begun before the model answered: the words waited with nothing on the plate, "why did you not pass it?"
        # - and the model, not told that they had not left, passed them once more: both went in one message
        again = "Listen, count all of the stations of the north for me"
        got = self.evals(js("phrase('maps, count the stations of the north')"), js("D.hear.speech(true)"), js("line('pass maps | count the stations of the north', '', 1)"), {"sleep": 500}, {"eval": f"[{NOTE}]"},
                         js("(D.hear.speech(false), D.hear.final('why did you not pass it?'))"), {"eval": "[sees.did.length, sees.did[0].includes('count the stations of the north')]"},
                         js(f"line('say It waits.\\npass maps | {again}')"), {"sleep": 400}, {"eval": f"[{NOTE}, document.querySelector('.dive-told')?.textContent]"}, {"key": "Tab"}, {"until": "sent.length", "ms": 2000}, {"eval": "[sent]"})
        self.assertEqual(got, [[MAPS], [1, True], [f"maps: {again}|", "It waits."], [[["maps", again, "sent"]]]])

    def test_words_that_did_not_go_and_were_said_again_do_not_come_up_after_they_went(self):
        got = self.evals(js("phrase('let the northern stations be counted by default for the map')"), js("line('', 'failed')"), {"eval": f"[{NOTE}.startsWith('Not sent')]"},
                         *said("let the northern stations be counted for the map as a rule", "pass maps"), ON, {"sleep": 350}, {"key": "Tab"}, {"until": "sent.length", "ms": 2000},
                         {"sleep": 500}, {"key": "Escape"}, {"sleep": 400}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[True], [""]])
        # ... and other words do not take them away
        got = self.evals(js("phrase('let the northern stations be counted by default for the map')"), js("line('', 'failed')"), *said("billing, send the letter to the bank", "pass billing"), ON, {"sleep": 350}, {"key": "Tab"},
                         {"until": "sent.length", "ms": 2000}, {"sleep": 500}, {"key": "Escape"}, {"sleep": 400}, {"eval": f"[{NOTE}.startsWith('Not sent')]"}, name="maps")
        self.assertEqual(got, [[True]])

    def test_a_request_alike_but_for_a_name_is_another_one_and_nothing_of_the_first_is_lost(self):
        anna, peter = "send the letter about the refunds to Anna", "send the letter about the refunds to Peter"
        got = self.evals(*said(f"maps, {anna}", f"pass maps | {anna}"), ON, *said(f"and {peter}", f"pass maps | {peter}"), {"sleep": 400}, {"eval": f"[{NOTE}]"})
        self.assertEqual(got, [[f"maps: {anna} {peter}|"]])
        # ... nor does one that went to another session take away what did not reach the first
        got = self.evals(js("window.answers = (b) => (b.session === 'maps' ? { ok: false, error: 'maps is busy' } : null)"), *said("maps, restart the server and check the logs", "pass maps | restart the server and check the logs"),
                         ON, {"sleep": 400}, {"key": "Tab"}, {"until": f"{NOTE}.includes('Not sent')", "ms": 3000}, *said("billing, restart the server and check the logs", "pass billing | restart the server and check the logs"),
                         ON, {"sleep": 400}, {"key": "Tab"}, {"until": "sent.length === 2", "ms": 3000}, {"sleep": 400}, {"key": "Escape"}, {"sleep": 400}, {"eval": f"[{NOTE}]"}, name="billing")
        self.assertEqual(got, [["maps is busy. Not sent: \u201crestart the server and check the logs\u201d|Send to maps"]])

    def test_words_put_to_it_and_then_a_sound_that_was_not_made_out_wait_for_a_press(self):
        # "and the south" - and a "no, don't" that nobody made out before the model has answered: it went by itself
        got = self.evals(*self.ASKS, ON, js("phrase('and of the south')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), js("line('pass maps')"), {"sleep": 6500}, {"eval": f"[sent.length, {WAIT}.hasAttribute('data-asks')]"})
        self.assertEqual(got, [[0, True]])

    def test_no_said_of_two_that_wait_keeps_both(self):
        got = self.evals(*said("maps count the north, billing the south", "pass maps | count the north", "pass billing | count the south"), ON, *said("no, neither of them yet", "undo"), {"sleep": 400}, {"eval": f"[{NOTE}]"},
                         {"key": "Escape"}, {"sleep": 300}, {"eval": f"[{NOTE}, sent.length]"})
        self.assertEqual(got, [["Not sent: \u201ccount the north\u201d|Send to maps"], ["Not sent: \u201ccount the south\u201d|Send to billing", 0]])

    def test_a_sound_that_was_not_made_out_leaves_it_to_a_press(self):
        got = self.evals(*self.ASKS, ON, {"sleep": 400}, js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), {"sleep": 6000}, {"eval": f"[sent.length, {NOTE}, {SIGN}, {WAIT}.hasAttribute('data-asks')]"},
                         {"mclick": ".dive-go"}, {"until": "sent.length", "ms": 2000}, {"eval": "[sent.length]"})
        self.assertEqual(got, [[0, MAPS + "I didn't make out the last words", "wave", True], [1]])

    def test_a_long_text_that_is_scrolled_or_held_under_a_finger_is_being_read_and_the_time_begins_anew_after_that(self):
        # a thousand characters are not read in five seconds
        long = " ".join(f"count the stations of line {i} and write which of them are not on the map yet." for i in range(40))
        touch = "document.querySelector('.dive-goes').dispatchEvent(new TouchEvent('%s', { bubbles: true }))"
        got = self.evals(*said("maps, all of it", f"pass maps | {long}"), ON, {"sleep": 3000}, js("document.querySelector('.dive-goes').scrollTop = 60"), {"sleep": 300},
                         {"eval": f"[{WAIT}.hasAttribute('data-paused'), {SIGN}, {LEFT}, document.querySelector('.dive-goes').scrollTop]"}, {"sleep": 3500}, {"eval": f"[sent.length, {WAIT}.hasAttribute('data-paused')]"},
                         js(touch % "touchstart"), {"sleep": 6000}, {"eval": f"[sent.length, {WAIT}.hasAttribute('data-paused')]"}, js(touch % "touchend"), {"sleep": 3500}, {"eval": "[sent.length]"},
                         {"until": "sent.length", "ms": 3500}, {"eval": "[sent.length, sent[0][1].length]"})
        self.assertEqual(got, [[True, "wave", 1, 60], [0, False], [0, True], [0], [1, len(long)]])
        # the text scrolls, the two presses do not
        got = self.evals(*said("maps, all of it", f"pass maps | {long}"), ON, {"sleep": 400}, {"eval": "[document.querySelector('.dive-goes').scrollHeight > document.querySelector('.dive-goes').clientHeight, document.querySelector('.dive-go').getBoundingClientRect().bottom < document.querySelector('.dive-note').getBoundingClientRect().bottom, document.querySelector('.dive-note').offsetHeight <= innerHeight * 0.6 + 1]"})
        self.assertEqual(got, [[True, True, True]])

    def test_send_it_said_in_other_words_lets_it_go(self):
        got = self.evals(*self.ASKS, ON, {"sleep": 400}, *said("yes, that is right, let it go", "send"), {"until": "sent.length", "ms": 1500}, {"eval": "[sent.length]"})
        self.assertEqual(got, [[1]])

    def test_two_messages_of_one_answer_go_one_after_another_and_a_second_tab_does_not_send_the_unseen_one(self):
        got = self.evals(*said("maps count the north, billing the south", "pass maps | count the north", "pass billing | count the south"), ON, {"sleep": 400}, {"key": "Tab"}, {"key": "Tab"}, {"sleep": 700},
                         {"eval": f"[sent.map((x) => x[0]), {NOTE}]"}, {"key": "Tab"}, {"until": "sent.length === 2", "ms": 2000}, {"sleep": 300}, {"eval": f"[sent.map((x) => x[0]), {NOTE}]"})
        self.assertEqual(got, [[["maps"], "billing: count the south|"], [["maps", "billing"], "Sent to maps. Sent to billing: count the south|"]])

    def test_what_they_asked_to_open_after_it_stays_on_the_screen(self):
        got = self.evals(*said("maps count the north, and open billing", "pass maps | count the north", "open billing"), {"until": "location.hash === '#/s/billing'", "ms": 2000}, {"eval": "[sent.length]"},
                         {"key": "Tab"}, {"until": "sent.length", "ms": 2000}, {"sleep": 1000}, {"eval": "[location.hash]"})
        self.assertEqual(got, [[0], ["#/s/billing"]])

    def test_off_said_with_it_waits_till_it_has_gone_and_the_cross_lays_it_in_the_field(self):
        got = self.evals(*said("maps count the north, and turn off", "pass maps | count the north", "off"), ON, {"sleep": 500}, {"eval": "[D.on, sent.length]"}, {"until": "!D.on", "ms": 7000}, {"eval": "[sent.length]"})
        self.assertEqual(got, [[True, 0], [1]])
        got = self.evals(*said("design, count the north", "pass design | count the north"), ON, {"mclick": ".dive-off"}, {"sleep": 5600}, {"eval": "[sent.length, document.getElementById('msg').value]"})
        self.assertEqual(got, [[0, "count the north"]])
        # going on with the talk they want it on; "send it" about what waits for a word sends it first
        got = self.evals(*said("maps count the north, and turn off", "pass maps | count the north", "off"), ON, *said("no, stay on, what is billing doing", "say Nothing now."), {"until": "sent.length", "ms": 7500}, {"sleep": 800}, {"eval": "[D.on, sent.length]"})
        self.assertEqual(got, [[True, 1]])
        got = self.evals(*self.ASKS, ON, js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), *said("yes, send it and turn off", "send", "off"), {"until": "!D.on", "ms": 3000}, {"eval": "[sent.length, D.on]"})
        self.assertEqual(got, [[1, False]])
        got = self.evals(*self.ASKS, ON, *said("and turn off after that", "off"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), {"sleep": 300}, {"eval": "[D.on, sent.length]"}, name="maps")
        self.assertEqual(got, [[False, 0]])
        # what will not go without a press does not keep the microphone on, and what was kept back is not lost: both lie in the field
        clear = "(document.getElementById('msg').value = '', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"   # (what was laid there is kept over a reload)
        for how, act in (("not made out", js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())")), ("Cancel", {"mclick": ".dive-cancel"})):
            with self.subTest(how):
                got = self.evals(js(clear), *said("design, count the north, and turn off", "pass design | count the north", "off"), ON, {"sleep": 400}, act, {"until": "!D.on", "ms": 2000},
                                 {"sleep": 200}, {"eval": "[D.on, sent.length, document.getElementById('msg').value]"}, js(clear))
                self.assertEqual(got, [[False, 0, "count the north"]])

    # --- an answer to a card, and the field
    def test_an_answer_to_a_card_waits_the_same_and_takes_the_same_keys(self):
        self.card("billing", "How shall the letter go?", ("Mail", "Site"))
        for how, act, want in (("Tab", {"key": "Tab"}, 1), ("Esc", {"key": "Escape"}, 0), ("no", js("phrase('no')"), 0), ("send", js("phrase('send')"), 1)):
            with self.subTest(how):
                got = self.page(*self.begin(), *said("the second one", "answer billing 2"), ON, {"sleep": 1700}, {"eval": f"[given.length, {NOTE}]"}, act, {"sleep": 900}, {"eval": "[given.length]"}, {"sleep": 5200}, {"eval": "[given.length]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[0, "Answer to billing: Site|"], [want], [want]])

    def test_a_cough_does_not_take_the_answer_and_another_one_takes_its_place(self):
        self.card("billing", "How shall the letter go?", ("Mail", "Site"))
        got = self.page(*self.begin(), *said("the first", "answer billing 1"), ON, COUGH, {"sleep": 500}, {"eval": f"[{NOTE}]"}, *said("no, the second", "answer billing 2"), {"sleep": 300}, {"eval": f"[{NOTE}]"},
                        {"until": "given.length", "ms": 7000}, {"sleep": 5500}, {"eval": "[given]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [["Answer to billing: Mail|"], ["Answer to billing: Site|"], [[["billing", ["Site"], "voice"]]]])

    def test_a_card_answered_by_hand_meanwhile_is_not_answered_again(self):
        self.card("billing", "How shall the letter go?", ("Mail", "Site"))
        got = self.page(*self.begin(), *said("the first", "answer billing 1"), ON, {"sleep": 300}, js("D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending = []"), {"sleep": 6000}, {"eval": f"[given.length, {NOTE}]"})
        self.assertEqual(got[-1]["eval"], [0, ""])

    def test_the_field_waits_the_same_and_changed_by_hand_it_does_not_go(self):
        self.ev("core.started", None, i18n=1, spoken=1)
        begin = [*self.at("billing"), {"until": "(D.hub.snapshot().features || []).includes('message.spoken')", "ms": 5000},
                 js("D.runner.start([D.acts.write('billing', 'check the refunds')])"), {"until": "document.getElementById('msg').value !== ''", "ms": 4000}, {"sleep": 300}, js("phrase('send')"), ON, {"sleep": 1700}]
        got = self.page(*begin, {"eval": f"[sent.length, {NOTE}]"}, js("document.getElementById('msg').focus()"), {"key": "Tab"}, {"until": "sent.length", "ms": 1500}, {"sleep": 300}, {"eval": "[sent, document.getElementById('msg').value]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[0, "billing: check the refunds|"], [[["billing", "check the refunds", "sent"]], ""]])
        got = self.page(*begin, js("(document.getElementById('msg').value = 'check them later', document.getElementById('msg').dispatchEvent(new Event('input', { bubbles: true })))"), {"sleep": 5500},
                        {"eval": f"[sent.length, {NOTE}, document.getElementById('msg').value]"})
        self.assertEqual(got[-1]["eval"], [0, "Not sent, the text is in the field|", "check them later"])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Hold(n) for n in Hold.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
