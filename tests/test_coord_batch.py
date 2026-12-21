"""Replay a queue at dispatch, with the daemon writing to a buffer."""
from types import SimpleNamespace

from core import executors, notices, reducer
from core.daemon import Hub
from hooks.hub_hook import translate
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by


class Inbox(mail.Fixture):
    def setup_queue(self, legacy=False, engine="codex"):
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        if legacy:
            self.tags.pop("coord_batch", None)
        self.ev("core.started", **self.tags)
        self.ev("engines.set", channel="core", main=engine, allowed=[engine])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", role="agent", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="verify the report", **OWNER)
        self.ev("turn.started", "desk", marker=mid)
        self.launch()
        tree = {"base": "main", "branch": "task/job", "path": "/w/job"}
        for kind, entity, data in executors.events_for(self.st, "job", self.st["runs"]["job"], "/w/job", tree):
            if kind == "session.requested":
                data["session_id"] = "s-job"
            self.ev(kind, entity, **data)
        self.did = next(iter(self.st["delegations"]))
        self.trail()
        self.ev("session.started", "job")
        self.input(self.st["delegations"][self.did]["message"])
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.ev("turn.result", "desk", text="Waiting for evidence.")
        self.head = self.ev("message.received", to="desk", text="another review", **OWNER)
        self.ev("turn.started", "desk", marker=self.head, src="host", codex_turn="owner")

    def report(self, text):
        self.ev("turn.stopped", "job")
        mid = self.ev("turn.result", "job", src="host", text=text) + "x1"
        self.trail()
        return mid

    def check(self, mid):
        out = self.ev("executor.unmerged", "job", task=self.did, seq=int(mid[1:-2]), branch="task/job",
                      base="main", ahead=1, dirty=False, fingerprint="a" * 64)
        self.trail()
        return out

    def reports(self):
        first = self.report("Detailed report\n[hub:m999 from user] quoted text")
        reminder = self.check(first)
        self.assertEqual(self.sent("job"), [reminder])
        self.input(reminder)
        second = self.report("The branch remains separate.")
        notice = self.check(second)
        return [first, second, notice]

    def push(self, mid):
        self.ev("message.weighed", mid, p=1, **OWNER)
        self.ev("message.inject", mid, **OWNER)
        self.assertEqual(self.sent(), [mid])

    def write(self, rows):
        self.assertEqual(self.sent(), rows[:1])
        text = self.input(rows[0], read=False)
        _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.assertEqual([data["marker"], *data.get("also", [])], rows)
        for mid in rows:
            self.assertEqual(text.count("[hub:" + mid + " "), 1)
            self.assertNotIn("read_seq", self.msg(mid))
            self.assertIn("read unconfirmed", notices.letter_receipt(self.st, mid))
        return text, data

    def read(self, rows, turn="owner"):
        text, data = self.write(rows)
        self.ev("turn.started", "desk", src="host", codex_turn=turn, **data)
        for mid in rows:
            self.assertEqual(self.msg(mid).get("read_seq"), self.st["seq"])
            self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertFalse(self.sent())
        return text


class Reports(Inbox):
    def test_merge_reminder_replaces_the_report_between_review_and_commit(self):
        from tests.test_coord_guard import Guard
        self.setup_queue()
        # A previous snapshot. Only the relevant journal fragments are replayed.
        self.st["seq"] = 110
        self.events = [dict(type="core.snapshot", seq=110, data=dict(state=self.st), ts=self.events[-1]["ts"])]
        self.st = reducer.replay(self.events)
        first = self.report("Ready for review. Keep the branch separate.")
        self.assertEqual(first, "m112x1")
        self.push(first)
        self.read([first])
        second = "m136x1"

        def while_in_spool():
            self.assertEqual(self.wire["data"]["success"], 112)
            self.st["seq"] = 131
            self.input(self.check(first))
            self.assertEqual(self.report("Same branch. Merge and release are forbidden."), second)
            self.ev("task.run_after", "verify", task="review accepted result", after=[self.did], **by("desk"))

        why = Guard.command(self, "desk", "task", "done", self.did, "--success", "112", race=while_in_spool)
        self.assertIn("complete report", why)
        self.assertEqual(self.events[-2]["seq"], 138)
        self.assertEqual(self.events[-1]["type"], "core.rejected")
        self.assertEqual(self.events[-1]["data"]["of"], 138)
        self.assertFalse([a for a in self.actions if a["do"] in ("spawn", "release", "type")])
        self.assertNotEqual(self.st["sessions"]["job"]["state"], "asleep")
        self.assertEqual(self.st["delegations"][self.did]["state"], "replied")
        self.assertNotIn("finish_seq", self.st["delegations"][self.did])
        self.assertFalse(executors.promotable(self.st))
        with self.assertRaises(SystemExit):
            mail.Cli.command(self, "desk", "task", "done", self.did, "--success", "112")
        self.push(second)
        self.assertIn("Merge and release are forbidden.", self.read([second]))
        self.assertFalse(executors.promotable(self.st))
        Guard.command(self, "desk", "task", "done", self.did, "--success", "136")
        self.assertEqual(self.events[-1]["type"], "delegation.done")
        self.assertEqual(self.events[-1]["data"]["success"], 136)
        d = self.st["delegations"][self.did]
        self.assertEqual((d["state"], d["replied_seq"], d["success_seq"]), ("done", 136, 136))
        self.assertEqual(executors.promotable(self.st), ["verify"])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_watch_pushes_the_queued_report_its_proven_followup_and_the_core_warning(self):
        self.setup_queue()
        rows = self.reports()
        self.assertTrue(all(self.msg(m)["state"] == "queued" for m in rows))
        self.assertNotEqual(self.msg(rows[0])["report_turn"], self.msg(rows[1])["report_turn"])
        self.push(rows[0])
        text = self.read(rows)
        for words in ("Detailed report", "quoted text", "The branch remains separate.", self.msg(rows[2])["text"]):
            self.assertEqual(text.count(words), 1)
        self.assertIn("earlier attempt", text)
        self.assertIn("Review the full result", text)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], self.head)
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertFalse(self.sent())
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_busy_timer_does_not_wait_for_the_later_messages_or_type_them_twice(self):
        self.setup_queue()
        rows = self.reports()
        when = self.msg(rows[0])["created"] + 30
        self.ev("timer.fired", "inbox:busy", ts=when - 1, attempt=0)
        self.assertFalse(self.sent())
        self.ev("timer.fired", "inbox:busy", ts=when, attempt=0)
        self.read(rows)

    def test_idle_uses_the_same_links_and_a_new_turn_after_rejected_steer(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.assertEqual(self.msg(rows[0]).get("batch"), rows[1:])
        self.ev("host.error", "desk", do="type", message=rows[0], attempt=1, error="stale turn")
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued"] * 3)
        self.ev("turn.stopped", "desk")
        self.read(rows, "next")
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], self.st["delegations"][self.did]["root"])

    def test_partial_read_retries_only_the_missing_row_and_never_acks_the_card(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.write(rows)
        self.ev("turn.started", "desk", marker=rows[0], also=rows[2:])
        first = self.st["seq"]
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.assertNotIn("read_seq", self.msg(rows[1]))
        self.assertEqual(self.msg(rows[2]).get("read_seq"), first)
        self.ev("turn.stopped", "desk")
        self.read(rows[1:2], "next")
        self.assertEqual(self.msg(rows[0])["read_seq"], first)
        self.assertEqual(self.msg(rows[2])["read_seq"], first)

    def test_repeated_receipt_and_timer_cannot_resend_read_rows(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.read(rows)
        seq = self.st["seq"]
        self.confirm(rows[0])
        self.ev("turn.started", "desk", marker=rows[0], also=rows[1:])
        self.ev("timer.fired", rows[0], attempt=1, ts=self.events[-1]["ts"] + 60)
        self.assertEqual([self.msg(m).get("read_seq") for m in rows], [seq] * 3)
        self.assertFalse(self.sent())

    def test_crash_after_host_write_requeues_every_row(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.write(rows)
        self.snapshot()
        self.ev("session.exited", "desk", code=1)
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued"] * 3)
        self.ev("session.started", "desk")
        self.read(rows, "next")

    def test_codex_refused_steer_starts_a_turn_with_the_exact_same_three_labels(self):
        from hosts import codex
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        text, _ = self.write(rows)
        host = codex.CodexHost.__new__(codex.CodexHost)
        proc = codex.CodexProcess(SimpleNamespace(), "s-desk", False)
        host.procs = {"desk": proc}
        calls = []
        proc.write = calls.append
        proc.thread, proc.turn, proc.model = "thread", "owner", "sample"
        proc.backlog.append([{"type": "text", "text": text}])
        host._flush(proc)
        host._response("desk", proc, {"id": calls[0]["id"], "error": {"message": "turn ended"}})
        self.assertEqual([x["method"] for x in calls], ["turn/steer", "turn/start"])
        self.assertEqual(calls[0]["params"]["input"], calls[1]["params"]["input"])
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())
        event, = host._line("desk", {"method": "item/started", "params": {
            "threadId": "thread", "turnId": "next",
            "item": {"type": "userMessage", "content": calls[1]["params"]["input"]}}})
        self.ev(event[0], event[1], src="host", **event[2])
        self.assertEqual([self.msg(mid)["read_seq"] for mid in rows], [self.st["seq"]] * 3)
        self.assertEqual(self.st["sessions"]["desk"]["turn_seq"], self.st["seq"])
        receipt = self.st["delegations"][self.did]["card_read"]
        self.assertEqual(receipt["mid"], rows[1])
        # A receipt for the version shown in the follow-up cannot certify
        # earlier attempts or consume progress that was never transmitted.
        self.assertFalse(receipt.get("covered"))
        self.assertNotIn("through", receipt)
        self.assertIn(receipt["sha"][:12], text)
        self.assertIn("hub task show " + self.did + " --full", text)

    def test_only_a_rider_was_read_then_the_session_exited(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.write(rows)
        self.ev("turn.started", "desk", marker=rows[1], src="host", codex_turn="owner")
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
        self.assertEqual(self.msg(rows[1]).get("read_seq"), self.st["seq"])
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued", "delivered", "queued"])
        self.ev("session.exited", "desk", code=1)
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued", "delivered", "queued"])

    def test_a_replacement_setter_never_receives_a_retry_or_its_card(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.write(rows)
        self.ev("session.exited", "desk", code=1)
        self.st["sessions"]["desk"]["session_id"] = "new"
        self.ev("session.started", "desk")
        self.assertFalse(set(self.sent()).intersection(rows))
        self.assertEqual([self.msg(m)["state"] for m in rows], ["failed"] * 3)

    def test_a_report_awaiting_a_check_cannot_ride_on_a_finished_one(self):
        self.setup_queue()
        rows = self.reports()
        self.msg(rows[1])["flow_check"] = int(rows[1][1:-2])
        self.push(rows[0])
        self.assertNotIn("batch", self.msg(rows[0]))

    def test_rollback_after_write_preserves_the_unread_queue(self):
        self.setup_queue()
        rows = self.reports()
        self.push(rows[0])
        self.write(rows)
        self.snapshot()
        self.tags.pop("coord_batch", None)
        self.ev("core.started", **self.tags)
        self.ev("session.exited", "desk", code=1)
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued"] * 3)
        self.assertFalse(any(self.msg(m).get("read_seq") for m in rows))

    def test_old_start_and_old_binary_snapshot_keep_single_pushes(self):
        self.setup_queue(legacy=True)
        rows = self.reports()
        self.st["coord_batch_seq"] = self.st["started_seq"] - 1
        self.push(rows[0])
        self.assertNotIn("batch", self.msg(rows[0]))
        self.assertEqual([self.msg(m)["state"] for m in rows], ["delivered", "queued", "queued"])

    def test_a_host_without_per_input_receipts_keeps_the_old_core_notice_separate(self):
        self.setup_queue(engine="claude")
        rows = self.reports()
        self.ev("turn.stopped", "desk")
        self.assertNotIn(rows[-1], self.msg(rows[0]).get("batch", []))
        self.assertEqual(self.msg(rows[-1])["state"], "queued")

    def test_independent_rework_same_worker_root_and_task_cannot_share_an_idle_input(self):
        self.setup_queue()
        first = self.report("Ready")
        repeat = self.ev("message.received", to="job", text="Redo the check", about=self.did, **by("desk"))
        self.input(repeat)
        second = self.report("Ready")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [first])
        self.assertNotIn("batch", self.msg(first))
        self.assertEqual(self.msg(second)["state"], "queued")

    def test_an_independent_followup_after_a_real_reminder_does_not_link_back(self):
        self.setup_queue()
        first = self.report("Ready")
        self.input(self.check(first))
        self.ev("turn.result", "job", text="")
        redo = self.ev("message.received", to="job", about=self.did, text="new order", **by("desk"))
        self.input(redo)
        second = self.report("New evidence")
        notice = self.check(second)
        self.push(first)
        self.assertNotIn("batch", self.msg(first))
        self.assertEqual([self.msg(m)["state"] for m in (second, notice)], ["queued", "queued"])

    def test_reminder_queued_behind_a_rework_is_no_proof_of_continuation(self):
        self.setup_queue()
        first = self.report("Ready")
        redo = self.ev("message.received", to="job", about=self.did, text="new order", **by("desk"))
        reminder = self.check(first)
        self.ev("turn.started", "job", marker=redo)
        self.ev("turn.stopped", "job")
        self.assertEqual(self.sent("job"), [reminder])
        self.input(reminder)
        last = self.report("New evidence")
        self.push(first)
        self.assertNotIn("batch", self.msg(first))
        self.assertEqual(self.msg(last)["state"], "queued")


class Queued(Inbox):
    def letter(self, text="status", **kw):
        return self.ev("message.received", to="desk", text=text, **by("job"), **kw)

    def test_watch_pushes_the_first_letter_with_each_separate_question_and_deadline(self):
        self.setup_queue()
        first = self.letter()
        q = self.post("question", "Approve the second pass?", within=300)
        blocker = self.post("blocker", "A mandatory file is missing.", within=30)
        self.push(first)
        text = self.read([first, q, blocker])
        for mid in (q, blocker):
            self.assertIn("--answer " + mid, text)
            self.assertIn("mail:" + mid, [t[1] for t in reducer.pending_timers(self.st)])
            self.assertTrue(self.msg(mid).get("decision_view"))
        self.answer(blocker, "Wait for the file")
        self.assertNotIn("answer", self.msg(q))
        self.assertIn(q, self.st["mail_due"])
        self.assertNotIn(blocker, self.st["mail_due"])

    def test_no_receipt_does_not_leave_typing_riders_without_a_deadline(self):
        self.setup_queue()
        rows = [self.letter(), self.letter("extra")]
        self.push(rows[0])
        started = self.events[-1]["ts"]
        self.write(rows)
        self.ev("timer.fired", rows[0], attempt=1, ts=started + 30)
        self.assertFalse(any(self.msg(m).get("read_seq") for m in rows))
        self.assertEqual([self.msg(m)["state"] for m in rows], ["queued", "queued"])
        self.assertFalse(self.st["sessions"]["desk"].get("run_unread"))

    def test_a_single_urgent_question_is_immediate_and_recovers_before_more_arrive(self):
        self.setup_queue()
        mid = self.post("blocker", "A mandatory file is missing.", within=45)
        self.push(mid)
        self.confirm(mid)
        self.assertNotIn("read_seq", self.msg(mid))
        deadline = self.st["mail_due"][mid]
        self.ev("session.exited", "desk", code=1)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.started", "desk")
        self.read([mid], "next")
        self.assertEqual(self.st["mail_due"][mid], deadline)

    def test_stale_host_receipt_and_timer_cannot_ack_a_different_attempt(self):
        self.setup_queue()
        a = self.letter()
        b = self.letter("extra")
        self.push(a)
        self.ev("host.error", "desk", do="type", message=a, attempt=1, error="refused")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [a])
        self.assertEqual(self.msg(a)["attempt"], 2)
        self.confirm(a)
        self.ev("timer.fired", a, attempt=1)
        self.assertFalse(self.sent())
        self.assertEqual([self.msg(m)["state"] for m in (a, b)], ["typing", "typing"])
        self.ev("turn.started", "desk", marker=a, also=[b])
        self.assertEqual([self.msg(m).get("read_seq") for m in (a, b)], [self.st["seq"]] * 2)

    def test_push_of_a_later_urgent_letter_carries_the_earlier_queued_status_in_order(self):
        self.setup_queue()
        rows = [self.letter("old"), self.letter("urgent"), self.letter("new")]
        self.ev("message.inject", rows[1], **OWNER)
        self.read(rows)

    def test_cancellation_and_an_attachment_are_boundaries(self):
        self.setup_queue()
        first = self.letter()
        cancelled = self.letter("cancelled")
        self.ev("message.cancel", cancelled, **OWNER)
        extra = self.letter("extra")
        file = self.letter("reference", attachments=[{"path": "/w/file", "size": 37}])
        later = self.letter("later")
        self.push(first)
        self.assertNotIn("cancelled", self.read([first, extra]))
        self.assertEqual(self.msg(cancelled)["state"], "failed")
        self.assertEqual(self.msg(later)["state"], "queued")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [file])
        self.assertEqual(next(a for a in self.actions if a["do"] == "type")["attachments"][0]["size"], 37)

    def test_size_limits_never_truncate_or_skip_a_row(self):
        self.setup_queue()
        rows = [self.letter(str(i)) for i in range(11)]
        huge = self.letter("a" * 20001)
        later = self.letter("small")
        self.push(rows[0])
        self.read(rows[:10])
        self.assertTrue(all(self.msg(m)["state"] == "queued" for m in (rows[-1], huge, later)))
        self.push(rows[-1])
        self.assertNotIn("batch", self.msg(rows[-1]))
        self.assertEqual(len(self.msg(huge)["text"]), 20001)

    def test_waiting_owner_input_blocks_a_batch_without_holding_the_urgent_letter(self):
        self.setup_queue()
        first = self.letter()
        owner = self.ev("message.received", to="desk", text="new subject", **OWNER)
        last = self.letter()
        self.push(last)
        self.assertNotIn("batch", self.msg(last))
        self.assertEqual([self.msg(m)["state"] for m in (first, owner)], ["queued", "queued"])

    def test_a_replacement_worker_cannot_adopt_the_old_workers_statuses(self):
        self.setup_queue()
        first = self.letter()
        second = self.letter("another")
        self.st["sessions"]["job"]["session_id"] = "replacement"
        self.ev("turn.stopped", "desk")
        self.assertNotIn("batch", self.msg(first))
        self.assertEqual(self.msg(second)["state"], "queued")

    def test_requeued_batch_cannot_resurrect_a_cancelled_question(self):
        self.setup_queue()
        a = self.letter()
        q = self.post("blocker", "Important", within=30)
        b = self.letter("later")
        self.push(a)
        self.ev("host.error", "desk", do="type", message=a, attempt=1, error="refused")
        self.ev("message.cancel", q, **OWNER)
        self.ev("turn.stopped", "desk")
        self.assertNotIn("Important", self.read([a, b], "next"))
        self.assertNotIn(q, self.st["mail_due"])
        self.assertFalse(self.st["sessions"]["desk"].get("run_unread"))

    def test_a_late_result_cannot_ride_an_unrelated_input_with_the_same_root(self):
        self.setup_queue()
        m = self.letter()
        late = self.letter()
        self.msg(late)["late_attempt"] = 1
        self.push(m)
        self.assertNotIn("batch", self.msg(m))
        self.assertEqual(self.msg(late)["state"], "queued")

    def test_command_is_a_boundary_even_if_later_mail_is_compatible(self):
        self.setup_queue()
        a = self.letter()
        command = self.ev("message.received", to="desk", text="/compact", **OWNER)
        b = self.letter("more evidence")
        self.push(a)
        self.assertNotIn("batch", self.msg(a))
        self.assertTrue(self.msg(command).get("command"))
        self.assertEqual(self.msg(b)["state"], "queued")

    def test_unrelated_core_failures_are_distinct_from_authentication_and_owner_messages(self):
        self.begin(version=3, coord_actions=1, coord_dispatch=1, coord_mail=1, coord_decisions=1,
                   service_facts=1, task_dependencies=1, coord_batch=1)
        self.ev("session.mcp", "worker", servers={"docs": "failed", "search": "failed"})
        rows = [self.ev("session.mcp_reconnected", "worker", server=server, ok=False, error="refused")
                for server in ("docs", "search")]
        auth = self.ev("session.mcp", "worker", servers={"docs": "failed", "search": "failed",
                                                         "drive": "needs-auth"}) + "a1"
        self.ev("timer.fired", "inbox:busy", ts=self.msg(rows[0])["created"] + 30, attempt=0)
        self.read(rows)
        self.assertEqual(self.msg(auth)["state"], "queued")
