"""Replay direct decisions through the real CLI and the daemon's buffered host."""
import copy

from core import reducer, taskrec
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by


class Fixture(mail.Fixture):
    command = mail.Cli.command

    def setUp(self):
        super().setUp()
        self.features = dict(coord_actions=1, coord_dispatch=1, coord_mail=1, task_dependencies=1)
        self.begin(version=3, **self.features, coord_decisions=1)
        self.tags = self.events[0]["data"]
        self.request = self.launch()
        self.brief = self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]

    def ask(self, record=True, **opts):
        q = self.post("question", "Is another pass allowed?", record=record, **opts)
        self.trail()
        return q

    def show(self, *args):
        return self.command("desk", "task", "show", self.did, *args)

    def waits(self):
        return set(self.st.get("decision_waits", {}))


class Decisions(Fixture):
    def test_explicit_wait_expires_on_its_own_cancellation(self):
        response = self.command("desk", "send", "job", "--about", self.did, "Additional facts",
                                "--waiting", "specific review")
        self.assertIn("waiting recorded", response)
        a, = self.sent("job")
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="stale")
        self.ev("message.cancel", a, **OWNER)
        self.assertFalse(self.waits())
        self.assertIn("stale", self.st["sessions"]["desk"]["waiting"])

    def test_plain_order_does_not_conceal_an_unanswered_addressed_question(self):
        q = self.ask(within=90)
        self.input(q)
        text = self.command("desk", "send", "job", "Additional evidence")
        self.assertIn("--answer " + q, text)
        self.assertNotIn("answer", self.msg(q))
        self.assertTrue(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))

    def test_cancelled_question_does_not_send_an_overdue_reminder(self):
        first = self.ev("message.received", to="desk", text="evidence", **by("job"))
        q = self.ask(within=60)
        self.assertEqual(self.msg(q)["state"], "queued")
        self.ev("message.cancel", q, **OWNER)
        self.confirm(first)
        self.assertFalse(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))
        self.ev("timer.fired", "mail:" + q, ts=self.events[-1]["ts"] + 120, attempt=0)
        self.assertFalse(any(m.get("overdue_for") == q for m in self.st["messages"].values()))

    def test_recovery_of_interrupted_write_on_restart_does_not_duplicate_a_letter(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Original decision.", record=True)
        self.snapshot()
        for _ in range(2):
            self.ev("core.started", **self.tags)
            self.trail()
            self.assertEqual(self.show("--full").count("Original decision."), 1)
            self.assertEqual(self.waits(), {a})
            self.assertEqual(self.msg(q)["answer"], a)
            self.assertEqual(sum(m.get("answer_to") == q for m in self.st["messages"].values()), 1)

    def test_explicit_clear_cannot_unbind_a_retry_from_its_original_recipient(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Private order")
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="stale")
        self.command("desk", "waiting", "--clear")
        self.assertFalse(self.waits())
        self.st["sessions"]["job"]["session_id"] = "replacement"
        self.ev("turn.result", "job", text="")
        self.assertEqual(self.msg(a)["state"], "failed")
        self.assertFalse(self.sent("job"))

    def test_retry_after_an_attempt_change_cannot_authorize_the_new_worker_turn(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Only this attempt.")
        self.input(a)
        self.ev("turn.result", "job", text="Initial review.")
        other = self.ev("message.received", to="job", text="retry", about=self.did, **by("desk"))
        self.input(other)
        repeat = self.command("desk", "send", "job", "--answer", q, "Only this attempt.")
        self.assertIn("previous attempt", repeat)
        self.assertNotIn("end this turn", repeat)
        self.assertNotIn(a, self.waits())
        self.assertFalse(self.sent("job"))

    def test_receipt_is_the_wait_in_the_live_contract_only(self):
        from core import delegations
        self.assertIn("already tracks", self.brief)
        self.assertNotIn("Asked another session", self.brief)
        self.assertIn("--record", self.brief)
        self.assertIn("already tracks", delegations.open_task(self.st, "job")[1])
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, **self.features)
        self.assertIn("Asked another session", delegations.open_task(self.st, "job")[1])
        self.assertNotIn("already tracks", delegations.open_task(self.st, "job")[1])

    def test_explicit_wait_and_addressed_deadline_both_survive_the_other_order(self):
        q = self.ask(within=90)
        second = self.input(q)
        self.assertIn("90s", second)
        response = self.command("desk", "send", "job", "--about", self.did, "Additional facts",
                                "--waiting", "specific review")
        self.assertIn("waiting recorded", response)
        self.assertIn("end this turn", response)
        a, = self.sent("job")
        self.input(a)
        self.assertEqual(self.waits(), {a})
        self.assertNotIn("answer", self.msg(q))
        self.assertTrue(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))
        b = self.answer(q, "One more pass.")
        self.input(b)
        self.assertEqual(self.st["sessions"]["desk"]["waiting"]["text"], "specific review")
        self.assertFalse(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))
        self.assertEqual(self.waits(), {a, b})

    def test_terminal_failure_reaches_setter_once_without_claiming_a_read(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Please wait.")
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="lost connection")
        self.ev("turn.result", "job", text="")
        for _ in range(5):
            if self.msg(a)["state"] != "typing":
                break
            self.ev("timer.fired", a, ts=self.msg(a)["deadline"], attempt=self.msg(a)["attempt"])
        self.assertEqual(self.msg(a)["state"], "failed")
        self.assertFalse(self.waits())
        self.assertNotIn("read_seq", self.msg(a))
        self.snapshot()
        self.ev("core.started", **self.tags)
        failed = [m for m in self.st["messages"].values() if m.get("failed_order") == a]
        self.assertEqual(len(failed), 1)
        self.assertEqual(failed[0]["session"], "desk")
        self.assertIn(a, failed[0]["text"])
        self.assertNotIn("Please wait.", failed[0]["text"])

    def test_replacing_recipient_cannot_deliver_queued_decision_to_new_session(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Specific permission")
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="stale")
        self.st["sessions"]["job"]["session_id"] = "replacement"
        self.ev("turn.result", "job", text="")
        self.assertEqual(self.msg(a)["state"], "failed")
        self.assertFalse(self.sent("job"))
        self.assertFalse(self.waits())

    def test_addressed_decision_is_one_event_and_retry_does_not_reopen_the_wait(self):
        q = self.ask(within=45)
        self.input(q)
        before = self.st["seq"]
        args = ("desk", "send", "job", "--answer", q, "--record", "Hold until reviewed.")
        text = self.command(*args)
        a, = self.sent("job")
        self.assertEqual(self.st["seq"], before + 1)
        self.assertEqual(self.waits(), {a})
        self.assertIn("row verified", text)
        self.assertIn("read unconfirmed", text)
        self.assertIn("end this turn", text)
        self.assertIn("No separate hub waiting", text)
        self.assertIn(f"request #{self.request}", text)
        self.assertIn("others none", text)
        self.assertFalse(any(t[1] == "mail:" + q for t in reducer.pending_timers(self.st)))
        self.input(a)
        self.note("review in progress")
        self.assertEqual(self.waits(), {a})
        self.assertIn(a, self.command("desk", "status"))
        m = self.post("blocker", "A new condition needs a decision.")
        self.input(m, read=False)
        self.assertEqual(self.waits(), {a})
        self.ev("turn.started", "desk", marker=m)
        self.assertFalse(self.waits())
        repeat = self.command(*args)
        self.assertIn("already answered", repeat)
        self.assertNotIn("end this turn", repeat)
        self.assertFalse(self.sent("job"))
        self.assertFalse(self.waits())
        self.assertEqual(self.show("--full").count("Hold until reviewed."), 1)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_plain_reply_and_parallel_explicit_wait_are_independent(self):
        mid = self.ev("message.received", to="desk", text="need details", **by("job"))
        self.input(mid)
        self.ev("message.received", to="worker", text="other review", wait_for_reply="other", **by("desk"))
        manual = copy.deepcopy(self.st["sessions"]["desk"]["waiting"])
        text = self.command("desk", "send", "job", "Use the supplied version.")
        a, = self.sent("job")
        self.assertIn("end this turn", text)
        self.assertIn("read unconfirmed", text)
        self.assertEqual(self.waits(), {a})
        self.input(a)
        out = self.ev("turn.result", "job", text="Reviewed material.") + "x1"
        self.assertFalse(self.waits())
        self.assertEqual(self.st["sessions"]["desk"]["waiting"], manual)
        self.assertIn("verify independently", self.input(out))
        self.assertNotIn("Use the supplied version.", self.show("--full"))
        self.assertNotIn("end this turn", self.command("desk", "send", "worker", "unrelated"))

    def test_two_workers_and_clear_only_end_their_own_watch(self):
        first = self.did
        self.launch("other")
        self.input(self.assign("other"))
        a = self.ev("message.received", to="job", about=first, text="keep working", **by("desk"))
        self.input(a)
        b = self.ev("message.received", to="other", about=self.did, text="second check", **by("desk"))
        self.input(b)
        self.assertEqual(self.waits(), {a, b})
        self.ev("turn.result", "job", text="complete")
        self.assertEqual(self.waits(), {b})
        self.command("desk", "waiting", "--clear")
        self.assertFalse(self.waits())
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")

    def test_rejection_late_answer_restart_and_rollback(self):
        q = self.ask(within=5)
        self.input(q)
        self.reject("desk", "job", "wrong", kind="answer", question=q, task=self.did, attempt=self.attempt - 1)
        self.assertFalse(self.waits())
        self.ev("timer.fired", "mail:" + q, ts=self.events[-1]["ts"] + 8, attempt=0)
        reminder, = self.sent("job")
        self.input(reminder)
        a = self.answer(q, "Late answer.")
        self.input(a)
        self.snapshot()
        self.ev("core.started", **self.tags)
        self.assertEqual(self.waits(), {a})
        self.assertEqual(self.msg(q)["answer"], a)
        self.assertNotIn("Late answer.", self.show("--full"))
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, **self.features)
        self.assertFalse(self.waits())
        self.ev("core.started", **self.tags)
        self.assertFalse(self.waits())
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_lost_write_and_owner_cancellation_do_not_claim_success(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Wait for more evidence.")
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="no host")
        self.assertEqual(self.msg(a)["state"], "queued")
        self.assertEqual(self.waits(), {a})
        self.ev("message.cancel", a, **OWNER)
        self.assertFalse(self.waits())
        self.assertEqual(self.msg(a)["state"], "failed")
        text = self.command("desk", "send", "job", "--answer", q, "Wait for more evidence.")
        self.assertIn("failed", text)
        self.assertNotIn("end this turn", text)
        self.assertFalse(self.waits())
        self.assertNotIn("read_seq", self.msg(a))


class Records(Fixture):
    def test_same_brief_version_from_launch_receipt_to_question_despite_executor_contract(self):
        from core import executors
        words = "Preserve the exact source"
        response = self.command("desk", "task", "run", "extra", words, "--work", "normal")
        version = "brief " + taskrec.fingerprint(words)
        self.assertIn(version, response)
        for kind, entity, data in executors.events_for(self.st, "extra", self.st["runs"]["extra"], "/w", None):
            self.ev(kind, entity, **data)
            self.trail()
        self.ev("session.started", "extra")
        assignment, = self.sent("extra")
        self.input(assignment)
        mail_id = self.ev("message.received", to="desk", text="New decision needed", **by("extra"))
        text = self.input(mail_id)
        self.assertIn(version, text)
        self.assertIn("all changes accounted for", text)

    def test_receipt_from_a_superseded_attempt_cannot_acknowledge_notes(self):
        self.note("pending report")
        q = self.ask()
        self.input(q, read=False)
        self.st["delegations"][self.did]["attempt_seq"] += 1
        self.ev("turn.started", "desk", marker=q)
        self.assertNotIn("progress_seen", self.st["delegations"][self.did])
        self.assertIn("pending report", self.show())

    def test_duplicate_row_never_verifies_the_workers_mail_receipt(self):
        q = self.ask()
        taskrec.note(self.dir, self.st, self.did, "job", q + " Is another pass allowed?")
        self.assertIn("row not confirmed", taskrec.mail_receipt(self.dir, self.msg(q)))

    def test_new_note_during_decision_is_in_the_receipt_and_is_not_consumed_as_read(self):
        q = self.ask()
        self.input(q)
        self.note("The second report is incomplete.")
        response = self.command("desk", "send", "job", "--answer", q, "--record", "Check the report.")
        self.assertIn("The second report is incomplete.", response)
        self.assertIn("The second report is incomplete.", self.show())
        self.assertNotIn("progress_seen", self.st["delegations"][self.did])

    def test_unverified_changes_are_not_an_invitation_to_finish_the_turn(self):
        q = self.ask()
        self.input(q)
        taskrec.note(self.dir, self.st, self.did, "visitor", "New evidence")
        receipt = self.command("desk", "send", "job", "--answer", q, "--record", "Check again.")
        self.assertIn("--full", receipt)
        self.assertNotIn("end this turn", receipt)
        self.assertIn("New evidence", self.show())

    def test_incomplete_board_never_rules_out_checking_other_assignments(self):
        for i in range(6):
            self.launch("check-" + str(i))
        q = self.ask()
        text = self.input(q)
        self.assertIn("hub task list", text)
        self.assertNotIn("No repeat status, list", text)

    def test_new_question_in_new_turn_keeps_the_last_order_and_actual_note(self):
        self.ev("turn.result", "desk", text="Awaiting the check.")
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Continue.", record=True)
        self.trail()
        self.input(a)
        self.ev("turn.result", "desk", text="Awaiting more evidence.")
        self.note("Supporting evidence")
        other = self.ask()
        text = self.input(other)
        self.assertIn("Supporting evidence", text)
        self.assertIn(a + " to job (read at #", text)
        self.assertIn(a + " to job (read at #", self.show())
        self.assertIn("all changes accounted for", text)

    def test_queued_launch_cannot_prove_a_brief_other_than_the_one_requested(self):
        self.launch("other")
        self.ev("session.requested", "other", executor=True, raised_by="desk", cwd="/w", session_id="s-other")
        mid = self.ev("delegation.created", session="other", for_session="desk", context="another assignment",
                      **by("desk"))
        self.trail()
        self.ev("session.started", "other")
        self.input(mid)
        q = self.ev("message.received", to="desk", text="Is this the right task?", **by("other"))
        text = self.input(q)
        self.assertNotIn("all changes accounted for", text)
        self.assertIn("--full", text)

    def test_recorded_decision_can_repair_a_missing_projection_on_identical_retry(self):
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Keep working", record=True)
        # The journal survived a crash before the task_note projection ran.
        self.snapshot()
        self.assertNotIn(a, self.show("--full"))
        args = ("desk", "send", "job", "--answer", q, "--record", "Keep working")
        text = self.command(*args)
        self.assertIn("row verified", text)
        self.assertFalse(self.sent("job"))
        self.command(*args)
        self.assertEqual(self.show("--full").count("Keep working"), 1)
        self.assertEqual(self.waits(), {a})

    def test_confirmed_input_identifies_assignment_and_replaces_repeat_reads(self):
        q = self.ask()
        first = self.input(q, read=False)
        self.assertIn("check the report", self.show())
        self.ev("turn.started", "desk", marker=q)
        self.assertIn(f"request #{self.request}", first)
        self.assertIn(f"attempt #{self.attempt}", first)
        self.assertIn("all changes accounted for", first)
        self.assertNotIn("Full record via", first)
        self.assertIn("task list", first)
        self.assertIn("No separate hub waiting", first)
        self.assertIn("--answer " + q, first)
        unchanged = self.show()
        self.assertIn("unchanged since " + q, unchanged)
        self.assertIn(f"{self.did} working", unchanged)
        self.assertNotIn("check the report", unchanged)
        self.assertIn("check the report", self.show("--full"))
        self.assertIn(self.did, self.command("desk", "task", "list", "--all"))
        self.note("Found a new condition.")
        changed = self.show()
        self.assertIn("since " + q, changed)
        self.assertIn("Found a new condition.", changed)
        self.assertNotIn("Is another pass allowed?", changed)
        self.assertIn("Found a new condition.", self.show())
        a = self.answer(q, "Check the details.", record=True)
        self.trail()
        self.input(a)
        second = self.ask()
        text = self.input(second)
        self.assertIn("since " + q, text)
        self.assertIn(a, text)
        self.assertIn("Found a new condition.", text)
        self.assertIn("unchanged since " + second, self.show())

    def test_edits_unknown_version_context_or_rights_restore_full_record(self):
        q = self.ask()
        self.input(q)
        self.assertIn("unchanged", self.show())
        saved = copy.deepcopy(self.st)
        for field in ("attempt", "unknown", "session", "role", "worker", "epoch"):
            self.st = copy.deepcopy(saved)
            d, sessions = self.st["delegations"][self.did], self.st["sessions"]
            if field == "attempt":
                d["attempt_seq"] += 1
            elif field == "unknown":
                d["card_read"].pop("sha")
            elif field == "session":
                sessions["desk"]["session_id"] = "new"
            elif field == "role":
                sessions["desk"]["kind"] = "session"
            elif field == "worker":
                sessions["job"]["session_id"] = "new"
            else:
                self.ev("session.compacted", "desk", ok=True, after=50)
            self.assertIn("check the report", self.show(), field)
        self.st = saved
        card = taskrec.read(self.dir, self.st, self.did)
        taskrec.set_task(self.dir, self.st, self.did, "Changed requirements", taskrec.fingerprint(card))
        self.assertIn("Changed requirements", self.show())
        text = self.input(self.ask())
        self.assertIn("brief changed", text)
        self.assertNotIn("all changes accounted for", text)
        self.assertIn("--full", text)

    def test_unknown_rows_or_duplicate_record_are_not_evidence(self):
        q = self.ask()
        taskrec.note(self.dir, self.st, self.did, "job", q + " Is another pass allowed?")
        text = self.input(q)
        self.assertNotIn("all changes accounted for", text)
        self.assertIn("check the report", self.show())
        taskrec.note(self.dir, self.st, self.did, "visitor", "More facts")
        self.assertIn("More facts", self.show())
        self.assertIn("check the report", self.show())

    def test_missing_row_or_file_cannot_turn_into_a_verified_receipt(self):
        q = self.post("question", "Missing row", record=True)
        text = self.input(q)
        self.assertNotIn("all changes accounted for", text)
        self.assertIn("--full", text)
        with open(taskrec.path(self.dir, self.did), "w", encoding="utf-8") as f:
            f.write("invalid")
        args = ("desk", "send", "job", "--answer", q, "--record", "Keep investigating.")
        reply = self.command(*args)
        self.assertIn("row not confirmed", reply)
        self.assertNotIn("end this turn", reply)
        self.assertNotIn("all changes accounted for", reply)
