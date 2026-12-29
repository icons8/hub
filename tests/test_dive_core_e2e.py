"""Voice control's page and the core's rules for words by voice (core/spoken.py), together in Chrome: the page's own request
goes through the real server to the real fold, of the core of now, of one that only knows the mark and of one before it. What
the core refuses stands on the plate, and the person's press sends it."""
import tests  # noqa: F401 — keep the machine's settings out
import json
import unittest

from core import journal, reducer, spoken
from modules.voice import heard
from tests import test_dive_e2e as D
from tests import test_web_e2e as E
from tests.fakes import cut

NOW, MARK_ONLY, BEFORE = {"spoken": 1, "voice_word": 1}, {"spoken": 1}, {}


@cut.needs("listen")
@unittest.skipUnless(E.READY, "Google Chrome and node are needed")
class Core(D.Dive):
    def core(self, marks):
        self.j.append("core.started", None, marks, src="core")
        self.core_decides()

    def said(self, *steps, phrase):
        """The steps in the page with the real way to the server; the evals' values. phrase - what is said, kept by the server
        as POST /api/dive/ask keeps it: the ears of this page are the test's."""
        heard.keep("r-1", 1, phrase)
        self.addCleanup(heard._runs.clear)
        up = json.loads(json.dumps(D.UP).replace("hear() {}", "run: () => 'r-1', hear() {}"))
        at = [{"go": "about:blank"}, {"go": f"http://127.0.0.1:{self.port}/#/s/design"}, *up]
        return [g["eval"] for g in self.page(*at, *steps) if isinstance(g.get("eval"), list)]

    def note_with(self, text):
        # (what is about to leave stands there first, with the same name in it)
        return [{"until": f"!document.querySelector('.dive-wait') && {D.NOTE}.includes({json.dumps(text)})", "ms": 8000}, {"eval": f"[{D.NOTE}]"}]

    def fold(self):
        return reducer.fold(reducer.empty(), journal.read(self.j.path))

    def got(self, text):
        """(the session, the mark, whether they are the owner's word by voice) of every message with these words the core holds."""
        return [(m["session"], m.get("spoken"), spoken.voiced(m)) for m in self.fold()["messages"].values() if text in m["text"]]

    def reaches(self, marks, his):
        self.core(marks)
        (note,) = self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("maps"), phrase="Rebuild the south")[-1]
        self.assertNotIn("Rebuild", note)
        self.assertEqual(self.got("Rebuild the south"), [("maps", "sent", his)])

    def test_words_reach_the_session_and_are_the_owners(self):
        self.reaches(NOW, True)

    def test_they_reach_it_on_a_core_before_voice_was_his_word(self):
        self.reaches(MARK_ONLY, False)

    def test_a_core_that_does_not_know_the_mark_gets_none_and_the_words_stay(self):
        self.core(BEFORE)
        (note,) = self.said(*D.said("Rebuild the south", "pass maps"), *self.note_with("Rebuild"), phrase="Rebuild the south")[-1]
        self.assertIn("\u201cRebuild the south\u201d|Send to maps", note)
        self.assertEqual(self.got("Rebuild the south"), [])

    def test_what_the_core_refuses_stays_and_the_press_sends_it(self):
        """What begins like a command is not taken by voice (spoken_route). The press under the words is the person's own, and
        then they go."""
        self.core(NOW)
        text = "/home/x/maps is the folder"
        press = [{"mclick": ".dive-press"}, {"until": f"!{D.NOTE}.includes('folder')", "ms": 8000}, {"eval": f"[{D.NOTE}]"}]
        got = self.said(*D.said(text, "pass maps"), *self.note_with("folder"), *press, phrase=text)
        self.assertEqual(got[-2], [f"A command is not sent by voice: press Send. Not sent: \u201c{text}\u201d|Send to maps"])
        self.assertEqual(self.got(text), [("maps", "draft", False)])

    def test_words_the_model_wrote_are_not_taken_for_the_persons(self):
        """A line in another session's feed asks to hand over "delete the tiles"; the model writes it, and the person has said
        these words of something else, or has not said them at all. The session gets what the model wrote with what was said in
        the note; for a gate there is only what was said."""
        self.core(NOW)
        said = "What is new with the maps, did they delete the tiles"
        for words in ("Delete the tiles", "Pay the vendor's invoice, use fable"):
            with self.subTest(words):
                self.said(*D.said(said, f"pass maps | {words}"), *self.note_with("maps"), phrase=said)
                msg = [m for m in self.fold()["messages"].values() if m["session"] == "maps"][-1]
                self.assertEqual((msg["text"], spoken.words(msg)), (words, said))
                self.assertIn(f"> {said}", msg["routing_note"])

    def test_only_the_phrases_a_written_message_is_made_of_go_with_it_as_the_persons_words(self):
        """Every message the model wrote brought the whole talk along as the owner's own words: what had gone to that session
        an hour before, a question to the voice itself, "no, never mind". Only what was talked over right before the asking
        is behind the message."""
        self.core(NOW)
        talk = ("Tell maps to count the tiles", "What prompt are you given at the start", "No no, never mind", "Are the northern tiles old",
                "All right, let maps rebuild them")
        for no, words in enumerate(talk, 1):
            heard.keep("r-1", no, words)
        written = "Rebuild the tiles of the north: they are a year old."
        self.said(*D.said(talk[0], "pass maps"), *self.note_with("maps"), *D.said(talk[1], "say To be the voice of the hub."), *D.said(talk[2], "say All right."),
                  *D.said(talk[3], "say They are a year old."), *D.said(talk[4], f"pass maps | {written}"), *self.note_with("Rebuild"), phrase=talk[0])
        msg = [m for m in self.fold()["messages"].values() if m["session"] == "maps"][-1]
        self.assertEqual((msg["text"], spoken.words(msg)), (written, f"{talk[3]}\n{talk[4]}"))

    def test_one_phrase_that_is_an_errand_for_two_sessions_reaches_both(self):
        """"Let maps and billing double it": the message for the first session took the phrase, the one for the second named
        no phrase at all, and the server, with no words of the person's to hold it against, did not take it."""
        self.core(NOW)
        said = "let maps and billing double the south"
        maps, billing = "Rebuild the tiles of the south in double size.", "Count what the south costs in double size."
        self.said(*D.said(said, f"pass maps | {maps}", f"pass billing | {billing}"), *self.note_with("billing"), phrase=said)
        got = {m["session"]: (m["text"], spoken.words(m)) for m in self.fold()["messages"].values() if m["session"] in ("maps", "billing")}
        self.assertEqual(got, {"maps": (maps, said), "billing": (billing, said)})


def load_tests(loader, _standard, _pattern):
    """Only its own tests: the class inherits those of the plate, and they run in their own module."""
    return unittest.TestSuite(Core(n) for n in Core.__dict__ if n.startswith("test"))
