"""Replay of addressed task mail, with a buffer instead of an engine."""
import tests  # noqa: F401
import unittest

from core import reducer, taskrec
from hooks.hub_hook import translate
from tests import test_core_notices as notices
from tests.test_core_notices import by


class Fixture(unittest.TestCase):
    setUp, ev, sent = notices.Dispatch.setUp, notices.Dispatch.ev, notices.Dispatch.sent
    confirm, msg = notices.Dispatch.confirm, notices.Dispatch.msg
    begin, input, note = notices.Dispatch.begin, notices.Dispatch.input, notices.Dispatch.note
    launch, assign, trail = notices.Dispatch.launch, notices.Dispatch.assign, notices.Dispatch.trail

    def start(self, enabled=True):
        self.begin(version=3, coord_actions=1, coord_dispatch=1, coord_mail=int(enabled))
        self.launch()
        self.brief = self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]

    def post(self, kind, text, actor="job", to="desk", **kw):
        fields = dict(kind=kind, task=self.did, attempt=self.attempt, **kw)
        return self.ev("message.received", to=to, text=text, task_mail=fields, **by(actor))

    def answer(self, mid, text, **kw):
        return self.post("answer", text, "desk", "job", question=mid, **kw)

    def reject(self, actor, to, text, **fields):
        seq = self.st["seq"] + 1
        data = dict(to=to, text=text, task_mail=fields, **by(actor))
        st, actions, why = reducer.reduce(self.st, dict(seq=seq, ts=1100, type="message.received", entity=None,
                                                      data=data, src="session"))
        self.assertTrue(why)
        self.assertNotIn("reducer.py:", str(why))
        self.assertFalse(actions)
        self.assertNotIn(f"m{seq}", st["messages"])

    def snapshot(self):
        self.st = reducer.restore({"seq": self.st["seq"], "data": {"state": self.st}})


class WaitHints(Fixture):
    def check_hint(self, text):
        from core import delegations
        self.assertIn("ordinary `hub send`", text)
        self.assertIn("Never combine `--waiting` with `--ask`, `--blocker` or `--answer`.", text)
        self.assertIn("Hub tracks questions automatically.", text)
        self.assertNotIn(delegations.WAIT_RULE, text)

    def test_assignment_explains_which_sends_accept_waiting(self):
        self.start()
        self.check_hint(self.brief)

    def test_first_question_keeps_the_addressed_reply_separate_from_waiting(self):
        self.start()
        mid = self.post("question", "Is the review complete?")
        text = self.input(mid)
        self.assertIn("--answer " + mid, text)
        self.check_hint(text)

    def test_journal_without_task_mail_keeps_the_previous_hint_on_both_inputs(self):
        from core import delegations
        self.begin(version=3, coord_actions=1, coord_dispatch=1)
        self.launch()
        brief = self.input(self.assign())
        mid = self.ev("message.received", to="desk", text="Review needed", **by("job"))
        for text in (brief, self.input(mid), delegations.open_task(reducer.replay(self.events), "job")[1]):
            self.assertIn(delegations.WAIT_RULE, text)
            self.assertNotIn("--blocker", text)


class Questions(Fixture):
    def test_decision_is_personal_and_first_answer_wins_even_after_restart(self):
        self.start()
        q = self.post("question", "Approve the second pass?", within=60)
        self.assertIn("--answer " + q, self.input(q))
        fields = dict(kind="answer", task=self.did, attempt=self.attempt, question=q)
        self.reject("worker", "job", "yes", **fields)
        self.reject("desk", "worker", "yes", **fields)
        a = self.answer(q, "No, wait for the review.")
        self.assertEqual(self.sent("job"), [a])
        self.assertIn(q, self.input(a))
        self.snapshot()
        self.assertEqual(self.msg(q)["answer"], a)
        retry = self.answer(q, "No, wait for the review.")
        self.assertNotIn(retry, self.st["messages"])
        self.assertFalse(self.sent("job"))
        self.reject("desk", "job", "yes", **fields)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_deadline_is_one_notification_not_a_decision_or_a_closed_question(self):
        self.start()
        q = self.post("blocker", "A mandatory file is missing.", within=30)
        self.input(q)
        due, = [t for t in reducer.pending_timers(self.st) if t[1] == "mail:" + q]
        when, timer, token = due
        self.ev("timer.fired", timer, ts=when - 1, attempt=token)
        self.assertFalse(self.sent("job"))
        self.snapshot()
        self.ev("timer.fired", timer, ts=when, attempt=token)
        self.assertEqual(len(self.sent("job")), 1)
        self.input(self.sent("job")[0])
        self.assertTrue(self.msg(q).get("overdue"))
        self.assertNotIn("answer", self.msg(q))
        notes = [m for m in self.st["messages"].values() if m.get("overdue_for") == q]
        self.assertEqual(len(notes), 1)
        self.ev("timer.fired", timer, ts=when + 1, attempt=token)
        a = self.answer(q, "Hold the shipment")
        self.assertEqual(self.msg(q)["answer"], a)
        self.assertFalse(any(t[1] == timer for t in reducer.pending_timers(self.st)))
        self.assertEqual(sum(m.get("overdue_for") == q for m in self.st["messages"].values()), 1)

    def test_idle_asker_can_receive_a_late_answer_after_the_reminder_turn(self):
        self.start()
        q = self.post("question", "Is the review complete?", within=20)
        self.input(q)
        self.ev("turn.stopped", "job")
        self.ev("turn.result", "job", text="")
        self.ev("timer.fired", "mail:" + q, ts=self.events[-1]["ts"] + 30, attempt=0)
        reminder, = self.sent("job")
        self.input(reminder)
        self.assertEqual(self.st["sessions"]["job"].get("delegation"), self.did)
        reply = self.answer(q, "Review passed.")
        self.assertIn("Review passed.", self.input(reply))
        self.assertEqual(self.msg(q)["answer"], reply)

    def test_peer_answer_does_not_close_another_directed_wait(self):
        self.start()
        q = self.post("question", "Is the review complete?", within=60)
        self.input(q)
        self.ev("message.received", to="worker", text="separate review", wait_for_reply="other review", **by("job"))
        a = self.answer(q, "Review passed.")
        self.assertIn(q, self.input(a))
        self.assertNotIn("stale", self.st["sessions"]["job"]["waiting"])
        self.assertFalse(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))

    def test_the_setter_can_request_details_without_an_implicit_result(self):
        self.start()
        q = self.post("question", "Can you check this?", "desk", "job")
        self.assertIn("--answer " + q, self.input(q))
        a = self.post("answer", "I verified the first row.", question=q)
        self.assertIn("I verified the first row.", self.input(a))
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")
        self.assertFalse(self.msg(q).get("wait_seq"))

    def test_manual_wait_and_other_questions_are_not_consumed_as_an_answer(self):
        self.start()
        a = self.post("question", "Can we proceed?", within=120)
        self.input(a)
        b = self.post("question", "Can we proceed?", within=60)
        self.input(b)
        self.ev("message.received", to="job", text="unrelated observation", **by("desk"))
        self.assertNotIn("answer", self.msg(a))
        self.assertNotIn("answer", self.msg(b))
        self.answer(b, "No.")
        pending = [t[1] for t in reducer.pending_timers(self.st) if t[1].startswith("mail:")]
        self.assertEqual(pending, ["mail:" + a])

    def test_wrong_task_or_attempt_cannot_adopt_a_reply(self):
        self.start()
        q = self.post("question", "Permission to continue?")
        self.input(q)
        self.reject("desk", "job", "go", kind="answer", question=q, task="d999", attempt=self.attempt)
        self.reject("job", "desk", "old question", kind="question", task=self.did, attempt=self.attempt - 1)
        self.ev("turn.result", "job", text="First pass finished.")
        self.ev("turn.stopped", "job")
        nxt = self.ev("message.received", to="job", about=self.did, text="retry", **by("desk"))
        self.ev("turn.started", "job", marker=nxt)
        self.reject("desk", "job", "go", kind="answer", question=q, task=self.did, attempt=self.attempt)
        self.assertNotIn("answer", self.msg(q))

    def test_unread_question_and_replaced_session_cannot_be_answered_even_with_the_id(self):
        self.start()
        q = self.post("question", "Approve release?")
        fields = dict(kind="answer", task=self.did, attempt=self.attempt, question=q)
        self.reject("desk", "job", "yes", **fields)
        self.input(q)
        self.st["sessions"]["desk"]["session_id"] = "replacement"
        self.reject("desk", "job", "yes", **fields)
        self.assertNotIn("answer", self.msg(q))

    def test_only_opted_in_messages_enter_the_shared_card(self):
        self.start()
        q = self.post("question", "A private review")
        self.trail()
        self.input(q)
        a = self.answer(q, "Private details for the worker")
        self.trail()
        self.input(a)
        card = taskrec.read(self.dir, self.st, self.did)
        self.assertNotIn("private review", card)
        self.assertNotIn("Private details", card)
        self.ev("core.pruned", before=self.events[-1]["ts"] + 1)
        self.assertEqual(self.msg(q)["answer"], a)
        repeat = self.answer(q, "Private details for the worker")
        self.assertNotIn(repeat, self.st["messages"])

    def test_no_wake_until_the_existing_decision_no_longer_covers_the_failure(self):
        self.start()
        self.assertIn("Record routine progress", self.brief)
        self.assertIn("--blocker", self.brief)
        self.ev("turn.result", "desk", text="Hold the shipment until the deadline.")
        self.note("The file is missing. The deadline is still open and the hold still applies.")
        self.assertFalse(self.sent())
        q = self.post("blocker", "Deadline reached. Missing file, decision required.", record=True)
        self.assertEqual(self.sent(), [q])
        self.trail()
        got = self.input(q)
        self.assertIn("hold still applies", got)
        self.assertEqual(got.count("Deadline reached"), 1)
        self.assertIn("all changes accounted for", got)
        self.assertEqual(taskrec.read(self.dir, self.st, self.did).count("Deadline reached"), 1)
        a = self.answer(q, "Do not ship.", record=True)
        self.trail()
        self.input(a)
        self.answer(q, "Do not ship.", record=True)
        self.trail()
        self.assertEqual(taskrec.read(self.dir, self.st, self.did).count("Do not ship."), 1)
        out = self.ev("turn.result", "job", text="Full report and reasons.") + "x1"
        self.assertIn("Full report and reasons.", self.input(out))

    def test_a_real_status_letter_and_fyi_are_still_inputs(self):
        self.start()
        for info in (False, True):
            mid = self.ev("message.received", to="desk", text="still awaiting confirmation", fyi=info, **by("job"))
            carrier, = self.sent()
            self.assertIn("still awaiting confirmation", self.input(carrier))
            self.assertEqual(self.msg(mid)["state"], "delivered")


class Group(Fixture):
    def queue(self, enabled=True):
        self.start(enabled)
        self.ev("turn.result", "desk", text="Awaiting the check.")
        head = self.ev("message.received", to="desk", text="first", **by("job"))
        self.confirm(head)
        rows = [self.ev("message.received", to="desk", text=text, **by("job"))
                for text in ("additional detail", "later correction", "last correction")]
        self.ev("turn.started", "desk", marker=head)
        self.assertEqual(self.sent(), rows[:1])
        return rows

    def test_one_host_input_contains_all_queued_letters_of_the_same_attempt(self):
        rows = self.queue()
        text = self.input(rows[0], read=False)
        _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.assertEqual(data.get("also"), rows[1:])
        self.ev("turn.started", "desk", **data)
        self.assertFalse(self.sent())
        for mid in rows:
            self.assertEqual(text.count(self.msg(mid)["text"]), 1)
            self.assertEqual(self.msg(mid)["read_seq"], self.st["seq"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_only_the_marks_actually_read_count_after_partial_delivery(self):
        rows = self.queue()
        self.assertEqual(self.msg(rows[0]).get("batch"), rows[1:])
        self.confirm(rows[0])
        self.ev("turn.started", "desk", marker=rows[0], also=rows[1:2])
        self.assertNotIn("read_seq", self.msg(rows[-1]))
        self.assertEqual(self.sent(), rows[-1:])
        self.input(rows[-1])
        self.assertFalse(self.sent())

    def test_write_lost_before_read_recovers_each_source_once(self):
        rows = self.queue()
        self.confirm(rows[0])
        self.snapshot()
        self.ev("session.exited", "desk", code=1)
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued"] * 3)
        self.ev("session.started", "desk")
        text = self.input(rows[0], read=False)
        _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.assertEqual(data.get("also"), rows[1:])
        self.ev("turn.started", "desk", **data)
        self.assertFalse(self.sent())
        self.assertTrue(all(self.msg(m).get("read_seq") for m in rows))

    def test_rollback_between_write_and_read_keeps_riders_on_the_recovery_list(self):
        rows = self.queue()
        self.confirm(rows[0])
        self.snapshot()
        self.assertEqual(self.st["sessions"]["desk"].get("run_unread"), rows)
        self.ev("core.started", notice_delivery=2, run_delivery=1, fyi_delivery=1, coord_delivery=3,
                coord_actions=1, coord_dispatch=1)
        self.ev("session.exited", "desk", code=1)
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued"] * 3)
        self.ev("session.started", "desk")
        for mid in rows:
            self.assertEqual(self.sent(), [mid])
            self.input(mid)
            if not self.sent():
                self.ev("turn.result", "desk", text="read")
        from core import forms
        restart, = self.sent()
        self.assertEqual(self.msg(restart)["cause"], forms.RESTART)
        self.assertTrue(all(self.msg(m).get("read_seq") for m in rows))

    def test_rejected_insert_does_not_ack_any_part_of_the_batch(self):
        rows = self.queue()
        self.ev("host.error", "desk", do="type", message=rows[0], attempt=1, error="stale turn")
        self.assertTrue(all(self.msg(mid)["state"] == "queued" for mid in rows))
        self.ev("turn.result", "desk", text="finish the current work")
        self.assertEqual(self.sent(), rows[:1])
        text = self.input(rows[0], read=False)
        _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.ev("turn.started", "desk", **data)
        self.assertTrue(all(self.msg(mid).get("read_seq") for mid in rows))
        self.assertFalse(self.sent())

    def test_distinct_attempts_and_roots_are_not_riders(self):
        from core import taskmail
        rows = self.queue()
        m = self.msg(rows[1])
        self.assertTrue(taskmail.group(self.st, m))
        self.assertFalse(taskmail.group(self.st, dict(m, sent_in=self.attempt - 1)))
        self.assertFalse(taskmail.group(self.st, dict(m, sent_for="d999")))
        for field in ("command", "urgent", "routing_note", "attachments", "about", "via_schedule"):
            self.assertFalse(taskmail.group(self.st, dict(m, **{field: True})), field)
        self.st["delegations"][self.did]["root"] = "m999"
        self.assertFalse(taskmail.group(self.st, m))

    def test_old_journal_keeps_the_old_single_write(self):
        rows = self.queue(False)
        self.assertNotIn("batch", self.msg(rows[0]))
        self.input(rows[0])
        self.assertEqual(self.sent(), rows[1:2])

    def test_another_worker_under_the_same_root_never_rides(self):
        self.start()
        self.launch("second")
        self.input(self.assign("second"))
        self.ev("turn.result", "desk", text="Awaiting the checks.")
        head = self.ev("message.received", to="desk", text="first", **by("job"))
        self.confirm(head)
        first = self.ev("message.received", to="desk", text="more", **by("job"))
        second = self.ev("message.received", to="desk", text="more", **by("second"))
        self.ev("turn.started", "desk", marker=head)
        self.assertEqual(self.sent(), [first])
        self.assertNotIn("batch", self.msg(first))
        self.assertEqual(self.msg(second)["state"], "queued")

    def test_a_partial_input_does_not_confirm_the_whole_attached_record(self):
        self.start()
        self.ev("turn.result", "desk", text="Awaiting review.")
        head = self.ev("message.received", to="desk", text="first", **by("job"))
        self.confirm(head)
        self.note("pending evidence")
        q = self.post("question", "Is review complete?")
        other = self.post("blocker", "A later blocker.")
        self.ev("turn.started", "desk", marker=head)
        first = self.input(q, read=False)
        self.assertIn("A later blocker.", first)
        self.ev("turn.started", "desk", marker=q)
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.assertEqual(self.sent(), [other])
        self.assertIn("pending evidence", self.input(other))


class Service(Fixture):
    def test_watch_does_not_weigh_an_addressed_request_behind_a_write_in_progress(self):
        from modules.watch.watch import Watcher
        self.start()
        first = self.ev("message.received", to="desk", text="first evidence", **by("job"))
        q = self.post("blocker", "A decision is required.")
        self.assertEqual(self.msg(q)["state"], "queued")
        calls = []
        watcher = Watcher.__new__(Watcher)
        watcher.state, watcher.state_dir, watcher.weighed, watcher.steps = self.st, self.dir, set(), {}
        watcher.urgent = lambda prompt: calls.append(prompt) or 0
        watcher.refresh = lambda now: None
        watcher.inject(self.events[-1]["ts"])
        self.assertEqual(len(calls), 0)
        self.confirm(first)
        self.assertEqual(self.sent(), [q])
        self.assertIn("A decision is required", self.input(q))

    def test_unconfirmed_reply_still_gets_the_model_check(self):
        self.start()
        self.ev("turn.result", "desk", text="Awaiting a report.")
        q = self.ev("message.received", to="desk", text="Need a review", wait_for_reply="review", **by("job"))
        self.input(q)
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={})
        a = self.ev("message.received", to="job", text="hold until reviewed", **by("desk"))
        self.confirm(a)
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text="The shipment is on hold until the review finishes.", engine="codex", turns=1)
        self.assertIn({"do": "recap", "session": "desk"}, self.actions)

    def test_verified_answer_and_continuing_work_give_the_next_step(self):
        self.start()
        self.ev("turn.result", "desk", text="Awaiting a report.")
        q = self.ev("message.received", to="desk", text="Need a review", wait_for_reply="review", **by("job"))
        self.input(q)
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={})
        a = self.ev("message.received", to="job", text="hold until reviewed", **by("desk"))
        self.input(a)
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text="The shipment is on `hold` until the review finishes.", engine="codex", turns=1)
        action, = [a for a in self.actions if a["do"] == "recap"]
        self.assertIn(self.did, action.get("prepared", ""))


class Cli(Fixture):
    def command(self, name, *args):
        import contextlib
        import io
        import os
        import runpy
        import subprocess
        import sys
        from unittest import mock
        import platforms
        from core import journal, perms, spool
        from tests.test_waiting import HUB

        def accepted(box, kind, target, data, **kw):
            self.assertEqual(os.path.realpath(box), os.path.realpath(os.path.join(self.dir, "spool")))
            self.ev(kind, target, **data)
            self.trail()

        out = io.StringIO()
        env = dict(HUB_STATE_DIR=self.dir, HUB_CONFIG_DIR=self.dir, HUB_SESSION=name)
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected client")), \
                mock.patch.object(journal, "load_state", side_effect=lambda path: self.st), \
                mock.patch.object(spool, "put", side_effect=accepted), \
                mock.patch.object(journal, "decided", side_effect=lambda *a, **k: (self.st["seq"], None)), \
                contextlib.redirect_stdout(out):
            runpy.run_path(HUB)["main"](list(args))
        return out.getvalue()

    def test_status_prints_the_current_session_list(self):
        self.start()
        text = self.command("desk", "status")
        self.assertIn(f"#{self.st['seq']}", text)
        self.assertIn("desk", text)
        self.assertIn("job", text)

    def test_status_json_returns_the_same_assignment(self):
        import json
        self.start()
        state = json.loads(self.command("desk", "status", "--json"))
        self.assertEqual(state["seq"], self.st["seq"])
        self.assertEqual(state["sessions"]["job"]["delegation"], self.did)

    def test_show_message_keeps_the_question_and_its_status(self):
        import os
        from core import journal
        self.start()
        mid = self.post("question", "Is the review complete?")
        log = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        for event in self.events:
            log.write(event)
        journal.save_state(self.dir, self.st)
        text = self.command("desk", "show", mid)
        self.assertIn("Is the review complete?", text)
        self.assertIn(f"question {mid}, {self.did}", text)
        self.assertIn("pending", text)

    def test_one_action_sends_and_records_and_a_retry_returns_the_original_id(self):
        self.start()
        progress = self.command("job", "task", "note", self.did, "Checking the pending report.")
        self.assertIn("No message sent", progress)
        self.assertIn("next work message", progress)
        self.assertFalse(self.sent())
        before = self.st["seq"]
        response = self.command("job", "send", "desk", "--ask", "--within", "15", "--record", "Can we proceed?")
        self.assertEqual(self.st["seq"], before + 1)
        self.assertIn("pending", response)
        self.assertIn("row verified", response)
        self.assertIn("read unconfirmed", response)
        q, = self.sent()
        self.input(q)
        response = self.command("desk", "send", "job", "--answer", q, "Hold for the review.")
        a, = self.sent("job")
        self.assertIn(a, response)
        self.input(a)
        response = self.command("desk", "send", "job", "--answer", q, "Hold for the review.")
        self.assertIn("already answered", response)
        self.assertIn(a, response)
        self.assertFalse(self.sent("job"))

    def test_no_silent_fallback_or_invalid_mix(self):
        self.start()
        before = self.st["seq"]
        for flags in (("--ask", "--fyi"), ("--blocker", "--now"), ("--within", "10"), ("--ask", "--blocker"),
                      ("--ask", "--within", "0"), ("--answer", "q1"), ("--record",), ("--ask", "--waiting", "ok")):
            with self.assertRaises(SystemExit):
                self.command("job", "send", "desk", "hold", *flags)
        self.assertEqual(self.st["seq"], before)
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, coord_actions=1, coord_dispatch=1)
        with self.assertRaises(SystemExit):
            self.command("job", "send", "desk", "--ask", "hold")
