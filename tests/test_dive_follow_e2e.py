"""The window follows the talk (the bundled plugin "dive", follow.js), in Chrome with the real server and the real fold: the
words went to a session - it is opened; it answered - its feed stands where the answer begins and the plate says its first
line; the person went elsewhere themselves, or types - only the plate tells; what it says on its way is no answer, and a
question it asks is shown as its card."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from modules.voice import heard
from tests import test_dive_core_e2e as C
from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.fakes import cut

HASH = "decodeURIComponent(location.hash)"
# how far under the top of the feed the last answer begins, and how far the feed is from its end
ANSWER = ("(() => { const f = document.querySelector('main .feed'), r = [...f.querySelectorAll('.row.out')].at(-1); "
          "return [Math.round(r.getBoundingClientRect().top - f.getBoundingClientRect().top), f.scrollHeight - f.scrollTop - f.clientHeight > 40]; })()")
LONG = "The south is rebuilt.\n\n" + "\n\n".join(f"Tile {i}: drawn anew, checked against the old one, in place." for i in range(60))
# words that lie in the fields of two sessions
DRAFTS = {"eval": "import('/static/js/state.js').then((m) => { window.fields = m.S.drafts; fields.maps = 'drop the old tiles'; fields.design = 'the picture is fine'; return 1; })"}
GONE = {"until": "fields.design === '' && !D.engaged()", "ms": 12000}   # the words of the field have gone: the core took them, and the field is empty
# the first message that leaves is a second and a half on its way
SLOW = D.js("window.quick = window.fetch, window.fetch = (u, o) => String(u).startsWith('/api/send') && o?.method === 'POST' && !window.once"
            " ? (window.once = 1, new Promise((r) => setTimeout(r, 1500)).then(() => quick(u, o))) : quick(u, o)")
# the mode with a part that gathers remarks about the screen when the test says so
LOAD = "(Promise.all(['send', 'follow'].map((f) => import(`/ext/dive/${f}.js`))).then(([s, f]) => { window.R = { ...s, ...f }; }), !!window.R)"
REMARKS = "[R.attachSend, R.attachWatch, () => ({ notes: () => !!window.gathering })]"


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Follow(C.Core):
    def said(self, *steps, phrase, parts=""):
        """As the core's tests say a phrase; parts - the parts of the mode the page is put together of, where not its own."""
        if not parts:
            return super().said(*steps, phrase=phrase)
        heard.keep("r-1", 1, phrase)
        self.addCleanup(heard._runs.clear)
        up = json.loads(json.dumps(D.UP).replace("hear() {}", "run: () => 'r-1', hear() {}").replace("swap: 0 }", f"swap: 0, parts: {parts} }}"))
        at = [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/design"}, {"until": LOAD, "ms": 8000}, *up]
        return [g["eval"] for g in self.page(*at, *steps) if isinstance(g.get("eval"), list)]

    def passed(self, words="Rebuild the south", to="maps", *before):
        """The phrase went to the session, by the real way; the page stays as it is for the steps that follow."""
        self.core(C.NOW)
        self.said(*before, *D.said(words, f"pass {to}"), *self.note_with(to), phrase=words)

    def turn(self, name, words, said=None, done=None):
        """The session's turn on these words of the person: what it says on its way, and its result."""
        msg = [m for m in self.fold()["messages"].values() if m["session"] == name and words in m["text"]][-1]
        self.ev("turn.started", name, marker=msg["id"])
        if said:
            self.ev("session.said", name, text=said)
        if done:
            self.ev("session.said", name, text=done)
            self.ev("turn.result", name, is_error=False, text=done)

    def then(self, *steps):
        return [g["eval"] for g in self.page(*steps) if isinstance(g.get("eval"), list)]

    def plate(self, text):
        return {"until": f"{D.NOTE}.includes({json.dumps(text)})", "ms": 8000}

    def test_passed_then_opened_then_answered_then_shown(self):
        """"Tell maps ..." said at another session: maps is opened, its feed at the words; its answer comes - the feed stands
        where the answer begins. The plate says nothing of it: the same line would stand over the answer and cover it."""
        self.passed()
        got = self.then({"until": f"{HASH} === '#/s/maps'", "ms": 5000},
                        {"until": "document.querySelector('main .feed')?.innerText.includes('Rebuild the south')", "ms": 5000},
                        {"eval": f"[{HASH}, document.querySelector('main .feed').scrollHeight - document.querySelector('main .feed').scrollTop - document.querySelector('main .feed').clientHeight < 40]"})
        self.assertEqual(got, [["#/s/maps", True]])
        self.turn("maps", "Rebuild the south", done=LONG)
        got = self.then({"until": f"(() => {{ const [top, far] = {ANSWER}; return top >= 0 && top <= 40 && far; }})()", "ms": 8000}, {"sleep": 800},
                        {"eval": f"[{D.NOTE}]"}, {"eval": ANSWER}, *D.said("and", "ok"), {"eval": "[sees.did.filter((x) => x.includes('answered'))]"})
        self.assertEqual(got[0], [""])
        top, far = got[1]
        self.assertTrue(0 <= top <= 40 and far, got[1])   # the beginning of a long answer is at the top of the window
        self.assertEqual(got[2], [["maps has answered what the person passed to it: it is on the screen now"]])   # the model knows of it

    def test_the_person_went_elsewhere_themselves_and_only_the_plate_tells(self):
        """After the words left they opened another session by their own hand: the answer does not take them from it. The plate
        names the session that answered, and a press on the name opens it."""
        self.passed()
        self.then({"until": f"{HASH} === '#/s/maps'", "ms": 5000}, D.js("location.hash = '#/s/billing'"), {"until": f"{HASH} === '#/s/billing'", "ms": 5000})
        self.turn("maps", "Rebuild the south", done="The south is rebuilt.")
        got = self.then(self.plate("maps answered"), {"sleep": 800}, {"eval": f"[{D.NOTE}, {HASH}]"},
                        {"mclick": ".dive-name"}, {"until": f"{HASH} === '#/s/maps'", "ms": 5000}, {"eval": f"[{HASH}]"},
                        *D.said("and", "ok"), {"eval": "[sees.did.filter((x) => x.includes('answered')).length, sees.did.some((x) => x.includes('was not opened'))]"})
        self.assertEqual(got, [["maps answered: The south is rebuilt.|", "#/s/billing"], ["#/s/maps"], [1, True]])

    def test_the_person_types_and_the_session_is_not_opened_over_their_hands(self):
        """A key a moment before the words left: the window stays. The answer is still waited for and told on the plate."""
        self.passed("Rebuild the south", "maps", {"mclick": "#main form.composer textarea"}, {"key": "a"})
        got = self.then({"sleep": 1200}, {"eval": f"[{HASH}]"})
        self.assertEqual(got, [["#/s/design"]])
        self.turn("maps", "Rebuild the south", done="The south is rebuilt.")
        got = self.then(self.plate("maps answered"), {"eval": f"[{HASH}]"})
        self.assertEqual(got, [["#/s/design"]])

    def test_what_it_says_on_its_way_is_no_answer_and_its_question_is_shown_as_the_card(self):
        self.passed()
        self.turn("maps", "Rebuild the south", said="Still at it: the tiles are being drawn.")
        got = self.then({"until": "document.querySelector('main .feed')?.innerText.includes('Still at it')", "ms": 5000}, {"sleep": 1500}, {"eval": f"[{D.NOTE}.includes('answered')]"},
                        D.js("location.hash = '#/s/billing'"), {"until": f"{HASH} === '#/s/billing'", "ms": 5000})
        self.assertEqual(got, [[False]])
        self.ev("permission.requested", "maps", request_id="r-maps", tool="AskUserQuestion",
                input={"questions": [{"question": "Which half of the south first?", "header": "Card", "options": [{"label": "East", "description": ""}, {"label": "West", "description": ""}]}]})
        got = self.then(self.plate("maps asks"), {"eval": f"[{D.NOTE}, {HASH}]"})
        self.assertEqual(got, [["maps asks: Which half of the south first?|", "#/s/billing"]])   # they went elsewhere: the plate tells

    def test_one_phrase_for_two_sessions_opens_the_last_and_each_answer_is_shown(self):
        self.core(C.NOW)
        said = "let maps and billing double the south"
        self.said(*D.said(said, "pass maps | Rebuild the tiles of the south in double size.", "pass billing | Count what the south costs in double size."),
                  *self.note_with("billing"), phrase=said)
        got = self.then({"until": f"{HASH} === '#/s/billing'", "ms": 5000}, {"eval": f"[{HASH}]"})
        self.assertEqual(got, [["#/s/billing"]])
        self.turn("maps", "Rebuild the tiles", done="The tiles are doubled.")
        got = self.then({"until": f"{HASH} === '#/s/maps'", "ms": 8000}, {"sleep": 600}, {"eval": f"[{D.NOTE}.includes('answered'), {HASH}]"})
        self.assertEqual(got, [[False, "#/s/maps"]])   # it is open at its answer: the plate has nothing to add

    def sent(self, text):
        return [m["session"] for m in self.fold()["messages"].values() if text in m["text"]]

    def test_the_window_stays_where_a_phrase_was_said_until_all_of_it_is_done(self):
        """"Tell maps to wait and send this", said at a session with words in its field: the window went to maps as soon as the
        words for it had left, and the "send" of the same phrase found another screen - the words of the field did not go.
        The rest of a phrase is done where it was said; the window goes after it."""
        self.core(C.NOW)
        said = "tell maps to wait and send this"
        self.said(DRAFTS, *D.said(said, "pass maps | Wait with the south.", "send"), GONE, phrase=said)
        self.assertEqual((self.sent("Wait with the south"), self.sent("the picture is fine"), self.sent("drop the old tiles")), (["maps"], ["design"], []))
        self.assertEqual(self.then({"sleep": 900}, {"eval": f"[{HASH}]"}), [["#/s/design"]])   # the last words went to the session on the screen

    def test_a_phrase_begun_while_the_words_were_on_their_way_is_done_on_the_screen_it_was_said_at(self):
        """The words for maps were still on their way when the person began to speak again; the window went to maps under their
        phrase, and its "send" took the old draft that lay in the field of maps."""
        self.core(C.NOW)
        got = self.said(DRAFTS, SLOW, *D.said("Rebuild the south", "pass maps"), {"sleep": 500}, D.js("D.hear.speech(true)"), {"sleep": 2200}, {"eval": f"[{HASH}]"},
                        D.js("(D.hear.speech(false), D.hear.final('send'))"), GONE, {"sleep": 900}, {"eval": f"[{HASH}]"}, phrase="Rebuild the south")
        self.assertEqual((got[0], got[-1]), (["#/s/design"], ["#/s/design"]))
        self.assertEqual((self.sent("Rebuild the south"), self.sent("the picture is fine"), self.sent("drop the old tiles")), (["maps"], ["design"], []))

    def test_the_result_of_the_turn_it_was_at_before_is_not_taken_for_the_answer(self):
        """The session was at work on earlier words of the person when the new ones came. That turn ended, and the turn on the
        new words began more than half a second later, as the hub does it: "maps answered" said the result of the earlier
        turn, and the real answer was never shown."""
        self.passed("Count the tiles")
        self.turn("maps", "Count the tiles", said="Counting.")
        self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("maps"), {"until": f"{HASH} === '#/s/maps'", "ms": 5000},
                  D.js("location.hash = '#/s/billing'"), {"until": f"{HASH} === '#/s/billing'", "ms": 5000}, phrase="Rebuild the south")
        self.ev("session.said", "maps", text="There are nine.")
        self.ev("turn.result", "maps", is_error=False, text="There are nine.")
        self.assertEqual(self.then({"sleep": 1500}, {"eval": f"[{D.NOTE}.includes('answered')]"}), [[False]])
        self.turn("maps", "Rebuild the south", said="At it.")
        self.assertEqual(self.then({"sleep": 900}, {"eval": f"[{D.NOTE}.includes('answered')]"}), [[False]])
        self.ev("session.said", "maps", text="The south is rebuilt.")
        self.ev("turn.result", "maps", is_error=False, text="The south is rebuilt.")
        self.assertEqual(self.then(self.plate("maps answered"), {"eval": f"[{D.NOTE}]"}), [["maps answered: The south is rebuilt.|"]])

    def test_the_news_of_an_answer_does_not_take_away_the_word_that_asks_to_say_it_again(self):
        self.passed()
        self.then({"until": f"{HASH} === '#/s/maps'", "ms": 5000}, D.js("location.hash = '#/s/billing'"), {"until": f"{HASH} === '#/s/billing'", "ms": 5000},
                  D.js("(D.hear.speech(true), D.hear.speech(false), D.hear.missed())"), self.plate("say it again"))
        self.turn("maps", "Rebuild the south", done="The south is rebuilt.")
        got = self.then({"sleep": 1500}, {"eval": f"[{D.NOTE}]"}, D.js("D.cloud.dismiss()"), self.plate("maps answered"), {"eval": f"[{D.NOTE}]"})
        self.assertEqual(got, [["I didn't make that out, say it again|"], ["maps answered: The south is rebuilt.|"]])   # ... and the news stands after it

    def test_a_new_word_of_the_plate_does_not_wait_for_the_cross_of_the_one_before(self):
        """Two sessions answered while the person was elsewhere: the second answer stood behind the first until its cross was
        pressed. The newest stands at once."""
        self.core(C.NOW)
        said = "let maps and billing double the south"
        self.said(*D.said(said, "pass maps | Rebuild the tiles of the south in double size.", "pass billing | Count what the south costs in double size."),
                  {"until": f"{HASH} === '#/s/billing'", "ms": 5000}, D.js("location.hash = '#/s/design'"), {"until": f"{HASH} === '#/s/design'", "ms": 5000}, phrase=said)
        self.turn("maps", "Rebuild the tiles", done="The tiles are doubled.")
        self.then(self.plate("maps answered"))
        self.turn("billing", "Count what the south costs", done="It costs twice as much.")
        self.assertEqual(self.then(self.plate("billing answered"), {"eval": f"[{D.NOTE}, {HASH}]"}), [["billing answered: It costs twice as much.|", "#/s/design"]])

    def test_the_word_of_a_question_goes_by_itself_once_the_question_is_answered(self):
        """"maps asks: ..." stood under the plate after the card had been answered, until its cross."""
        self.passed()
        self.turn("maps", "Rebuild the south", said="Looking at the south.")
        self.then({"until": f"{HASH} === '#/s/maps'", "ms": 5000}, D.js("location.hash = '#/s/billing'"), {"until": f"{HASH} === '#/s/billing'", "ms": 5000})
        self.ev("permission.requested", "maps", request_id="r-maps", tool="AskUserQuestion",
                input={"questions": [{"question": "Which half of the south first?", "header": "Card", "options": [{"label": "East", "description": ""}, {"label": "West", "description": ""}]}]})
        self.then(self.plate("maps asks"))
        self.ev("permission.answered", "maps", request_id="r-maps", answers={"Which half of the south first?": "East"}, channel="web", owner=True)
        self.assertEqual(self.then({"until": f"!{D.NOTE}.includes('asks')", "ms": 5000}, {"eval": f"[{D.NOTE}]"}), [[""]])

    def test_while_remarks_about_the_screen_are_being_said_an_answer_does_not_take_the_screen_away(self):
        self.core(C.NOW)
        said = "let maps and billing double the south"
        self.said(*D.said(said, "pass maps | Rebuild the tiles of the south in double size.", "pass billing | Count what the south costs in double size."),
                  {"until": f"{HASH} === '#/s/billing'", "ms": 5000}, D.js("window.gathering = true"), phrase=said, parts=REMARKS)
        self.turn("maps", "Rebuild the tiles", done="The tiles are doubled.")
        self.assertEqual(self.then(self.plate("maps answered"), {"sleep": 600}, {"eval": f"[{HASH}]"}), [["#/s/billing"]])

    def test_shots_of_the_plate_when_a_session_has_answered(self):
        """HUB_TEST_SHOTS=<folder>: the session that answered open at its answer (no word of the plate), and the plate that tells
        of an answer where the person had gone elsewhere."""
        if not D.SHOTS:
            self.skipTest("HUB_TEST_SHOTS is not set")
        import os
        self.passed()
        self.then({"until": f"{HASH} === '#/s/maps'", "ms": 5000})
        self.turn("maps", "Rebuild the south", done=LONG)
        self.then({"until": f"(() => {{ const [top] = {ANSWER}; return top >= 0 && top <= 40; }})()", "ms": 8000}, {"sleep": 600},
                  *({"shot": os.path.join(D.SHOTS, f"dive-follow-open-{look}-{width}.png"), "theme": look, "width": width, "height": 700}
                    for look in ("light", "dark") for width in (1300, 390)))
        self.passed("Count the south", "billing")
        self.then({"until": f"{HASH} === '#/s/billing'", "ms": 5000}, D.js("location.hash = '#/s/design'"), {"until": f"{HASH} === '#/s/design'", "ms": 5000})
        self.turn("billing", "Count the south", done="The south costs twice as much.\n\nDetails below.")
        self.then(self.plate("billing answered"), {"sleep": 600},
                  *({"shot": os.path.join(D.SHOTS, f"dive-follow-plate-{look}-{width}.png"), "theme": look, "width": width, "height": 700}
                    for look in ("light", "dark") for width in (1300, 390)))


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate and of the core's rules, and they run in their own modules."""
    return unittest.TestSuite(Follow(n) for n in Follow.__dict__ if n.startswith("test"))
