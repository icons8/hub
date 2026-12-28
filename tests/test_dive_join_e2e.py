"""One request said with pauses in it (spec d4704025, slice 1). The owner stopped to think in the middle of a phrase, and the
plate said "Making it out" and did the first half of it. Here the sounds and the texts come as the ears bring them: the text
of a piece about two seconds after its words, when the next piece is already being said."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

js, LINE, MODE = D.js, D.LINE, D.MODE
ASKED = {"eval": "asked.map((x) => x[1])"}
TOP = {"eval": f"[{MODE}, {LINE}]"}


def on(live="", after=0):
    """The voice begins; live — the words that come while it goes on."""
    return js(f"(D.hear.speech(true){f', D.hear.live({json.dumps(live)})' if live else ''})")


def off(still=0):
    """The voice has ended: `still` ms of silence have passed since the sound itself."""
    return js(f"D.hear.speech(false, 900, {still})")


def text(words):
    return js(f"D.hear.final({json.dumps(words)})")


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Joined(D.Dive):
    def start(self):
        return self.at("design")

    def said(self, *steps):
        return [g["eval"] for g in self.page(*self.start(), *steps, ASKED) if isinstance(g.get("eval"), list)]

    def test_a_pause_inside_a_request_makes_one_request(self):
        # the text of the first half comes while the second one is being said
        got = self.said(on("Tell billing to check"), off(700), {"sleep": 500}, on(" the refunds for November"), {"sleep": 300}, text("Tell billing to check"), {"sleep": 1600}, ASKED, off(700),
                        text("the refunds for November."), {"sleep": 200})
        self.assertEqual(got, [[], ["Tell billing to check the refunds for November."]])

    def test_the_log_says_in_how_many_pieces_it_was_said(self):
        go = self.start()
        go[-3] = {"eval": go[-3]["eval"].replace("hear() {},", "hear() {}, log: (x) => (window.logged ||= []).push(x),")}
        got = self.page(*go, on("Sort out why"), off(700), {"sleep": 400}, on(" the build fell"), text("Sort out why"), off(700), text("the build fell"), js("D.turn(false)"),
                        {"eval": "logged.filter((x) => x.k === 'phrase').map((x) => [x.pieces, x.pause >= 1000 && x.pause < 3000, x.alike])"})
        self.assertEqual(got[-1]["eval"], [[2, True, True]])

    def test_the_first_half_already_with_the_model_is_dropped_by_the_words_that_follow(self):
        got = self.said(on("Sort out why the build fell"), off(2500), text("Sort out why the build fell"), {"sleep": 300}, on(), {"sleep": 400}, {"eval": "[gone.length]"}, js("D.hear.live(' and mend it')"),
                        {"eval": "[gone.length]"}, off(), text("and mend it"), {"sleep": 200}, {"eval": "[gone.length]"})
        self.assertEqual(got, [[0], [1], [1], ["Sort out why the build fell", "Sort out why the build fell and mend it"]])

    def test_what_is_done_already_stays_a_request_of_its_own(self):
        # more than a second and a half later, and the first one has been done: two requests, both done
        got = self.said(on("Open billing"), off(2500), text("Open billing"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, on("Open maps"), off(2500), text("Open maps"),
                        {"until": "location.hash === '#/s/maps'", "ms": 4000}, {"sleep": 500}, js("D.undo()"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"eval": "[location.hash]"})
        self.assertEqual(got, [["#/s/billing"], []])

    def test_a_place_opened_by_the_first_half_is_left_when_the_whole_asks_for_something_else(self):
        soon = js("(D.turn(false), import('/ext/dive/main.js').then((m) => { window.still = 1000; D = m.createDive(m.dive.hub, { direct: false, ears: () => ({ start: async () => '', hear() {}, stop() {}, ask: async (no, text) => { asked.push([no, text]); return {}; }, tell() {}, drop: (no) => gone.push(no), quiet: () => still }) }); return D.turn(true); }))")
        go = [*self.start(), soon, {"until": "window.still && D.on", "ms": 3000}, on("Open billing"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, off()]
        got = self.page(*go, on(), js("(still = 0, D.hear.live(' is what he said'))"), text("Open billing"), {"sleep": 300}, off(), text("is what he said"), {"until": "location.hash === '#/s/design'", "ms": 4000},
                        # and it stays when the whole asks for the same
                        *go, on(), js("(still = 0, D.hear.live(' please'))"), text("Open billing"), off(), text("please"), {"sleep": 700}, {"eval": "[location.hash, asked.length]"})
        self.assertTrue(all(g["until"] for g in got if "until" in g), got)
        self.assertEqual(got[-1]["eval"], ["#/s/billing", 0])

    def test_a_phrase_broken_off_waits_for_its_end_and_then_says_so(self):
        got = self.said(on("Open the card for"), off(1900), text("Open the card for."), {"sleep": 300}, TOP, ASKED, {"sleep": 200}, on("billing"), off(), text("Billing."), {"sleep": 200}, ASKED,
                        js("(D.stop(), asked.length = 0)"), on("Open the card for"), off(1900), text("Open the card for."), {"until": f"({LINE}).startsWith('You broke off')", "ms": 2500}, ASKED,
                        # the plate has asked for the rest: said now, it goes on with the words before it
                        js("(D.stop(), asked.length = 0)"), on("Open the card for"), off(1900), text("Open the card for."), {"until": f"({LINE}).includes('You broke off')", "ms": 2500}, on("maps"), off(), text("maps"), {"sleep": 200})
        self.assertEqual(got, [["listening", "Listening|"], [], ["Open the card for Billing."], [], ["Open the card for maps"]])

    def test_a_scroll_does_not_hurry_a_phrase_broken_off(self):
        got = self.said(on("Open the card for"), off(1900), text("Open the card for."), {"sleep": 200}, js("document.querySelector('#main').dispatchEvent(new WheelEvent('wheel', { bubbles: true }))"), {"sleep": 200}, TOP, on("billing"), off(), text("Billing."), {"sleep": 200})
        self.assertEqual(got, [["listening", "Listening|"], ["Open the card for Billing."]])

    def test_a_question_may_end_with_such_a_word(self):
        # and the page has its answer: the line of the session is in the snapshot
        self.assertEqual(self.said(on("What is maps waiting for"), off(1900), text("What is maps waiting for?"), {"sleep": 200}, TOP), [["answer", "maps has said nothing yet|"], []])

    def test_no_after_a_pause_calls_the_first_half_off(self):
        got = self.said(on("Sort out why the build fell"), off(700), on(" no"), text("Sort out why the build fell"), off(), text("No."), {"sleep": 300}, ASKED,
                        on("Tell maps to stop"), off(700), on(" No, open billing"), text("Tell maps to stop"), off(), text("No, open billing."), {"sleep": 200})
        self.assertEqual(got, [[], ["No, open billing."]])   # what comes after the "no" is a request

    def test_a_stop_after_a_pause_stops_and_nothing_of_it_is_done(self):
        got = self.said(on("Sort out why the build fell"), off(700), on(" stop"), {"sleep": 100}, TOP, text("Sort out why the build fell"), off(), text("Stop."), {"sleep": 400})
        self.assertEqual(got, [["answer", "Stopped|"], []])

    def test_a_command_after_a_pause_does_not_lose_the_request_before_it(self):
        half = [on("Sort out why the build fell"), off(700)]
        got = self.said(*half, on(" send it"), text("Sort out why the build fell"), off(), text("Send it."), {"sleep": 200}, ASKED, js("(D.stop(), asked.length = 0)"), {"sleep": 1600},
                        # the model has the request already: the first word of "go on" does not take it away
                        on("Sort out why the tests fell"), off(700), text("Sort out why the tests fell"), on("go"), js("D.hear.live(' on')"), off(), text("Go on."), {"sleep": 200}, {"eval": "[asked.length, gone.includes(asked.at(-1)[0])]"})
        self.assertEqual(got[:2], [["Sort out why the build fell"], [1, False]])

    def test_a_word_that_only_begins_like_no_goes_on_with_the_request(self):
        got = self.said(on("Sort out why there are"), off(700), on(" no new cards"), text("Sort out why there are"), off(), text("no new cards"), {"sleep": 200})
        self.assertEqual(got, [["Sort out why there are no new cards"]])

    def test_a_bare_no_takes_back_what_the_first_half_has_done(self):
        got = self.page(*self.start(), on("Open billing"), off(700), text("Open billing"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, {"sleep": 400}, on("no"), off(), text("No."), {"until": "location.hash === '#/s/design'", "ms": 4000}, TOP)
        self.assertTrue(got[-2]["until"])
        self.assertEqual(got[-1]["eval"], ["answer", "Everything is back|"])

    def test_a_stop_in_the_same_sound_as_the_phrase_before_it(self):
        # music keeps the voice from "ending": the stop is found in the live words all the same
        got = self.page(*self.start(), on("Open billing"), text("Open billing"), {"until": "location.hash === '#/s/billing'", "ms": 4000}, js("D.runner.start([{ id: 'open', name: 'maps', run: () => new Promise(() => {}), check: () => true }])"),
                        js("D.hear.live(' stop')"), {"eval": "[D.runner.state().mode]"})
        self.assertEqual(got[-1]["eval"], ["stopped"])

    def test_the_end_without_a_text_is_put_to_the_words_before_it(self):
        # the first half had no live words at all
        got = self.said(on(), off(700), on("the refunds for November and December"), text("Tell billing to check"), off(), {"until": "asked.length === 1", "ms": 6000})
        self.assertEqual(got, [["Tell billing to check the refunds for November and December"]])

    def test_a_cough_in_the_middle_of_the_end_loses_no_word_of_it(self):
        got = self.said(on("Tell billing to check"), off(700), on(" the refunds"), text("Tell billing to check"), off(700), on(), off(), {"until": "asked.length === 1", "ms": 7000})
        self.assertEqual(got, [["Tell billing to check the refunds"]])

    def test_a_late_text_of_an_earlier_phrase_makes_no_stop_of_the_words_of_now(self):
        got = self.page(*self.start(), on("Open DMG two"), off(4000), on("Tell maps to"), text("Sort out dmg2"), js("D.hear.live(' stop')"), {"eval": "[asked.length]"}, off(), text("Tell maps to stop"), {"sleep": 200}, ASKED)
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[1], ["Sort out dmg2", "Tell maps to stop"]])

    def test_a_cough_takes_nothing_from_the_phrase_before_it(self):
        got = self.said(on("Sort out why the build fell"), off(700), {"sleep": 300}, on(), {"sleep": 300}, off(), text("Sort out why the build fell"), {"sleep": 5000}, ASKED)
        self.assertEqual(got, [["Sort out why the build fell"]] * 2)

    def test_the_end_whose_text_never_comes_is_taken_from_the_live_words_once(self):
        got = self.said(on("Sort out why"), off(700), on(" the build fell"), text("Sort out why"), off(), {"until": "asked.length === 1", "ms": 6000}, ASKED, text("the build fell"), {"sleep": 400})
        self.assertEqual(got, [["Sort out why the build fell"]] * 2)

    def test_while_the_person_speaks_the_plate_listens_and_the_rest_stands_as_it_was(self):
        says = {"eval": f"[document.querySelector('.dive-state').textContent, {LINE}]"}
        got = self.page(*self.start(), js("D.say({ line: 'The north is cut', stay: true })"), on("and"), {"sleep": 100}, says, off(), js("D.stop()"),
                        # a question keeps its names to press, a plan its stop
                        js("D.ask('For whom?', 'Say a name or press it: ' + D.named('billing'), null, (n) => { window.picked = n; })"), on("well"), {"sleep": 100}, says, {"mclick": ".dive-more .dive-name"}, {"eval": "[window.picked]"}, off(), text(""),
                        js("D.runner.start([{ id: 'open', name: 'maps', run: () => new Promise(() => {}), check: () => true }])"), {"sleep": 100}, says,
                        # a knock on the table is not the voice: the plate says what it said
                        on(), {"sleep": 400}, says, js("D.hear.live('well')"), {"sleep": 100}, says, {"mclick": ".dive-state"}, {"eval": "[D.runner.state().mode]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)],
                         [["Listening", "The north is cut|"], ["Listening", "For whom?|Say a name or press it: billing"], ["billing"], ["Opening maps", "Opening maps|"], ["Opening maps", "Opening maps|"], ["Listening", "Listening|"], ["stopped"]])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits the page's, and those run in their own modules."""
    return unittest.TestSuite(Joined(n) for n in Joined.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
