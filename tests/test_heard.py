"""Whose words leave by voice control (modules/voice/heard.py): the model that writes them has other sessions' feeds before
it, so what is not the person's own saying goes beside it (what the core makes of it: tests/test_spoken_words.py)."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from modules.voice import heard


class Checked(unittest.TestCase):
    def setUp(self):
        heard._runs.clear()
        self.addCleanup(heard._runs.clear)

    def talk(self, *phrases):
        heard._runs.clear()
        for no, text in enumerate(phrases, 1):
            heard.keep("r", no, text)

    def check(self, words, *no):
        return heard.checked({"run": "r", "no": list(no)}, words)

    def test_the_whole_phrase_goes_as_it_is_whatever_the_case_the_marks_and_the_spaces(self):
        self.talk("Tell the hub-dev one: use Opus.", "And today")
        for words in ("Tell the hub-dev one: use Opus.", "tell the HUB DEV one, use opus", "tell the hubdev one use opus"):
            self.assertEqual(self.check(words, 1), {}, words)
        self.assertEqual(self.check("Tell the hubdev one: use Opus. And today", 1, 2), {})   # one that broke off, or two put together
        self.talk("vs" + chr(0x451))
        self.assertEqual(self.check("Vs" + chr(0x435), 1), {})

    def test_a_number_is_the_same_only_with_its_marks(self):
        for said, words in (("pay the vendor 1.5 thousand", "pay the vendor 15 thousand"), ("set it to -5", "set it to 5"), ("take 10-20", "take 1020"),
                            ("cut it by 5%", "cut it by 5"), ("at 3:30", "at 330"), ("rooms 1 5", "rooms 15"), ("pay $5", "pay 5"), ("rooms 5, 10", "rooms 510"), ("take 10 - 20", "take 1020"),
                            ("take .5", "take 5"), ("add - 5", "add 5"), ("pay 1,500", "pay 1.500")):
            for a, b in ((said, words), (words, said)):
                self.talk(a)
                self.assertEqual(self.check(b, 1), {"text": a, "retold": b})
        for said, words in (("done. 5 more", "done, 5 more"), ("opus-5, now", "opus 5 now"), ("set it to -5", "set it to " + chr(0x2212) + "5."), ("on the 5.", "on the 5")):
            self.talk(said)
            self.assertEqual(self.check(words, 1), {}, said)

    def test_what_the_model_wrote_goes_beside_the_phrases_it_is_made_of(self):
        self.talk("how are the maps", "Do not delete the tiles", "tell billing to go on")
        for words, no in (("Go on, and keep the tiles.", (1, 2, 3)), ("delete the tiles", (2,)), ("delete the tiles", (2, 3))):
            his = "\n".join(("how are the maps", "Do not delete the tiles", "tell billing to go on")[n - 1] for n in no)
            self.assertEqual(self.check(words, *no), {"text": his, "retold": words})

    def test_a_phrase_said_in_pieces_is_not_its_last_piece(self):
        self.talk("do not", "delete the old tiles")
        self.assertEqual(self.check("Do not delete the old tiles.", 1, 2), {})
        self.assertEqual(self.check("delete the old tiles", 1, 2), {"text": "do not\ndelete the old tiles", "retold": "delete the old tiles"})

    def test_only_the_newest_phrases_are_his_word_for_now(self):
        self.talk(*(f"phrase {n}" for n in range(heard.NAMED + 5)))
        got = self.check("do it", *range(1, heard.NAMED + 6))["text"].splitlines()
        self.assertEqual((len(got), got[0]), (heard.NAMED, "phrase 5"))

    def test_the_field_and_another_clients_words_are_left_alone(self):
        self.talk("how is billing")
        for said in ({"field": True}, None, "x"):
            self.assertEqual(heard.checked(said, "Rebuild the south"), {})

    def test_a_talk_not_known_here(self):
        self.talk("go on")
        for said in ({"run": "gone", "no": [1]}, {"run": "r", "no": [99]}, {"run": "r", "no": []}, {"run": "r"}, {}):
            self.assertIsNone(heard.checked(said, "go on"))

    def test_only_the_last_talks_are_kept(self):
        self.talk("x")
        heard.keep("r", 1, "y")
        self.assertEqual(heard._runs["r"], [(1, "y")])   # asked again under its number: one phrase
        for n in range(heard.RUNS):
            heard.keep(f"n{n}", 1, "x")
        self.assertNotIn("r", heard._runs)
        for no in range(heard.MOST + 5):
            heard.keep("n1", no, "x")
        self.assertEqual(len(heard._runs["n1"]), heard.MOST)


if __name__ == "__main__":
    unittest.main()
