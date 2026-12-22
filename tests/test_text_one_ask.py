"""The owner's words to a session close a question only when it is the single open one; with two or more, none is
closed (the answer is a card option or a verbatim quote of its text)."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import owner, reducer

OWNER = {"channel": "web", "owner": True}


def q(text):
    return {"questions": [{"question": text, "options": [{"label": "Yes"}, {"label": "No"}]}]}


class Asks(unittest.TestCase):
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        self.ev("session.requested", "dev", cwd="/d", session_id="s-dev", **OWNER)
        self.ev("session.started", "dev")
        self.ev("turn.started", "dev", marker=None, prompt_head="x")

    def ev(self, type, entity=None, at=None, **data):
        self.seq += 1
        self.st, _acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": at or 1000 + self.seq, "type": type,
                                                       "entity": entity, "data": data})
        return why

    def ask(self, rid, text):
        self.ev("permission.requested", "dev", request_id=rid, tool="AskUserQuestion", interactive=True, input=q(text))

    def asks(self):
        return [a["request_id"] for a in self.st["sessions"]["dev"].get("asks") or []]


class TextAnswersOnlyTheOnlyAsk(Asks):
    def say(self, text):
        self.ev("message.received", None, to="dev", text=text, **OWNER)
        return self.st["messages"][f"m{self.seq}"]

    def test_one_open_ask_is_answered_by_words(self):
        self.ask("r1", "Roll out the first?")
        msg = self.say("yes, roll it out")
        self.assertTrue(msg.get("answers_question"))
        self.assertEqual(self.asks(), [])

    def test_two_open_asks_stay_open_after_words(self):
        self.ask("r1", "Roll out the first?")
        self.ask("r2", "Roll out the second?")
        msg = self.say("yes, roll it out")
        self.assertFalse(msg.get("answers_question"))
        self.assertEqual(self.asks(), ["r1", "r2"])

    def test_an_expired_ask_does_not_count_as_open(self):
        # a question older than a day is no longer open as a card (owner.ASK_TTL): the second stays the only one, and
        # the words answer it
        self.ask("r1", "Roll out the first?")
        self.ev("permission.requested", "dev", at=1000 + owner.ASK_TTL - 4 * 3600, request_id="r2", tool="AskUserQuestion", interactive=True,
                input=q("Roll out the second?"))
        second = self.st["sessions"]["dev"]["asks"][1]["id"]
        self.ev("message.received", None, at=1000 + owner.ASK_TTL + 2 * 3600, to="dev", text="yes, roll it out", **OWNER)
        self.assertEqual(self.st["messages"][f"m{self.seq}"].get("answers_question"), second)
        self.assertEqual(self.asks(), ["r1"])   # the stale one stays but is not open

    def test_two_open_asks_the_named_card_is_still_answered(self):
        # a verbatim quote of the question (owner.quoted_card) arrives as an event with `card`; the number of open ones
        # does not matter
        self.ask("r1", "Roll out the first?")
        self.ask("r2", "Roll out the second?")
        first = self.st["sessions"]["dev"]["asks"][0]["id"]
        self.ev("message.received", None, to="dev", text="Roll out the first? yes", card=first, **OWNER)
        self.assertEqual(self.asks(), ["r2"])


class WordsToAToDoItem(Asks):
    """/api/send {todo}: words to an item of the to-do list are about that item. They answer the card the item stands
    for, never another open card of the session."""

    def items(self, value):
        self.assertIsNone(self.ev("module.ready", None, module="tasks", version="1", points=[], channel="core"))
        self.assertIsNone(self.ev("mod.tasks.set", None, key="todo", value=value))

    def say_to(self, item, text="where do I find it?", **more):
        self.assertIsNone(self.ev("message.received", None, to="dev", text=text, todo=item, **more, **OWNER))
        return self.st["messages"][f"m{self.seq}"]

    def card(self, rid="r1", text="Roll out the first?"):
        self.ask(rid, text)
        return self.st["sessions"]["dev"]["asks"][-1]["id"]

    def test_words_to_an_unrelated_item_leave_the_only_card_open(self):
        self.card()
        self.items([{"id": "t:7", "session": "dev", "card": None}])
        msg = self.say_to("t:7")
        self.assertEqual(self.asks(), ["r1"])
        self.assertFalse(msg.get("answers_question"))
        self.assertFalse(msg.get("worded"))   # nor are they "his words on that card": the turn may put up a new one
        self.assertEqual(msg["session"], "dev")
        self.assertNotEqual(msg["state"], "failed")
        self.assertIn("where do I find it?", msg["text"])

    def test_an_item_nobody_published_is_unrelated_too(self):
        self.card()
        self.assertFalse(self.say_to("t:7").get("answers_question"))
        self.assertEqual(self.asks(), ["r1"])

    def test_words_to_an_item_linked_to_the_card_answer_it(self):
        for link in ({"linked": ["CARD", "p3"]}, {"card": "CARD"}, {"request_id": "r1"}):
            with self.subTest(link=link):
                self.setUp()
                qid = self.card()
                self.card("r2", "Roll out the second?")
                self.items([{"id": "t:7", **{k: [qid if x == "CARD" else x for x in v] if isinstance(v, list)
                                             else qid if v == "CARD" else v for k, v in link.items()}}])
                self.assertEqual(self.say_to("t:7", "yes").get("answers_question"), qid)
                self.assertEqual(self.asks(), ["r2"])

    def test_words_to_the_cards_own_item_answer_it(self):
        for own in (lambda qid: qid, lambda qid: "q:dev:r1"):
            with self.subTest(item=own("qN")):
                self.setUp()
                qid = self.card()
                self.assertEqual(self.say_to(own(qid), "yes").get("answers_question"), qid)
                self.assertEqual(self.asks(), [])

    def test_a_card_named_in_the_message_wins_over_the_item(self):
        qid = self.card()
        self.assertEqual(self.say_to("t:7", "yes", card=qid).get("answers_question"), qid)

    def test_words_to_the_item_of_a_closed_card_answer_no_other_one(self):
        self.card()
        self.assertFalse(self.say_to("q999", "yes").get("answers_question"))
        self.assertEqual(self.asks(), ["r1"])

    def test_two_open_cards_linked_to_one_item_both_stay(self):
        cards = [self.card(), self.card("r2", "Roll out the second?")]
        self.items([{"id": "t:7", "linked": cards}])
        self.assertFalse(self.say_to("t:7", "yes").get("answers_question"))
        self.assertEqual(self.asks(), ["r1", "r2"])

    def test_a_form_holding_the_turn_is_answered_only_by_words_to_its_item(self):
        form = {"request_id": "f1", "tool": "AskUserQuestion", "interactive": False, "input": q("Which color?")}
        self.ev("permission.requested", "dev", **form)
        self.assertFalse(self.say_to("t:7").get("answered_form"))
        self.assertEqual(self.st["sessions"]["dev"]["state"], "dialog")
        self.assertEqual(self.say_to("q:dev:f1", "blue").get("answered_form"), "f1")

    def test_a_list_of_another_shape_is_no_link(self):
        for value in ("x", 5, {"a": 1}, [None, 3, "t:7"], [{"id": "t:7", "linked": "q1", "card": 4, "request_id": [1]}],
                      [{"id": "t:7", "linked": [None, {}, ["q1"]]}]):
            with self.subTest(value=value):
                self.setUp()
                self.card()
                self.items(value)
                self.assertFalse(self.say_to("t:7").get("answers_question"))
                self.assertEqual(self.asks(), ["r1"])

    # What the apps send with `todo` (iOS, Mac, Android): `quote` is the item's own title, without its marks, one line,
    # cut with "…"; or a line of the item's thread the owner picked. They never send `reply_to` with an item.
    LONG = "**Which roof** goes first?\n\nThe [north one](https://example.com/n) is `ready`, the south one waits for " \
           "the parts, and the third one has no date yet."

    def test_words_that_quote_their_own_item_answer_its_card(self):
        plain = "Which roof goes first? The north one is ready, the south one waits for the parts, and the third one"
        for quote, item in ((plain + " has no date yet.", "qN"), (plain + "…", "qN"), (plain[:40] + "...", "q:dev:r1"),
                            (self.LONG, "qN")):
            with self.subTest(quote=quote[-20:], item=item):
                self.setUp()
                qid = self.card("r1", self.LONG)
                self.card("r2", "Roll out the second?")
                msg = self.say_to(qid if item == "qN" else item, "the north one", quote=quote)
                self.assertEqual(msg.get("answers_question"), qid)
                self.assertEqual(self.asks(), ["r2"])

    def test_the_published_title_of_an_item_is_the_item_too(self):
        qid = self.card()
        self.items([{"id": "t:7", "title": "Say when to **roll out**", "linked": [qid]}])
        self.assertEqual(self.say_to("t:7", "now", quote="Say when to roll out").get("answers_question"), qid)
        self.assertEqual(self.asks(), [])

    def test_words_that_quote_their_own_item_answer_the_form_that_holds_the_turn(self):
        form = {"request_id": "f1", "tool": "AskUserQuestion", "interactive": False, "input": q("Which color?")}
        self.ev("permission.requested", "dev", **form)
        self.assertEqual(self.say_to("q:dev:f1", "blue", quote="Which color?").get("answered_form"), "f1")

    def test_a_quote_of_something_else_keeps_the_items_card_open(self):
        for quote in ("The parts came today", "Which roof", "…", "Which roof goes last…", 5, {"text": "x"}):
            with self.subTest(quote=quote):
                self.setUp()
                qid = self.card("r1", self.LONG)
                self.assertFalse(self.say_to(qid, "good", quote=quote).get("answers_question"))
                self.assertEqual(self.asks(), ["r1"])

    def test_a_quote_of_the_item_lifts_no_other_bar(self):
        for more in ({"attachments": [{"path": "/x/a.png", "name": "a.png"}]}, {"reply_to": "m1"}, {"action": True}):
            with self.subTest(more=more):
                self.setUp()
                qid = self.card()
                self.assertFalse(self.say_to(qid, "yes", quote="Roll out the first?", **more).get("answers_question"))
                self.assertEqual(self.asks(), ["r1"])

    def test_a_quoted_item_of_a_closed_or_foreign_card_answers_no_other_one(self):
        self.ev("session.created", "other", cwd="/x", role="project")
        closed = self.card()
        self.say_to(closed, "yes")
        self.card("r2", "Roll out the second?")
        for item in (closed, "q:dev:r1", "q:other:r2", "q999"):
            with self.subTest(item=item):
                self.assertFalse(self.say_to(item, "yes", quote="Roll out the first?").get("answers_question"))
                self.assertEqual(self.asks(), ["r2"])

    # A voice reply as the app sends it: the transcription is the text, the recording is attached and says where in the
    # text (UTF-16 units) its words stand; "ok": false — it was not made out, the text is only a note about that.
    HEARD = "\N{MICROPHONE} voice: the north one \N{THUMBS UP SIGN}"

    def recording(self, text, start=0):
        end = len(text.encode("utf-16-le")) // 2
        return {"path": "/x/voice.m4a", "name": "voice.m4a", "mime": "audio/mp4",
                "voice": {"id": "ab12", "start": start, "end": end, "ok": True}}

    def test_a_voice_reply_to_an_item_answers_its_card(self):
        for start, text, named in ((10, self.HEARD, "todo"), (0, "the north one", "todo"), (10, self.HEARD, "card"),
                                   (14, "Yes, but " + self.HEARD, "todo")):   # typed words next to the spoken ones
            with self.subTest(start=start, named=named):
                self.setUp()
                qid, rec = self.card(), self.recording(text, start)
                self.card("r2", "Roll out the second?")
                self.assertIsNone(self.ev("message.received", None, to="dev", text=text, attachments=[rec],
                                          **{named: qid}, **({"quote": "Roll out the first?"} if named == "todo" else {}), **OWNER))
                msg = self.st["messages"][f"m{self.seq}"]
                self.assertEqual(msg.get("answers_question"), qid)
                self.assertEqual(msg["attachments"], [rec])   # the session still gets the recording
                self.assertEqual(self.asks(), ["r2"])

    def test_a_voice_reply_answers_the_form_that_holds_the_turn(self):
        form = {"request_id": "f1", "tool": "AskUserQuestion", "interactive": False, "input": q("Which color?")}
        self.ev("permission.requested", "dev", **form)
        msg = self.say_to("q:dev:f1", "blue", quote="Which color?", attachments=[self.recording("blue")])
        self.assertEqual(msg.get("answered_form"), "f1")

    def test_a_file_whose_words_are_not_in_the_text_bars_the_answer(self):
        photo, rec = {"path": "/x/a.png", "name": "a.png", "mime": "image/png"}, self.recording(self.HEARD, 10)
        plain = {k: v for k, v in rec.items() if k != "voice"}
        bad = [{**rec, "voice": {**rec["voice"], **m}} for m in ({"ok": False}, {"ok": 1}, {"end": 999}, {"end": "9"}, {"start": -1},
                                                                  {"start": True}, {"start": 24, "end": 11}, {"end": None})]
        for files in ([photo], [plain], [rec, photo], [photo, rec], [rec, plain], [rec, bad[0]], [{**rec, "voice": "x"}], *([b] for b in bad)):
            with self.subTest(files=files):
                self.setUp()
                self.assertFalse(self.say_to(self.card(), self.HEARD, attachments=files).get("answers_question"))
                self.assertEqual(self.asks(), ["r1"])

    def test_two_recordings_and_typed_words_are_one_answer(self):
        qid, text = self.card(), "first typed second"
        first, second = self.recording("first"), self.recording(text, 12)
        self.assertEqual(self.say_to(qid, text, attachments=[first, second]).get("answers_question"), qid)

    def test_a_recording_under_no_item_or_card_answers_nothing_as_before(self):
        self.card()
        self.ev("message.received", None, to="dev", text="yes", attachments=[self.recording("yes")], **OWNER)
        self.assertEqual(self.asks(), ["r1"])

    def test_a_named_card_with_its_item_is_answered_by_words_that_quote_either(self):
        for item, quote in (("CARD", "Roll out the first?"), ("t:7", "Say when to roll out"), ("t:7", "Roll out the f…"),
                            ("t:9", "Roll out the first?")):
            with self.subTest(item=item, quote=quote):
                self.setUp()
                qid = self.card()
                self.card("r2", "Roll out the second?")
                self.items([{"id": "t:7", "title": "Say when to **roll out**", "linked": [qid]}])
                msg = self.say_to(qid if item == "CARD" else item, "now", card=qid, quote=quote)
                self.assertEqual(msg.get("answers_question"), qid)
                self.assertEqual(self.asks(), ["r2"])

    def test_a_named_card_is_not_answered_by_words_that_quote_something_else(self):
        for more in ({"quote": "Roll out the first?"}, {"todo": "CARD", "quote": "The parts came today"},
                     {"todo": "t:8", "quote": "Roll out the second?"}, {"todo": "t:8", "quote": "Buy the tiles"}):
            with self.subTest(more=more):
                self.setUp()
                qid, other = self.card(), self.card("r2", "Roll out the second?")
                self.items([{"id": "t:8", "title": "Buy the tiles", "linked": [other]}])
                if more.get("todo") == "CARD":
                    more = {**more, "todo": qid}
                self.ev("message.received", None, to="dev", text="yes", card=qid, **more, **OWNER)
                self.assertFalse(self.st["messages"][f"m{self.seq}"].get("answers_question"))
                self.assertEqual(self.asks(), ["r1", "r2"])


if __name__ == "__main__":
    unittest.main()
