"""A card taken off without an answer has its own row in the session's timeline.

The timeline had a row for a card asked (ask) and for a card answered (answer), but none for a card withdrawn (by the
session that asked, the hub or the owner) or dismissed (the owner's x). A client reading the timeline had to guess that
a card was gone from "not pending any more and no answer row", which also matches a card it has not loaded the answer
of yet. Both events now give a "gone" row: the card's request_id and id, how it went, the words it went with, by whom."""
import tests  # noqa: F401 — keep the machine's settings out
import unittest

from core import views

OWNER = {"channel": "web", "owner": True}
ASK = {"questions": [{"question": "Which one?", "options": [{"label": "A"}, {"label": "B"}]}]}


def feed(tail):
    raw = [("session.requested", {"session_id": "s", "cwd": "/w", **OWNER}),
           ("session.started", {"session_id": "s"}),
           ("turn.started", {"marker": None}),
           ("permission.requested", {"request_id": "r1", "tool": "AskUserQuestion", "input": ASK, "interactive": True}),
           *tail]
    r = views.Reader()
    for seq, (type, data) in enumerate(raw, 1):
        r.feed({"seq": seq, "ts": 100 + seq, "src": "web", "entity": "maps", "type": type, "data": data})
    return r.timelines["maps"], len(raw)


class CardGoneRow(unittest.TestCase):
    def gone(self, tail):
        line, last = feed(tail)
        rows = [i for i in line if i["kind"] == "gone"]
        self.assertEqual(len(rows), 1, line)
        self.assertEqual((rows[0]["seq"], rows[0]["ts"]), (last, 100 + last))
        return rows[0]

    def test_a_card_the_session_withdrew_has_a_gone_row_with_its_words(self):
        row = self.gone([("question.withdrawn", {"id": "q4", "why": "asked twice", "sender": "maps",
                                                 "channel": "session", "owner": False})])
        self.assertEqual({k: row.get(k) for k in ("request_id", "id", "how", "why", "by")},
                         {"request_id": "r1", "id": "q4", "how": "withdrawn", "why": "asked twice", "by": "maps"})
        self.assertEqual(row["text"], "Question q4 withdrawn by maps: asked twice")   # for a reader that does not know the kind

    def test_a_card_the_owner_withdrew_names_the_owner(self):
        row = self.gone([("question.withdrawn", {"id": "q4", **OWNER})])
        self.assertEqual((row["request_id"], row["how"], row["by"], row["why"]), ("r1", "withdrawn", "owner", None))
        self.assertEqual(row["text"], "The owner withdrew question q4")

    def test_a_dismissed_card_has_a_gone_row(self):
        row = self.gone([("question.dismissed", {"request_id": "r1", **OWNER})])
        self.assertEqual({k: row.get(k) for k in ("request_id", "id", "how", "why", "by")},
                         {"request_id": "r1", "id": "q4", "how": "dismissed", "why": None, "by": "owner"})
        self.assertEqual(row["text"], "The owner closed question q4 without answering")

    def test_only_a_card_taken_off_has_a_gone_row(self):
        # an answered card and a refused withdrawal (no such card) leave no gone row; the second card, dismissed, has one
        line, last = feed([("permission.answered", {"request_id": "r1", "behavior": "allow",
                                                    "answers": {"Which one?": "B"}, **OWNER}),
                           ("question.withdrawn", {"id": "q99", **OWNER}),
                           ("permission.requested", {"request_id": "r2", "tool": "AskUserQuestion", "input": ASK,
                                                     "interactive": True}),
                           ("question.dismissed", {"request_id": "r2", **OWNER})])
        self.assertEqual([(i["seq"], i["request_id"]) for i in line if i["kind"] == "gone"], [(last, "r2")])

    def test_a_card_of_the_core_has_neither_an_ask_row_nor_a_gone_row(self):
        # a secret asked for is a card the core puts up itself: the timeline never had its ask row, a gone row would end nothing
        for close in ("question.dismissed", "question.withdrawn"):
            with self.subTest(close=close):
                line, last = feed([("secret.asked", {"item": "gitlab-token", "why": "open a merge request", "sites": [],
                                                     "commands": True, "sender": "maps", "channel": "session", "owner": False}),
                                   (close, {"request_id": "secret:maps:5", "id": "q5", **OWNER})])
                self.assertEqual([i for i in line if i["kind"] == "gone"], [])
                self.assertEqual([i["request_id"] for i in line if i["kind"] == "ask"], ["r1"])


if __name__ == "__main__":
    unittest.main()
