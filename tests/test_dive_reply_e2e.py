"""A question card is answered by voice (spec d4704025, section 5): the model names the card and the option, the page gives it
as the person's own word, after the time it stands on the plate (tests/test_dive_hold_e2e.py; here a second and a half). On a hub that does not take such an answer
yet the card is opened and the person presses."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from tests import test_dive_e2e as D
from tests.fakes import cut

js, NOTE, said = D.js, D.NOTE, D.said
# no core runs here: what is given to a card is caught, `gives` answers
CARDS = js("""(window.given = [], window.gives = null, window.fetched2 = window.fetch, window.fetch = (u, o) => { if (String(u) !== '/api/answer') return fetched2(u, o);
  const b = JSON.parse(o.body); given.push([b.session, Object.values(b.answers), b.spoken, ...(b.said ? [b.said.no] : [])]); return Promise.resolve(gives?.(b) || new Response(JSON.stringify({ ok: true, seq: 7 }), { status: 202 })); })""")
VOICE = js("D.hub.snapshot().features.includes('message.voice') || D.hub.snapshot().features.push('message.voice')")   # a core that takes words said by voice for the owner's


@cut.needs("listen")
@unittest.skipUnless(D.E.READY, "Google Chrome and node are needed")
class Reply(D.Dive):
    def setUp(self):
        super().setUp()
        self.card("billing", "How shall the letter go?", ("Mail", "Site"))

    def at(self, name="design"):
        return json.loads(json.dumps(super().at(name)).replace("window.leaves ?? 200", "1500"))

    def card(self, name, question, options, **more):
        self.ev("turn.started", name, marker=None, prompt_head="x")
        self.ev("permission.requested", name, request_id=f"r-{name}", tool="AskUserQuestion",
                input={"questions": [{"question": question, "header": "Card", "options": [{"label": o, "description": ""} for o in options], **more}]})

    def begin(self, name="billing", voice=True):
        return [*self.at(name), {"until": "D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending?.length", "ms": 6000}, CARDS, *([VOICE] if voice else [])]

    def says(self, text, line, *steps, **how):
        got = self.page(*self.begin(**how), *said(text, line), *steps)
        return [g["eval"] for g in got if isinstance(g.get("eval"), list)]

    def test_an_option_or_their_own_words_go_as_their_answer(self):
        # an option is the card's own text; words of their own go with the numbers of the phrases they were said in
        for line, want, nos in (("answer billing 2", "Site", []), ("answer billing own", "By the courier, it is urgent", [[1]])):
            with self.subTest(line):
                got = self.says("By the courier, it is urgent", line, {"sleep": 600}, {"eval": f"[given.length, {D.SIGN}]"}, {"until": "given.length", "ms": 6000}, {"sleep": 400},
                                {"eval": f"[given, sent.length, {NOTE}]"}, *said("and", "ok"), {"eval": "[sees.did]"})
                self.assertEqual(got, [[0, "stop"], [[["billing", [want], "voice", *nos]], 0, f"Answered billing: \u201c{want}\u201d|"], [[f"answered the card of billing: {want}"]]])

    def test_words_typed_in_the_card_stay_with_the_card_and_the_same_line_twice_is_one_answer(self):
        # the card keeps what was typed in it by itself (and offers to move it to the message field): the voice does not put it
        # there a second time
        typed = js("(document.querySelector('.ask-card textarea').value = 'and keep the receipt', document.querySelector('.ask-card textarea').dispatchEvent(new Event('input', { bubbles: true })))")
        got = self.page(*self.begin(), {"until": "!!document.querySelector('.ask-card textarea')", "ms": 5000}, typed, *said("the second one", "answer billing 2", "answer billing 2"),
                        {"until": "given.length", "ms": 8000}, {"sleep": 2500}, {"eval": "[given, document.getElementById('msg').value]"})
        self.assertEqual(got[-1]["eval"], [[["billing", ["Site"], "voice"]], ""])

    def test_a_card_of_a_session_that_is_not_on_the_screen_is_opened_and_answered(self):
        got = self.says("for billing take the site", "answer billing 2", {"until": "given.length", "ms": 8000}, {"eval": "[given, location.hash]"}, name="maps")
        self.assertEqual(got, [[[["billing", ["Site"], "voice"]], "#/s/billing"]])

    def test_a_word_or_a_press_before_it_goes_gives_nothing_and_the_plate_says_what_goes(self):
        for stop in (js("(D.hear.speech(true), D.hear.speech(false), D.hear.final('no'))"), js("D.stop()"), {"mclick": ".dive-sign"}):
            with self.subTest(str(stop)):
                got = self.says("the second one", "answer billing 2", {"sleep": 500}, {"eval": f"[{NOTE}]"}, stop, {"sleep": 2300}, {"eval": "[given.length]"})
                self.assertEqual(got, [["Answer to billing: Site|"], [0]])   # to whom and what goes, in the words that go

    def test_a_sound_with_no_words_in_it_only_holds_the_answer(self):
        # a cough took it away for good, and it did not go on by itself
        got = self.says("the second one", "answer billing 2", {"sleep": 500}, js("D.hear.speech(true)"), {"sleep": 1800}, {"eval": "[given.length]"},
                        js("(D.hear.speech(false), D.hear.final(''))"), {"until": "given.length", "ms": 9000}, {"eval": "[given]"})   # the ears tell the text of every sound: none in this one
        self.assertEqual(got, [[0], [[["billing", ["Site"], "voice"]]]])

    def test_a_sound_that_was_not_made_out_stops_the_answer_and_the_plate_says_so(self):
        # "the first", then "no, the second" that the recognition failed on: it was told as a cough, and the first went. It
        # stands on the plate till a press or their word: nobody knows what they said
        for how, steps in (("while the answer counts down", [js("phrase('the first')"), js("line('answer billing 1')"), {"sleep": 400}, js("(D.hear.speech(true), D.hear.speech(false))"), {"sleep": 1000}, js("D.hear.missed()")]),
                           ("before the model answered", [js("phrase('the first')"), js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), js("line('answer billing 1', '', 1)")])):
            with self.subTest(how):
                got = self.page(*self.begin(), *steps, {"sleep": 2500}, {"eval": f"[given.length, {NOTE}]"}, *said("the second", "answer billing 2"), {"until": "given.length", "ms": 9000}, {"eval": "[given]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[0, "Answer to billing: Mail|I didn't make out the last words"], [[["billing", ["Site"], "voice"]]]])

    def test_a_voice_no_words_came_of_is_a_cough_the_answer_goes_and_the_plate_says_nothing_of_it(self):
        # it was taken for a "no" the recognition had lost: a cough a second after the request dropped it, with a "say it
        # again" (a sound with no words takes nothing away)
        got = self.page(*self.begin(), js("phrase('the first')"), js("line('answer billing 1')"), {"sleep": 400}, js("(D.hear.speech(true), D.hear.speech(false))"),
                        {"sleep": 1500}, {"eval": f"[given.length, {NOTE}]"}, js("D.hear.final('', true)"), {"until": "given.length", "ms": 4000}, {"sleep": 2000}, {"eval": "[given]"},
                        js("(D.hear.speech(true), D.hear.speech(false), D.hear.final('', true))"), {"sleep": 600}, {"eval": f"[{NOTE}.includes('make that out'), given.length]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)],
                         [[0, "Answer to billing: Mail|"], [[["billing", ["Mail"], "voice"]]], [False, 1]])

    def test_what_they_say_next_corrects_the_answer_before_it_goes(self):
        # "the first... no, the second": the first one went, because the answer did not wait for the end of their speech
        for how, before, text in (("they speak when the line comes", js("D.hear.speech(true)"), "(D.hear.speech(false), D.hear.final('no, the second'))"),
                                  ("the text has not come yet", js("(D.hear.speech(true), D.hear.speech(false))"), "D.hear.final('no, the second')")):
            with self.subTest(how):
                got = self.page(*self.begin(), js("phrase('the first')"), before, js("line('answer billing 1', '', 1)"), {"sleep": 600}, {"eval": "[given.length]"},
                                js(text), {"until": "asked.length === 2", "ms": 3000}, js("line('answer billing 2')"), {"until": "given.length", "ms": 9000}, {"sleep": 2000}, {"eval": "[given]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[0], [[["billing", ["Site"], "voice"]]]])

    def test_the_answer_waits_for_the_text_of_every_speech_begun_not_only_of_the_one_going_on(self):
        # "the first" - a short pause - "no, the second", and the text of the first comes when the second has been said already:
        # nobody was speaking then, the time to stop it ran out before the second text came, and the first one went
        got = self.page(*self.begin(), js("(D.hear.speech(true), D.hear.speech(false))"), {"sleep": 500},
                        js("(D.hear.speech(true), D.hear.speech(false))"), {"sleep": 100}, js("D.hear.final('the first')"),
                        {"until": "asked.length", "ms": 3000}, js("line('answer billing 1', '', 1)"), {"sleep": 2300}, {"eval": "[given.length]"},
                        js("D.hear.final('no, the second')"), {"until": "asked.length === 2", "ms": 3000}, js("line('answer billing 2')"), {"until": "given.length", "ms": 9000}, {"sleep": 2000}, {"eval": "[given]"})
        self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[0], [[["billing", ["Site"], "voice"]]]])

    def test_words_said_while_the_answer_is_on_its_way_take_it_back(self):
        # the answer was to go in a second and a half: the text of what they said next came before that
        got = self.page(*self.begin(), js("phrase('the first')"), js("line('answer billing 1')"),
                        {"until": f"{D.SIGN} === 'stop'", "ms": 6000}, js("phrase('not the first')"), {"sleep": 2500}, {"eval": "[given.length, asked.length]"})
        self.assertEqual(got[-1]["eval"], [0, 2])

    def test_an_answer_is_given_once_also_after_a_sound_with_no_words(self):
        for cough in ("", "D.hear.speech(true), D.hear.speech(false), D.hear.final(''), "):
            with self.subTest(cough=bool(cough)):
                got = self.page(*self.begin(), js(f"({cough}D.hear.speech(true), D.hear.speech(false), D.hear.final('the second one'))"), {"sleep": 800}, {"eval": "[asked.length]"},
                                js("asked.forEach(([no]) => line('answer billing 2', '', no))"), {"until": "given.length", "ms": 9000}, {"sleep": 2200}, {"eval": "[given]"})
                self.assertEqual([g["eval"] for g in got if isinstance(g.get("eval"), list)], [[1], [[["billing", ["Site"], "voice"]]]])

    def test_a_card_that_took_the_place_of_the_one_they_spoke_of_gets_no_answer(self):
        # the card has no number yet and is named by its session: "the first" said to the one before went into the new one
        other = "self"
        got = self.page(*self.begin(), js("phrase('the first')"), {"sleep": 200})
        self.ev("permission.answered", "billing", request_id="r-billing", answers={"How shall the letter go?": "Mail"}, channel="web", owner=True)
        self.ev("permission.requested", "billing", request_id="r-billing-2", tool="AskUserQuestion",
                input={"questions": [{"question": "Delete the old letters?", "header": "Card", "options": [{"label": "Delete", "description": ""}, {"label": "Keep", "description": ""}]}]})
        got = self.page({"until": "D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending?.[0]?.request_id === 'r-billing-2'", "ms": 6000}, D.js("0"), VOICE,
                        js("line('answer billing 1')"), {"sleep": 2500}, *said("and", "ok"), {"eval": "[given.length, sees.did]"})
        self.assertEqual(got[-1]["eval"], [0, ["the card of billing is open, the person presses the answer: the card has changed since they spoke: read them the new one"]])
        del other

    def test_a_phrase_asked_again_as_whole_answers_no_card_that_came_while_it_waited(self):
        # "the first" - the model waits for its end - the card changes in those seconds - asked again, the answer went into the new card
        self.page(*self.begin(), js("phrase('the first')"), js("line('...')"), {"sleep": 200})
        self.ev("permission.answered", "billing", request_id="r-billing", answers={"How shall the letter go?": "Mail"}, channel="web", owner=True)
        self.ev("permission.requested", "billing", request_id="r-billing-2", tool="AskUserQuestion",
                input={"questions": [{"question": "Delete the old letters?", "header": "Card", "options": [{"label": "Delete", "description": ""}, {"label": "Keep", "description": ""}]}]})
        got = self.page({"until": "D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending?.[0]?.request_id === 'r-billing-2'", "ms": 6000}, D.js("0"), VOICE,
                        {"until": "asked.length === 2", "ms": 6000}, js("line('answer billing 1')"), {"sleep": 2500}, *said("and", "ok"), {"eval": "[given.length, sees.did]"})
        self.assertEqual(got[-1]["eval"], [0, ["the card of billing is open, the person presses the answer: the card has changed since they spoke: read them the new one"]])

    def test_several_options_where_the_card_takes_them_and_none_that_it_has_not(self):
        self.card("maps", "Which parts?", ("North", "South", "East"), multiSelect=True)
        got = self.says("north and east", "answer maps 1,3", {"until": "given.length", "ms": 8000}, {"eval": "[given]"}, name="maps")
        self.assertEqual(got, [[[["maps", ["North, East"], "voice"]]]])
        got = self.says("the third", "answer billing 3", {"sleep": 2500}, *said("and", "ok"), {"eval": f"[given.length, sees.did, {NOTE}]"})
        self.assertEqual(got, [[0, ["the card of billing is open, the person presses the answer: the card has no such option, or takes only one of them"], "Only your own press can do this|"]])

    def test_a_card_of_several_questions_gets_an_answer_to_each(self):
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        self.ev("permission.requested", "maps", request_id="r-maps", tool="AskUserQuestion", input={"questions": [
            {"question": "Which part?", "header": "Part", "options": [{"label": "North", "description": ""}, {"label": "South", "description": ""}]},
            {"question": "How large?", "header": "Size", "options": [{"label": "Usual", "description": ""}, {"label": "Double", "description": ""}]},
            {"question": "Anything else?", "header": "More", "options": [{"label": "No", "description": ""}]}]})
        text = "the south, double, and keep the old tiles"
        got = self.says(text, "answer maps 2 ; 2 ; own", {"until": "given.length", "ms": 8000}, {"sleep": 400}, {"eval": f"[given, {NOTE}]"},
                        {"eval": "[sees.screen.filter((r) => /question \\d of 3/.test(r.join(''))).length]"}, name="maps")
        self.assertEqual(got, [[[["maps", ["South", "Double", text], "voice", [1]]], f"Answered maps: \u201cSouth; Double; {text}\u201d|"], [3]])
        # an answer to one of the three opens the card and tells the model why nothing went
        got = self.says("the south", "answer maps 2", {"sleep": 2500}, *said("and", "ok"), {"eval": "[given.length, sees.did]"}, name="maps")
        self.assertEqual(got, [[0, ["the card of maps is open, the person presses the answer: the card has 3 questions: an answer to each is needed, in their order"]]])

    def test_a_hub_that_does_not_take_it_yet_opens_the_card_for_their_press(self):
        got = self.says("for billing take the site", "answer billing 2", {"until": "location.hash === '#/s/billing'", "ms": 6000}, {"sleep": 2500}, *said("and", "ok"),
                        {"eval": f"[given.length, sees.did, {NOTE}]"}, name="maps", voice=False)
        self.assertEqual(got, [[0, ["the card of billing is open, the person presses the answer: this hub does not take an answer by voice yet"], "Opened billing. Only your own press can do this|"]])

    def test_a_card_closed_meanwhile_or_refused_by_the_hub_is_told(self):
        gone = js("D.hub.snapshot().sessions.find((s) => s.name === 'billing').pending = []")
        got = self.says("the second one", "answer billing 2", {"sleep": 400}, gone, {"sleep": 2500}, {"eval": "[given.length]"})
        self.assertEqual(got[-1], [0])
        refuse = js("gives = () => new Response(JSON.stringify({ error: 'closed' }), { status: 409 })")
        got = self.says("the second one", "answer billing 2", refuse, {"until": "given.length", "ms": 6000}, {"sleep": 500}, {"eval": f"[{NOTE}, given.length]"})
        self.assertEqual(got[-1], ["The answer did not go|", 1])


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Reply(n) for n in Reply.__dict__ if n.startswith("test"))


if __name__ == "__main__":
    unittest.main()
