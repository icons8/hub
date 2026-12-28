"""The answer «option — words»: a question card's field goes with the picked option (cards.js answerOf). What the core's
readers make of it: the option is pressed (`picked`), and the answer is the owner's own words, not the bare label."""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))

from core import busstate, owner  # noqa: E402

QUESTION = "Which way?"
OPTIONS = [{"label": "North — the long way", "description": "Over the pass"},
           {"label": "South", "description": "Along the coast"}]
ASK = {"input": {"questions": [{"question": QUESTION, "multiSelect": False, "options": OPTIONS}]}}
FILES = "\n\nAttached files:\n- /home/x/uploads/plan.png"


class PickWithWords(unittest.TestCase):
    def test_a_pick_with_words_is_the_owners_own_words_and_a_bare_label_is_not(self):
        for label in ("South", "North — the long way"):   # a label with a dash of its own is still that option
            self.assertFalse(owner.own_words(ASK, {QUESTION: label}), label)
            self.assertFalse(owner.own_words(ASK, {QUESTION: label + FILES}), label)
            self.assertTrue(owner.own_words(ASK, {QUESTION: label + " — but slowly"}), label)

    def test_the_picked_option_keeps_its_description_beside_the_words(self):
        # chosen by index, not by reading the answer's text back: the words and a dash in a label change nothing
        self.assertEqual(owner.chosen_notes(ASK, {QUESTION: [0]}), ["Over the pass"])
        self.assertEqual(owner.chosen_notes(ASK, {QUESTION: [1]}), ["Along the coast"])

    def test_words_beside_a_label_are_no_press_of_a_card_the_core_acts_on(self):
        labels = ("Send", "Don't send", "North — the long way")
        for bare in ("Send", "North — the long way", "Send" + FILES):
            self.assertTrue(busstate._pressed(bare, labels), bare)
        for worded in ("Send — but cut the second line", "North — the long way — but slowly"):
            self.assertFalse(busstate._pressed(worded, labels), worded)


if __name__ == "__main__":
    unittest.main()
