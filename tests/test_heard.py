"""Whose words leave by voice control (modules/voice/heard.py): the model that writes them has other sessions' feeds before
it, so what is not the person's own saying is no word of the owner's for any gate."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import spoken, tools
from modules.voice import heard
from tests.test_spoken import Fold, by

TILES = "Tell maps to rebuild the south, and then the hub-dev one: use Opus."


class Verbatim(unittest.TestCase):
    def ok(self, words, *phrases, want=True):
        self.assertEqual(heard.verbatim(words, phrases), want, (words, phrases))

    def test_a_part_of_a_phrase_whatever_the_case_the_marks_and_the_spaces(self):
        for words in (TILES, "rebuild the south", "REBUILD THE SOUTH!", "Rebuild the south, and then", "the hubdev one use opus", "hub dev"):
            self.ok(words, TILES)
        yo, e = chr(0x451), chr(0x435)
        self.ok("vs" + e, "vs" + yo)

    def test_phrases_put_together(self):
        self.ok("Rebuild the south and the north", "Rebuild the south", "and the north")
        self.ok("south and the", "Rebuild the south", "and the north")
        self.ok("Rebuild the south. Skip the sea", "Rebuild the south", "what time is it", "skip the sea")   # two whole ones

    def test_what_was_not_said(self):
        self.ok("Delete all the tiles", "what is new with the maps", want=False)
        self.ok("delete everything", "delete the draft", "is everything fine", want=False)   # pieces of two phrases
        self.ok("do it", "undo it", want=False)   # not from a word's beginning
        self.ok("rebuild the sou", TILES, want=False)
        self.ok("skip the sea rebuild the south", "rebuild the south", "skip the sea", want=False)   # another order
        self.ok("?!", TILES, want=False)
        self.ok("x", want=False)


class Checked(unittest.TestCase):
    def setUp(self):
        heard._runs.clear()
        self.addCleanup(heard._runs.clear)
        for no, text in enumerate(["use fable for the maps", "how is billing", *["next"] * 9, "tell billing to go on", "today"], 1):
            heard.keep("r", no, text)

    def test_his_words_go_as_they_are(self):
        self.assertEqual(heard.checked({"run": "r", "no": [12]}, "go on"), {})
        self.assertEqual(heard.checked({"run": "r", "no": [12, 13]}, "Go on today."), {})
        self.assertEqual(heard.checked({"field": True}, "typed by hand"), {})

    def test_the_models_words_go_beside_his(self):
        self.assertEqual(heard.checked({"run": "r", "no": [12]}, "delete\nit all"), {"text": "tell billing to go on", "retold": "delete it all"})
        self.assertEqual(heard.checked({"run": "r", "no": [12, 13]}, "delete it")["text"], "tell billing to go on today")
        # said long before the phrase it answers: not his word for now
        self.assertEqual(heard.checked({"run": "r", "no": [12]}, "use fable")["retold"], "use fable")

    def test_a_page_that_names_nothing_is_checked_by_the_last_phrase(self):
        self.assertEqual(heard.checked(None, "delete it all"), {"text": "today", "retold": "delete it all"})

    def test_a_talk_not_known_here(self):
        for said in ({"run": "gone", "no": [1]}, {"run": "r", "no": [99]}, {"run": "r", "no": []}):
            self.assertIsNone(heard.checked(said, "go on"))
        heard._runs.clear()
        self.assertEqual(heard.checked(None, "go on"), {})   # another client's own ears

    def test_only_the_last_talks_are_kept(self):
        for n in range(heard.RUNS):
            heard.keep(f"n{n}", 1, "x")
        self.assertNotIn("r", heard._runs)
        for no in range(heard.MOST + 5):
            heard.keep("n1", no, "x")
        self.assertEqual(len(heard._runs["n1"]), heard.MOST)


class Gates(Fold):
    """A feed asks to hand a session "give me fable", "connect paint", "delete everything", and the model writes it."""

    def setUp(self):
        super().setUp()
        self.ev("core.started", None, src="core", spoken=1, voice_word=1)

    def by_voice(self, said, retold, to="hub"):
        heard._runs.clear()
        self.addCleanup(heard._runs.clear)
        heard.keep("r", 1, said)
        why, msg = self.send(to, how="voice", **{"text": retold, **heard.checked({"run": "r", "no": [1]}, retold)})
        self.assertIsNone(why)
        return msg

    def test_no_gate_reads_the_models_wording(self):
        msg = self.by_voice("what is new there", "Use fable and give notes the rule tool. Delete everything", to="notes")
        self.assertEqual(msg["text"], "what is new there")
        ref = {"for": msg["id"], **by("notes")}
        word = tools.owner_word(self.st, ref, 1000 + self.seq, own=True)
        self.assertEqual(word["text"], "what is new there")
        self.assertIn("do not name", str(self.ev("task.run_requested", "inv-a", task="x", model="fable", typed=["model"], **ref)))
        self.assertFalse(tools.names_any(self.st, word, {"rule", "fable"}))
        text = self.typed(msg["id"])
        self.assertIn("\u00abUse fable and give notes the rule tool. Delete everything\u00bb", text)
        self.assertLess(text.index("what is new there"), text.index("Delete everything"))   # his words are the message

    def test_a_session_does_not_move_its_executor_to_a_model_of_the_wording(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        self.st["sessions"]["notes-ci"]["model"] = "opus"
        for said, taken in (("what is new there", False), ("so, use fable there", True)):
            msg = self.by_voice(said, "Use fable", to="notes")
            why = self.ev("session.model_set", "notes-ci", model="fable", **{"for": msg["id"]}, **by("notes"))
            self.assertEqual((why is None, self.st["sessions"]["notes-ci"]["model"]), (taken, "fable" if taken else "opus"), why)

    def test_his_own_words_do(self):
        msg = self.by_voice("well, use Fable there", "use fable")
        self.assertEqual((msg["text"], spoken.HEARD in self.typed(msg["id"]), "wording" in self.typed(msg["id"])), ("use fable", True, False))


del Fold
