"""Words sent by voice (core/spoken.py) on the longer ways round: a turn already running, a turn cut and continued, a copy
to the mini-hub, the queue of a stopped executor, the owner's decisions, a module's list of his messages, `hub show`. They
stay with the session they were said to and are nobody's proof of the owner's word."""
import tests  # noqa: F401 — keep the machine's settings out
import copy
import unittest
from unittest import mock

from core import layout, modstate, reducer, spoken, tools, views
from tests import test_spoken
from tests.test_minihub_bus import WEB, by

CORE = {"channel": "core", "owner": False}


class Turn(test_spoken.Fold):
    def may(self, name="notes"):
        return layout.on_his_words(self.st, by(name))

    def test_inserted_into_a_running_turn(self):
        for how, may in (("sent", False), (None, True)):
            self.ev("message.received", None, to="notes", text="tiles are late", **by("api-x"))
            self.ev("turn.started", "notes", marker=f"m{self.seq}")
            self.assertFalse(self.may())
            _, msg = self.send("notes", how=how)
            self.assertIsNone(self.ev("message.inject", msg["id"], **CORE))
            self.ev("turn.started", "notes", marker=msg["id"])
            self.assertEqual(self.may(), may, how)
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")
        self.assertNotIn("turn_spoken", self.st["sessions"]["notes"])   # someone's words again: a turn like any other

    def test_inserted_and_read_with_no_turn_of_its_own(self):
        for how, may in (("sent", False), (None, True)):
            _, typed = self.send("notes", how=None)
            self.ev("turn.started", "notes", marker=typed["id"])
            _, msg = self.send("notes", how=how)
            self.assertIsNone(self.ev("message.inject", msg["id"], **CORE))
            self.assertEqual(self.may(), may, how)
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")

    def test_inserted_into_a_turn_on_typed_words_that_is_cut(self):
        """The continuation answers the message the turn began with (`re`), and it is the typed one."""
        _, typed = self.send("notes", how=None)
        self.ev("turn.started", "notes", marker=typed["id"])
        _, msg = self.send("notes")
        self.assertIsNone(self.ev("message.inject", msg["id"], **CORE))
        self.ev("session.exited", "notes", why="reconcile")
        self.ev("session.started", "notes")
        (again,) = [m for m in self.st["messages"].values() if m.get("re") == typed["id"]]
        self.ev("turn.started", "notes", marker=again["id"])
        self.assertFalse(self.may())

    def test_a_card_in_the_hubs_turn_on_them_waits_for_an_owner_who_is_away(self):
        for how, held in (("sent", True), ("typed", False)):
            msg = {"from_owner": True, "channel": "web", "created": 1000, **({"spoken": how} if held else {})}
            self.st["messages"]["m900"] = {"id": "m900", **msg}
            hub = {**self.st["sessions"]["hub"], "turn_head": "m900", "turn_also": []}
            self.assertEqual(reducer._hub_on_his_word(self.st, hub, 1001), not held)

    def test_a_turn_cut_by_a_restart_and_continued(self):
        for how, may in (("sent", False), (None, True)):
            _, msg = self.send("notes", how=how)
            self.ev("turn.started", "notes", marker=msg["id"])
            self.ev("session.exited", "notes", why="reconcile")
            self.ev("session.started", "notes")
            again = [m for m in self.st["messages"].values() if m.get("re") == msg["id"]]
            self.assertEqual(len(again), 1, how)
            self.ev("turn.started", "notes", marker=again[0]["id"])
            self.assertEqual(self.may(), may, how)
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")


class Elsewhere(test_spoken.Fold):
    def test_a_removed_executor_is_not_answered_by_who_raised_it(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        self.st["sessions"]["notes-ci"]["state"] = "removed"
        self.refused("notes-ci")
        self.assertEqual(self.send("notes-ci", how=None)[1]["session"], "notes")   # typed: as before

    def test_the_queue_of_a_stopped_executor(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        (task,) = [d for d in self.st["delegations"].values() if d["session"] == "notes-ci"]
        self.ev("turn.started", "notes-ci", marker=task["message"])
        said, typed = self.send("notes-ci")[1]["id"], self.send("notes-ci", how=None)[1]["id"]
        self.assertIsNone(self.ev("session.stop_requested", "notes-ci", **WEB))
        said, typed = self.st["messages"][said], self.st["messages"][typed]
        self.assertEqual((said["session"], said["state"], said["reason"]), ("notes-ci", "failed", "session stopped"))
        self.assertEqual(said["text"], "add the night map")
        self.assertEqual(typed["session"], "notes")   # typed: goes on to whoever raised it, as before


    def test_the_minihubs_copy_of_words_to_an_executor_with_an_open_spec(self):
        self.minihub()
        self.assertIsNone(self.ev("session.spec_set", "notes", on=True, **WEB))
        self.assertIsNone(self.run_task("notes-ci", spec=True))
        self.start("notes-ci")
        for how, there in (("sent", True), (None, False)):
            mark = self.seq
            why, msg = self.send("notes-ci", how=how)
            self.assertEqual((why, msg["session"]), (None, "notes-ci"))
            (copied,) = self.to("notes", mark)
            self.assertIn("add the night map", copied["text"])
            self.assertEqual(spoken.COPIED in copied["text"], there)
            self.assertNotIn(spoken.RULE, copied["text"])   # "do it" is for the one they were said to


class Word(test_spoken.Fold):
    def test_the_owner_who_is_away_stays_away(self):
        self.assertIsNone(self.ev("owner.away", None, **WEB))
        self.assertIsNone(self.send("notes")[0])
        self.assertEqual(self.st["owner"]["state"], "away")
        self.send("notes", how="draft")
        self.assertEqual(self.st["owner"]["state"], "present")

    def decide(self, text, name="notes-ci"):
        """→ does whoever raised it hear of the owner's decision."""
        before = len(self.st["decisions"]) if self.st.get("decisions") else 0
        self.assertIsNone(self.ev("owner.decided", None, text=text, **by(name)))
        self.assertEqual(len(self.st["decisions"]), before + 1)   # kept in the list all the same
        return "told" in self.st["decisions"][-1]

    def test_a_decision_on_them_is_not_the_owners(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        said, typed = self.send("notes-ci")[1], self.send("notes-ci", how=None)[1]
        self.assertFalse(self.decide(f"tiles for 1 h ({said['id']})"))
        self.assertTrue(self.decide(f"tiles for 1 h ({typed['id']})"))
        self.assertTrue(self.decide(f"tiles for 1 h: {said['id']}, confirmed in {typed['id']}"))
        self.ev("turn.started", "notes-ci", marker=said["id"])
        self.assertFalse(self.decide("tiles for 1 h"))
        self.assertTrue(self.decide(f"tiles for 1 h ({typed['id']})"))
        self.ev("turn.result", "notes-ci", text="done")
        self.ev("turn.stopped", "notes-ci")
        self.ev("turn.started", "notes-ci", marker=None, prompt_head="x")   # its background ended: the same matter
        self.assertFalse(self.decide("tiles for 1 h"))
        self.ev("turn.result", "notes-ci", text="done")
        self.ev("turn.stopped", "notes-ci")
        self.ev("turn.started", "notes-ci", marker=typed["id"])
        self.assertTrue(self.decide("tiles for 1 h"))

    def test_who_raised_the_executor_did_not_hear_the_owner_by_voice(self):
        self.assertIsNone(self.run_task("notes-ci"))
        self.start("notes-ci")
        said, typed = self.send("notes")[1], self.send("notes-ci", how=None)[1]
        self.assertTrue(self.decide(f"tiles for 1 h: {said['id']}, confirmed in {typed['id']}"))

    def test_a_module_does_not_take_them_for_his(self):
        said, typed = self.send("notes")[1], self.send("api-x", how=None)[1]
        index, last = modstate.owner_index(self.st)
        self.assertNotIn(said["id"], index)
        self.assertIn(typed["id"], index)
        self.assertEqual(list(last), ["api-x"])

    def test_they_do_not_answer_the_choice_the_session_owes(self):
        self.st["owner"]["no_card_after_words"] = True
        for how, reminded in (("sent", True), (None, False)):
            self.st["sessions"]["notes"]["card_owed"] = {"q": "q5", "shown": 1}
            _, msg = self.send("notes", how=how)
            self.assertNotIn("card_owed", self.st["sessions"]["notes"])
            self.assertEqual("card_owed" in msg, reminded, how)
            self.ev("turn.started", "notes", marker=msg["id"])
            self.ev("turn.result", "notes", text="done")
            self.ev("turn.stopped", "notes")

    def test_hub_show_says_it(self):
        for how, mark in (("sent", "by voice"), ("draft", None), (None, None)):
            self.send("notes", how=how)
            ((_, row),) = views._items(self.st, self.events[-1])
            line = views._item_text(row)
            self.assertIn("add the night map", line)
            self.assertEqual("by voice" in line, bool(mark), how)
            with mock.patch.object(views.journal, "event_at", return_value=self.events[-1]):
                self.assertEqual("by voice" in views.entry("/x", row["id"])[0], bool(mark), how)

    def test_a_repeat_after_the_session_is_gone_is_still_the_same_message(self):
        self.assertIsNone(self.send("api-x", client_id="v-1")[0])
        self.st["sessions"]["api-x"]["state"] = "removed"
        self.assertEqual(self.send("api-x", client_id="v-1")[0].code, "duplicate")

    def test_a_task_a_tool_and_a_spec_by_them(self):
        """Every gate that asks for his word, by an executor's lead too: refused with the reason, nothing changes."""
        self.raised()
        _, msg = self.send("notes")
        ref = {"for": msg["id"], **by("notes")}
        before = copy.deepcopy(self.st["delegations"])
        for own in (False, True):
            with self.assertRaises(tools.Rejected):
                tools.owner_word(self.st, ref, 1000 + self.seq, own=own, cards=True, lift=True, spec="d1")
        self.assertIsNotNone(self.ev("message.received", None, to="notes-ci", text="go", **ref))
        self.assertIsNotNone(self.ev("delegation.created", None, session="notes-ci", context="x", **ref))
        self.assertEqual(self.st["delegations"], before)


class Refold(test_spoken.Fold):
    def test_the_journal_folds_to_the_same(self):
        self.card()
        self.send("notes", "A")
        self.send("notes", "A", how="draft")
        self.send("nobody-here")
        self.send("api-x", "go on", how=None)
        again = reducer.fold(reducer.empty(), copy.deepcopy(self.events))
        for key in ("messages", "sessions"):
            self.assertEqual(again[key], self.st[key])


if __name__ == "__main__":
    unittest.main()
