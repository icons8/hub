"""On a hub born with the new first run a question of a helper or of an executor raised by the owner's words stands in the
hub's chat by itself (core/askshow.py): a person who talks to the hub alone never opened the session's chat, and the card
waited there unseen unless the hub's model thought of `hub question show`."""
import tests  # noqa: F401 — hide the machine's settings
import unittest

from core import executors, owner, reducer, views

OWNER = {"channel": "web", "owner": True}
HUB = {"channel": "session", "owner": False, "sender": "hub"}
ASKED = "How do I put them in the plan?"
Q = {"questions": [{"question": ASKED, "options": [{"label": "A list"}, {"label": "One line"}]}]}


class Stand(unittest.TestCase):
    born = True

    def setUp(self):
        self.st, self.seq, self.actions = reducer.empty(), 0, []
        if self.born:
            self.st["first_run"] = {"since": 1000}
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": type,
                                                      "entity": entity, "data": data})
        self.actions += acts
        return why

    def said(self, text="sort out Downloads"):
        """The owner's message to the hub, and the hub's turn on it."""
        self.ev("message.received", None, to="hub", text=text, **OWNER)
        mid = f"m{self.seq}"
        self.ev("turn.started", "hub", marker=mid)
        return mid

    def raised(self, name="downloads", **extra):
        """The hub raises an executor in its turn, as the daemon does it; the executor is on its task."""
        self.assertIsNone(self.ev("task.run_requested", name, task="look through Downloads", **HUB, **extra))
        for type, entity, data in executors.events_for(self.st, name, self.st["runs"][name], cwd="/d", worktree=None):
            self.assertIsNone(self.ev(type, entity, **data))
        (d,) = [d for d in self.st["delegations"].values() if d["session"] == name]
        self.ev("session.started", name)
        self.ev("turn.started", name, marker=d["message"])

    def asks(self, name="downloads", rid="r1"):
        self.ev("permission.requested", name, request_id=rid, tool="AskUserQuestion", interactive=True, input=Q)
        return next((a["id"] for a in self.st["sessions"][name]["asks"] if a["request_id"] == rid), None)

    def snap(self, name):
        r = views.Reader()
        r.state = self.st
        return next(s for s in r.snapshot(now=1000 + self.seq)["sessions"] if s["name"] == name)

    def in_hub(self):
        return [(c["request_id"], c["session"]) for c in self.snap("hub")["shown"]]


class InTheHubsChat(Stand):
    def test_an_executor_of_the_owners_words_asks_in_the_hubs_chat(self):
        self.said()
        self.raised()
        self.asks()
        self.assertEqual(self.in_hub(), [("r1", "downloads")])
        self.assertEqual(self.snap("hub")["pending"], [])          # one question for counters, pushes, Telegram
        self.assertEqual(len(owner.questions(self.st)), 1)

    def test_an_answer_from_either_chat_closes_both_and_goes_to_the_asker(self):
        self.said()
        self.raised()
        qid = self.asks()
        self.assertIsNone(self.ev("permission.answered", "downloads", request_id="r1", behavior="allow",
                                  answers={ASKED: "A list"}, **OWNER))
        self.assertEqual((self.in_hub(), self.snap("downloads")["pending"]), ([], []))
        (got,) = [m for m in self.st["messages"].values() if m.get("answers_question") == qid]
        self.assertEqual(got["session"], "downloads")

    def test_a_dismissed_card_leaves_both_chats(self):
        self.said()
        self.raised()
        self.asks()
        self.ev("question.dismissed", "downloads", request_id="r1", **OWNER)
        self.assertEqual((self.in_hub(), self.snap("downloads")["pending"]), ([], []))

    def test_the_hubs_own_command_after_it_makes_no_second_card(self):
        self.said()
        self.raised()
        qid = self.asks()
        self.assertIsNone(self.ev("question.shown", "downloads", id=qid, **HUB))
        self.assertEqual(self.in_hub(), [("r1", "downloads")])
        self.assertIn("already in your chat", owner.cards_note(self.st, "m1", 1000 + self.seq, hub="hub"))

    def test_the_owner_writing_on_in_the_hubs_chat_does_not_take_the_card_away(self):
        self.said()
        self.raised()
        self.asks()
        self.ev("turn.result", "hub", text="downloads is on it")
        self.ev("turn.stopped", "hub")
        self.said("and what is in Documents?")
        self.assertEqual(self.in_hub(), [("r1", "downloads")])

    def test_every_question_of_two_executors_is_there(self):
        self.said()
        self.raised()
        self.raised("disk")
        self.asks()
        self.asks("disk", "r2")
        self.assertEqual(self.in_hub(), [("r1", "downloads"), ("r2", "disk")])

    def test_its_request_for_a_secret_is_there_too(self):
        self.said()
        self.raised()
        self.ev("secret.asked", "downloads", item="maps-key", why="the tiles", channel="session", owner=False, sender="downloads")
        self.assertEqual([who for _, who in self.in_hub()], ["downloads"])

    def test_a_helper_of_the_first_screen_asks_there_too(self):
        # raised by the page itself, no executor: its record names the hub whose chat it lives in
        self.ev("session.requested", "disk", cwd="/d", session_id="s-d", **OWNER)
        self.st["sessions"]["disk"]["in_feed"] = "hub"
        self.ev("session.started", "disk")
        self.ev("turn.started", "disk", marker=None, prompt_head="x")
        self.asks("disk")
        self.assertEqual(self.in_hub(), [("r1", "disk")])

    def test_a_session_of_its_own_and_an_executor_of_the_schedule_do_not(self):
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.ev("turn.started", "maps", marker=None, prompt_head="x")
        self.asks("maps")
        self.ev("turn.started", "hub", marker=None, prompt_head="a job")   # a turn no word of the owner began
        self.raised("report")
        self.asks("report", "r2")
        self.assertEqual(self.in_hub(), [])


class AnEarlierHub(Stand):
    """A hub that was there before: its chats stay as they were."""
    born = False

    def test_nothing_moves(self):
        self.said()
        self.raised()
        self.asks()
        self.assertEqual(self.in_hub(), [])
        self.assertEqual([p["request_id"] for p in self.snap("downloads")["pending"]], ["r1"])


if __name__ == "__main__":
    unittest.main()
