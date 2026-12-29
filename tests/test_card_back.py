"""The owner's words closed the session's one open card, but they are about something else: `hub question back qN`
(question.reopened, core/cardback.py) puts the same card back, and the words stay an ordinary message.

The shape is the journal's (texts are made up): a card "Launch the new tiles today?", the owner writes "tell me point by
point what is done" - and the card was gone with the question unanswered."""
import tests  # noqa: F401 — keep the machine's settings out
import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest

from core import cardback, journal, owner, questions, reducer, tools, views
from tests.test_telegram_flow import Flow

OWNER = {"channel": "web", "owner": True}
LAUNCH = {"questions": [{"question": "Launch the new tiles today?", "header": "Launch",
                         "options": [{"label": "Launch"}, {"label": "Tomorrow"}]}]}
STYLE = {"questions": [{"question": "Which map style is the default?", "options": [{"label": "Light"}, {"label": "Dark"}]}]}
Q = LAUNCH["questions"][0]["question"]
ASIDE = "tell me point by point what is done"


def by(name):
    return {"channel": "session", "owner": False, "sender": name}


class Fleet(unittest.TestCase):
    """A hub, the sessions maps and docs; maps asked LAUNCH and its turn ended."""
    SETTINGS = {}

    def setUp(self):
        self.st, self.seq, self.ts, self.events = reducer.empty(), 0, 1_790_000_000, []
        self.ev("owner.settings", None, timezone="UTC", **self.SETTINGS)
        for name, kind in (("hub", "hub"), ("maps", "work"), ("docs", "work")):
            self.ev("session.requested", name, cwd=f"/w/{name}", session_id=f"s-{name}", kind=kind, **OWNER)
            self.ev("session.started", name)
        self.begin()
        self.q1 = self.ask("r1", LAUNCH)
        self.end()

    def begin(self):
        self.turn(None)

    def ev(self, type, entity=None, ts=None, **data):
        self.seq += 1
        self.ts = ts or self.ts + 1
        e = {"seq": self.seq, "ts": self.ts, "type": type, "entity": entity, "data": data}
        self.events.append(e)
        self.st, self.acts, why = reducer.reduce(self.st, e)
        return why

    def turn(self, marker, name="maps"):
        self.assertIsNone(self.ev("turn.started", name, marker=marker, prompt_head="x"))

    def end(self, name="maps", text="done"):
        self.ev("turn.result", name, text=text)
        self.ev("turn.stopped", name)

    def ask(self, rid, form, name="maps"):
        self.assertIsNone(self.ev("permission.requested", name, request_id=rid, tool="AskUserQuestion", interactive=True,
                                  input=form))
        return self.st["sessions"][name]["asks"][-1]["id"]

    def says(self, text=ASIDE, name="maps", **more):
        """The owner writes to the session in its chat."""
        self.assertIsNone(self.ev("message.received", None, to=name, text=text, **{**OWNER, **more}))
        return f"m{self.seq}"

    def reads(self, text=ASIDE, name="maps", **more):
        """...and the turn on these words begins."""
        mid = self.says(text, name, **more)
        self.turn(mid, name)
        return mid

    def back(self, qid=None, who="maps", at=None):
        return self.ev("question.reopened", at or who, id=qid or self.q1, **by(who))

    def asks(self, name="maps"):
        return [a["id"] for a in self.st["sessions"][name].get("asks") or []]

    def msg(self, mid):
        return self.st["messages"][mid]


class Back(Fleet):
    def test_the_same_card_is_open_again_and_the_words_answer_nothing(self):
        was = copy.deepcopy(self.st["sessions"]["maps"]["asks"][0])
        mid = self.reads()
        self.assertEqual(self.asks(), [])
        self.assertIsNone(self.back())
        self.assertEqual(self.st["sessions"]["maps"]["asks"], [was])   # number, question, options, the time it was shown
        msg = self.msg(mid)
        self.assertEqual(msg["text"], ASIDE)
        for mark in ("answers_question", "answer_body", "for_delegation", "worded", cardback.WAS, "routing_note"):
            self.assertNotIn(mark, msg)
        self.assertTrue(msg["from_owner"])
        self.assertIsNone(tools.card_answer(self.st, self.q1))
        self.assertIn(f"q:maps:{was['request_id']}", [q[0] for q in owner.questions(self.st, self.ts)])

    def test_the_session_is_told_how_beside_the_words(self):
        mid = self.says()
        typed = [a["text"] for a in self.acts if a.get("do") == "type" and a.get("message") == mid]
        self.assertEqual(len(typed), 1)
        self.assertIn(cardback.HINT.format(id=self.q1), typed[0])
        self.assertTrue(self.msg(mid)["text"].startswith(f"Answer to question {self.q1} («{Q}»): "))

    def test_an_answer_left_as_it_is_stays_an_answer(self):
        mid = self.reads("launch it, and tell me what is done")   # partly an answer: the session decides, it did nothing
        self.end()
        self.assertEqual(self.asks(), [])
        self.assertEqual(tools.card_answer(self.st, self.q1)["id"], mid)

    def test_an_option_typed_as_written_is_a_pick(self):
        mid = self.reads("launch")
        self.assertNotIn("routing_note", self.msg(mid))
        self.assertEqual(self.back(), cardback.NOT_WORDS.format(id=self.q1))

    def test_a_button_a_close_and_a_named_card_do_not_go_back(self):
        self.ev("permission.answered", "maps", request_id="r1", behavior="allow", answers={Q: "after lunch"}, **OWNER)
        self.assertEqual(self.back(), cardback.NOT_WORDS.format(id=self.q1))
        self.begin()
        q2 = self.ask("r2", LAUNCH)
        self.ev("question.dismissed", "maps", request_id="r2", **OWNER)
        self.assertEqual(self.back(q2), cardback.NOT_WORDS.format(id=q2))
        q3 = self.ask("r3", LAUNCH)
        mid = self.reads(card=q3)
        self.assertEqual(self.msg(mid)["answers_question"], q3)
        self.assertEqual(self.back(q3), cardback.NOT_WORDS.format(id=q3))

    def test_the_hubs_card_flag_is_an_answer(self):
        self.ev("message.received", None, to="hub", text="maps: after lunch", **OWNER)
        self.ev("message.received", None, to="maps", text="after lunch", **by("hub"), **{"for": f"m{self.seq}"}, card=self.q1)
        self.assertEqual(self.asks(), [])
        self.assertEqual(self.back(), cardback.NOT_WORDS.format(id=self.q1))

    def test_once_more_changes_nothing(self):
        self.reads()
        self.back()
        was = copy.deepcopy(self.st)
        self.assertIsNone(self.back())
        self.st["seq"] = was["seq"]
        self.assertEqual(self.st, was)

    def test_only_the_session_that_asked(self):
        self.reads()
        for who in ("docs", "hub"):
            self.assertEqual(self.back(who=who, at="maps"), cardback.WHO)
            self.assertEqual(self.back(who=who), cardback.NOT_WORDS.format(id=self.q1))
        self.assertEqual(self.ev("question.reopened", "maps", id=self.q1, **OWNER), cardback.WHO)
        self.assertEqual(self.asks(), [])

    def test_the_hubs_own_card(self):
        self.turn(None, "hub")
        q = self.ask("h1", STYLE, "hub")
        self.end("hub")
        self.reads(name="hub")
        self.assertEqual(self.asks("hub"), [])
        self.assertIsNone(self.back(q, who="hub"))
        self.assertEqual(self.asks("hub"), [q])

    def test_later_until_the_owner_writes_again(self):
        self.reads()
        self.end()
        self.turn(None)   # its background ended: a turn of its own
        self.assertIsNone(self.back())
        self.assertEqual(self.asks(), [self.q1])
        self.reads("and the docs?")   # closes it once more
        self.end()
        self.reads("thanks")
        self.assertEqual(self.back(), cardback.LATER.format(id=self.q1))

    def test_in_the_turn_on_these_words_a_later_message_is_no_hindrance(self):
        self.reads()
        self.says("and the docs?")
        self.assertIsNone(self.back())
        self.assertEqual(self.asks(), [self.q1])

    def test_words_not_read_yet_are_not_given_back(self):
        self.begin()
        self.says()   # waits for the end of the turn that runs
        self.assertEqual(self.back(), cardback.NOT_WORDS.format(id=self.q1))

    def test_the_answers_after_it_came_back(self):
        for how in ("button", "words", "named"):
            with self.subTest(how):
                self.setUp()
                self.reads()
                self.back()
                self.end()
                if how == "button":
                    self.assertIsNone(self.ev("permission.answered", "maps", request_id="r1", behavior="allow",
                                              answers={Q: "Launch"}, **OWNER))
                    mid = f"m{self.seq}"
                else:
                    mid = self.says("yes, today", **({"card": self.q1} if how == "named" else {}))
                self.assertEqual(self.asks(), [])
                self.assertEqual(tools.card_answer(self.st, self.q1)["id"], mid)

    def test_beside_a_second_card_words_answer_neither(self):
        self.reads()
        q2 = self.ask("r2", STYLE)
        self.back()
        self.assertEqual(self.asks(), [self.q1, q2])   # its place: before the later one
        self.end()
        mid = self.says("hm")
        self.assertNotIn("answers_question", self.msg(mid))
        self.assertEqual(self.asks(), [self.q1, q2])

    def test_its_reminders_and_its_day_go_on(self):
        since = self.st["sessions"]["maps"]["asks"][0]["since"]
        key = "q:maps:r1"
        self.ev("timer.fired", key, n=1)
        self.assertEqual(self.st["owner"]["reminders"], {key: 1})
        self.reads()
        self.assertEqual(self.st["owner"]["reminders"], {})
        self.back()
        self.assertEqual(self.st["owner"]["reminders"], {key: 1})
        sess = self.st["sessions"]["maps"]
        self.assertTrue(owner.open_asks(sess, since + owner.ASK_TTL - 1))
        self.assertFalse(owner.open_asks(sess, since + owner.ASK_TTL))

    def test_after_clear_a_restart_and_a_state_read_from_disk(self):
        for how in ("clear", "restart", "disk"):
            with self.subTest(how):
                self.setUp()
                self.reads()
                self.end()
                if how == "clear":
                    self.says("/clear")
                    self.ev("session.started", "maps", source="clear")
                elif how == "restart":
                    self.ev("session.exited", "maps", code=0)
                    self.ev("session.started", "maps", source="resume")
                else:
                    self.st = json.loads(json.dumps(self.st))
                self.assertIsNone(self.back())
                self.assertEqual(self.asks(), [self.q1])

    def test_dictated_words_close_no_card(self):
        self.ev("core.started", None, channel="core", spoken=True, voice_word=True)
        for spoken in ("draft", "voice"):
            mid = self.reads(spoken=spoken)
            self.assertEqual(self.asks(), [self.q1])
            self.assertNotIn(cardback.WAS, self.msg(mid))
            self.assertIsNone(self.back())   # open already
            self.end()

    def told(self):
        return [m["text"] for m in self.st["messages"].values() if m["session"] == "hub" and self.q1 in m["text"]]

    def test_the_owner_left_meanwhile_the_hub_gets_the_card(self):
        self.reads()
        self.ev("owner.away", None, **OWNER)
        self.back()
        self.end()
        self.assertEqual(len(self.told()), 1)

    def test_and_once_more_after_an_earlier_absence(self):
        self.ev("owner.away", None, **OWNER)
        self.ev("owner.back", None, **OWNER)
        self.assertEqual(len(self.told()), 1)
        self.reads()
        self.ev("owner.away", None, **OWNER)
        self.back()
        self.assertEqual(len(self.told()), 2)

    def test_one_absence_tells_the_hub_once(self):
        self.ev("owner.away", None, **OWNER)
        self.assertEqual(len(self.told()), 1)
        self.reads(channel="cli")   # words from the terminal do not end the absence
        self.assertEqual(self.st["owner"]["state"], "away")
        self.back()
        self.end()
        self.assertEqual((self.asks(), len(self.told())), ([self.q1], 1))

    def test_urgent_words_reach_the_turn_with_the_note(self):
        self.begin()
        mid = self.says(now=True)   # typed into the turn that runs
        (typed,) = [a["text"] for a in self.acts if a.get("do") == "type" and a.get("message") == mid]
        self.assertIn(f"Answer to question {self.q1}", typed)
        self.assertIn(cardback.HINT.format(id=self.q1), typed)
        self.says("and the docs?")   # waits for the end of the turn
        self.assertIsNone(self.back())
        self.assertEqual((self.asks(), self.msg(mid)["text"]), ([self.q1], ASIDE))

    def test_a_message_deleted_from_the_queue_is_no_later_word(self):
        self.reads()
        gone = self.says("oops")
        self.assertIsNone(self.ev("message.cancel", gone, **OWNER))
        self.end()
        self.turn(None)
        self.assertIsNone(self.back())

    def test_a_card_whose_day_is_over_is_asked_again(self):
        since = self.st["sessions"]["maps"]["asks"][0]["since"]
        self.ts = since + owner.ASK_TTL - 60
        mid = self.reads()
        self.ts += 120
        self.assertEqual(self.back(), cardback.OVER.format(id=self.q1))
        self.assertEqual(self.msg(mid)["answers_question"], self.q1)   # nothing changed

    def test_the_economy_card_does_not_outlive_its_mode(self):
        self.st["sessions"]["maps"]["asks"][0]["budget_card"] = True
        self.reads()
        self.ev("owner.settings", None, timezone="UTC", budget_gate=False)
        self.assertEqual(self.back(), cardback.OVER.format(id=self.q1))

    def test_the_feed_shows_the_words_as_an_ordinary_line(self):
        mid = self.reads()
        self.back()
        r = views.Reader()
        rows = lambda: [it for it in r.timelines["maps"] if it.get("id") == mid]   # noqa: E731
        for e in self.events[:-1]:
            r.feed(e)
        self.assertIn(ASIDE, rows()[0]["label"])
        rev = r.rev
        r.feed(self.events[-1])
        (row,) = rows()
        self.assertEqual((row["text"], row.get("label")), (ASIDE, None))
        self.assertGreater(row["rev"], rev)   # an open page takes the changed row


class Gates(Fleet):
    def word(self, ref):
        try:
            return tools.owner_word(self.st, {**by("hub"), "for": ref}, self.ts, cards=True)
        except tools.Rejected as e:
            return str(e)

    def test_the_card_gives_no_yes_once_it_is_back(self):
        self.reads()
        self.assertIsInstance(self.word(self.q1), dict)
        self.back()
        self.assertIn(tools.FOR_NO_ANSWER, self.word(self.q1))

    def test_what_the_words_opened_before_stays(self):
        mid = self.reads(name="maps")
        before = tools.owner_word(self.st, {**by("maps"), "for": mid}, self.ts, own=True)
        self.back()
        after = tools.owner_word(self.st, {**by("maps"), "for": mid}, self.ts, own=True)
        self.assertEqual(before["message"], after["message"])
        self.assertEqual(after["text"], ASIDE)   # their words alone, without the question in front


class Task(Fleet):
    """The card is on a task the hub gave: the session waits for the owner with it."""

    def begin(self):
        self.assertIsNone(self.ev("delegation.created", None, session="maps", words="new tiles", **by("hub")))
        self.did = f"d{self.seq}"
        self.turn(self.st["delegations"][self.did]["message"])

    def state(self):
        return self.st["delegations"][self.did]["state"]

    def test_the_task_waits_for_the_owner_again_and_the_turn_is_theirs(self):
        self.assertEqual(self.state(), "waiting-owner")
        self.reads()
        self.assertEqual(self.state(), "working")
        self.back()
        self.assertEqual(self.state(), "waiting-owner")
        self.end(text="Point by point: the tiles are built, the cache is warm.")
        self.assertEqual(self.state(), "waiting-owner")
        self.assertFalse([m for m in self.st["messages"].values() if m["session"] == "hub" and "REPLIED" in m["text"]])
        self.ev("permission.answered", "maps", request_id="r1", behavior="allow", answers={Q: "Launch"}, **OWNER)
        self.turn(f"m{self.seq}")
        self.end(text="Launched, the tiles are live on the site now.")
        self.assertEqual(self.state(), "replied")
        self.assertIn("Launched", self.st["delegations"][self.did]["reply"])


class NoCardAfterWords(Fleet):
    SETTINGS = {"no_card_after_words": True}

    def test_the_refusal_goes_with_the_answer(self):
        self.reads()
        self.assertEqual(self.st["sessions"]["maps"]["turn_worded"], self.q1)
        self.ev("permission.requested", "maps", request_id="r2", tool="AskUserQuestion", interactive=True, input=STYLE)
        self.assertEqual(self.st["sessions"]["maps"]["card_owed"], {"q": self.q1})
        self.back()
        self.assertNotIn("turn_worded", self.st["sessions"]["maps"])
        self.assertNotIn("card_owed", self.st["sessions"]["maps"])
        self.ask("r3", STYLE)
        self.assertEqual(len(self.asks()), 2)


class Registry(Fleet):
    SETTINGS = {"question_links_days": 7}

    def test_its_number_is_an_open_card_again(self):
        self.reads()
        self.assertEqual(self.st["questions"][self.q1]["state"], "answered")
        self.back()
        q = self.st["questions"][self.q1]
        self.assertEqual((q["state"], "answer" in q, "closed_ts" in q), ("open", False, False))
        self.assertEqual(self.st["questions_open"], [self.q1])
        self.assertIsNone(questions.closed(self.st, self.q1, self.ts))
        self.says("Launch")
        self.assertEqual(self.st["questions"][self.q1]["answer"], "Launch")


class Telegram(Flow):
    """The card in the chat: closed with the words, sent anew once it is back."""

    def words(self):
        e = self.j.append("message.received", None, {"to": "w", "text": ASIDE, **OWNER})
        return f"m{e['seq']}"

    def setUp(self):
        super().setUp()
        self.ask("r1", LAUNCH["questions"])
        self.q = self.core()[0]["sessions"]["w"]["asks"][0]["id"]
        self.j.append("turn.stopped", "w", {})

    def shown(self):
        return [b for m, b in self.fake.calls if m == "sendMessage" and Q in b.get("text", "")]

    def back(self):
        self.j.append("question.reopened", "w", {"id": self.q, **by("w")})
        self.bot.tick()

    def test_it_comes_once_more_and_its_buttons_answer(self):
        self.j.append("turn.started", "w", {"marker": self.words()})
        self.bot.tick()
        self.assertEqual(len(self.shown()), 1)
        self.back()
        self.assertEqual(len(self.shown()), 2)
        self.back()   # said twice
        self.bot.tick()
        self.assertEqual(len(self.shown()), 2)
        self.press(self.button(self.cards(1)[0], "Launch"))
        st = self.core()[0]
        self.assertEqual(st["sessions"]["w"]["asks"], [])
        self.assertIn("Launch", tools.card_answer(st, self.q)["text"])

    def test_back_before_the_bot_took_it_off_nothing_is_sent(self):
        self.j.append("turn.started", "w", {"marker": self.words()})
        self.back()
        self.assertEqual(len(self.shown()), 1)
        self.press(self.button(self.cards(1)[0], "Launch"))
        self.assertEqual(self.core()[0]["sessions"]["w"]["asks"], [])


class Command(unittest.TestCase):
    def test_hub_question_back_is_the_sessions_own_word(self):
        with tempfile.TemporaryDirectory(prefix="qb-") as state:
            j = journal.Journal(os.path.join(state, "journal.jsonl"))
            j.append("session.requested", "maps", {"cwd": "/w", "session_id": "s", **OWNER})
            hub = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")
            env = {**os.environ, "HUB_STATE_DIR": state, "HUB_CLI_WAIT": "0", "HUB_SESSION": "maps"}
            r = subprocess.run([sys.executable, hub, "question", "back", "q41"], env=env, capture_output=True, text=True,
                               timeout=60)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            spool = os.path.join(state, "spool")
            (name,) = os.listdir(spool)
            with open(os.path.join(spool, name), encoding="utf-8") as f:
                item = json.load(f)
            self.assertEqual((item["type"], item["entity"], item["data"]["id"], item["data"]["sender"]),
                             ("question.reopened", "maps", "q41", "maps"))


def load_tests(loader, standard, pattern):
    """Flow's own tests run in its module: of a class here, only the tests it defines."""
    suite = unittest.TestSuite()
    for case in (Back, Gates, Task, NoCardAfterWords, Registry, Telegram, Command):
        suite.addTests(case(n) for n in loader.getTestCaseNames(case) if n in vars(case))
    return suite


if __name__ == "__main__":
    unittest.main()
