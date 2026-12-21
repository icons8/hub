"""Both coordination paths on the daemon's actual feature set, without processes."""
import copy
from types import SimpleNamespace

from core import executors, hubrun, notices, reducer, taskrec
from core.daemon import Hub
from tests import test_task_mail as mail, test_service_facts as service
from tests.test_core_notices import OWNER, by


class Combined(mail.Fixture):
    command = mail.Cli.command

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        self.ev("core.started", **self.tags)
        self.assertTrue(notices.dependencies(self.st))
        self.assertTrue(notices.mail(self.st))
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", role="agent", **OWNER)
        self.ev("session.started", "desk")
        root = self.ev("message.received", to="desk", text="verify the report", **OWNER)
        self.ev("turn.started", "desk", marker=root)
        self.launch()
        self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]

    def after(self, name="check"):
        self.ev("task.run_after", name, task="process accepted output", after=[self.did], **by("desk"))

    def test_worker_still_waits_for_a_subtask_reply_after_three_minutes(self):
        self.ev("session.requested", "docs", cwd="/w", session_id="s-docs", **OWNER)
        self.ev("session.started", "docs")
        child = self.ev("delegation.created", session="docs", for_session="job", context="verify", **by("job"))
        self.ev("turn.started", "docs", marker=child)
        self.ev("session.waiting", "job", text="docs review", **by("job"))
        self.ev("turn.result", "job", text="Submitted the draft.")
        now = self.events[-1]["ts"] + 180
        self.assertTrue(executors.awaits(self.st, "job", self.st["sessions"]["job"], now))
        self.assertNotIn(("sleep", "job"), executors.retiring(self.st, now))
        self.ev("turn.result", "docs", ts=now, text="Verification finished.")
        reply, = self.sent("job")
        self.assertIn("Verification finished.", self.msg(reply)["text"])
        self.assertFalse(self.sent("desk"))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_new_start_keeps_fyi_aside_both_busy_and_idle(self):
        for idle in (False, True):
            if idle:
                self.ev("turn.result", "desk", text="Review requested.")
            text = "Archive ready" if idle else "Archiving"
            mid = self.ev("message.received", to="desk", text=text, fyi=True, **by("job"))
            self.assertEqual(self.msg(mid)["state"], "aside")
            repeat = self.ev("message.received", to="desk", text=text, fyi=True, **by("job"))
            self.assertEqual(self.msg(repeat)["merged_into"], mid)
            self.assertFalse(self.sent("desk"))
            self.assertFalse(any(m.get("fyi_auto") for m in self.st["messages"].values()))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_public_start_replays_run_outcomes_without_enabling_local_task_mail(self):
        self.ev("core.started", task_about=2, ran_told=1, tools_self=1, bus_verbatim=1)
        self.assertTrue(notices.run_delivery(self.st))
        self.assertFalse(notices.mail(self.st))
        self.assertFalse(notices.dependencies(self.st))
        self.assertFalse(notices.fyi_delivery(self.st))
        self.ev("owner.settings", compact_main_min=300000, compact_after=240)
        self.assertNotIn("compact_after", self.st["owner"])
        self.snapshot()
        self.assertTrue(notices.run_delivery(self.st))
        self.ev("core.started")
        self.assertFalse(notices.run_delivery(self.st))
        self.ev("core.started", **self.tags)
        self.assertTrue(notices.run_delivery(self.st))
        self.assertTrue(notices.mail(self.st))
        self.assertTrue(notices.dependencies(self.st))
        self.assertFalse(notices.fyi_delivery(self.st))
        self.ev("owner.settings", compact_main_min=300000, compact_after=240)
        self.assertNotIn("compact_after", self.st["owner"])

    def run_job(self):
        marker = self.ev("run.requested", "job", command="check", cwd="/w", until_at=2000, **by("job"))
        rid = "run" + marker[1:]
        self.ev("core.run_started", rid, how="unit")
        return rid

    def result(self, text):
        mid = self.ev("turn.result", "job", text=text)
        return int(mid[1:])

    def test_interrupted_launch_notifications_have_distinct_ids_and_replay_once(self):
        seq = self.result("verified source")
        self.input(f"m{seq}x1")
        self.ev("delegation.done", self.did, success=seq, **by("desk"))
        for name in ("next-a", "next-b"):
            self.after(name)
            self.ev("task.run_ready", name, channel="core")
            run = self.st["runs"][name]
            kind, target, data = executors.events_for(self.st, name, run, "/w", None)[0]
            self.ev(kind, target, **data)
        self.snapshot()
        cut = dict(seq=self.st["seq"], type="core.snapshot", data={"state": self.st})
        self.st = reducer.replay([cut])
        previous = len(self.events)
        self.ev("core.started", **self.tags)
        self.ev("core.started", **self.tags)
        notes = [m for m in self.st["messages"].values() if "assignment was interrupted" in m["text"]]
        self.assertEqual(len({m["id"] for m in notes}), 2)
        for name in ("next-a", "next-b"):
            self.assertEqual(sum(name in m["text"] and m["session"] == "desk" for m in notes), 1)
            self.assertNotIn("task_dispatch", self.st["sessions"][name])
        self.assertEqual(reducer.replay([cut] + self.events[previous:]), self.st)

    def test_cli_must_not_approve_an_unread_replacement_report(self):
        first = self.result("original report")
        self.input(f"m{first}x1")
        redo = self.ev("message.received", to="job", text="update the report", about=self.did, **by("desk"))
        self.input(redo)
        self.after()
        second = self.result("changed facts, review again")
        self.assertNotEqual(first, second)
        self.assertFalse(executors.promotable(self.st))
        with self.assertRaises(SystemExit):
            self.command("desk", "task", "done", self.did, "--success")
        self.assertFalse(executors.promotable(self.st))
        self.assertNotIn("success_seq", self.st["delegations"][self.did])
        with self.assertRaises(SystemExit):
            self.command("desk", "task", "done", self.did, "--success", str(first))
        # A report can change after the CLI has run but before the daemon accepts its event.
        _, actions, why = reducer.reduce(self.st, dict(type="delegation.done", entity=self.did, src="session",
                                                     seq=self.st["seq"] + 1, ts=1150, data=dict(success=first, **by("desk"))))
        self.assertIn("complete report", str(why))
        self.assertFalse(actions)
        report = self.input(f"m{second}x1")
        self.assertIn(f"--success {second}", report)
        self.command("desk", "task", "done", self.did, "--success", str(second))
        self.assertEqual(executors.promotable(self.st), ["check"])

    def test_dependency_added_after_delivery_names_the_report_to_review(self):
        seq = self.result("source checked")
        self.input(f"m{seq}x1")
        self.after()
        self.assertIn(f"report {seq}", self.st["runs"]["check"]["why"])
        self.assertFalse(executors.promotable(self.st))
        self.command("desk", "task", "done", self.did)
        self.assertFalse(executors.promotable(self.st))

    def test_unanswered_question_and_command_keep_the_same_attempt_on_resumption(self):
        self.after()
        rid = self.run_job()
        question = self.post("question", "Approve the method?")
        self.input(question)
        self.result("Awaiting the check")
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")
        answer = self.answer(question, "Approved for review.")
        self.input(answer)
        self.assertEqual(hubrun.attempt(self.st["delegations"][self.did]), self.attempt)
        self.result("Decision received. Command still running.")
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")
        self.assertFalse(executors.promotable(self.st))
        end = self.ev("core.run_ended", rid, reason="exit", code=0)
        self.assertNotIn("late_run", self.msg(end))
        self.input(end)
        seq = self.result("Checks passed against the source")
        self.input(f"m{seq}x1")
        self.assertFalse(executors.promotable(self.st))
        self.command("desk", "task", "done", self.did, "--success", str(seq))
        self.assertEqual(executors.promotable(self.st), ["check"])

    def test_command_finishing_first_does_not_invalidate_the_pending_question(self):
        rid = self.run_job()
        question = self.post("blocker", "A mandatory file is missing.")
        self.input(question)
        self.result("Waiting for work")
        end = self.ev("core.run_ended", rid, reason="exit", code=0)
        self.input(end)
        answer = self.answer(question, "Do not ship.")
        self.assertIn("Do not ship.", self.input(answer))
        self.assertEqual(self.msg(question)["answer"], answer)

    def test_late_command_and_old_receipt_cannot_close_a_replacement_attempt(self):
        self.after()
        rid = self.run_job()
        self.result("awaiting the check")
        redo = self.ev("message.received", to="job", text="start again", about=self.did, **by("desk"))
        self.input(redo)
        attempt = self.st["delegations"][self.did]["attempt_seq"]
        end = self.ev("core.run_ended", rid, reason="exit", code=0)
        self.assertTrue(self.msg(end)["late_run"])
        self.assertFalse(self.msg(end).get("injected"))
        self.result("")
        self.input(end)
        self.result("old command succeeded")
        d = self.st["delegations"][self.did]
        self.assertEqual(d["state"], "working")
        self.assertNotEqual(d.get("reply"), "old command succeeded")
        self.assertNotIn("success_seq", d)
        self.assertNotEqual(hubrun.attempt(d), self.attempt)
        self.assertGreater(attempt, self.attempt)
        self.assertFalse(executors.promotable(self.st))

    def test_recovering_an_unlabelled_run_requires_the_same_worker_and_attempt(self):
        from core import taskcarry
        rid = self.run_job()
        self.result("waiting")
        mid = self.ev("core.run_ended", rid, reason="exit", code=0)
        msg = self.msg(mid).copy()
        msg.pop("for_delegation")
        for changed in ({"late_run": True}, {"worker_sid": "another"}, {"run_attempt": self.attempt + 1}):
            with self.subTest(changed=changed):
                sess = copy.deepcopy(self.st["sessions"]["job"])
                sess["delegation"] = self.did
                self.assertIsNone(taskcarry.for_run(self.st, sess, {**msg, **changed}))
                self.assertEqual(sess["run_held"], [self.did])
        sess = copy.deepcopy(self.st["sessions"]["job"])
        sess["delegation"] = self.did
        self.assertEqual(taskcarry.for_run(self.st, sess, msg), self.did)
        # _pump and _take revalidate before taskcarry sees a held follow-up.
        state = copy.deepcopy(self.st)
        state["sessions"]["job"] = sess
        sess["delegation"] = self.did
        hubrun.refresh(state, msg)
        self.assertNotIn("late_run", msg)
        self.assertEqual(msg.get("for_delegation"), self.did)
        for field, value in (("worker_sid", "other"), ("run_attempt", self.attempt + 1), ("session", "desk")):
            with self.subTest(field=field):
                other = copy.deepcopy(state)
                other["hub_runs"][rid][field] = value
                old = copy.deepcopy(msg)
                hubrun.refresh(other, old)
                self.assertTrue(old["late_run"])
                self.assertNotIn("for_delegation", old)

    def test_queued_facts_and_blocker_reach_the_active_setter_before_the_command_finishes(self):
        from hooks.hub_hook import translate
        self.after()
        rid = self.run_job()
        self.ev("turn.result", "desk", text="Waiting for evidence")
        first = self.ev("message.received", to="desk", text="initial read", **by("job"))
        self.confirm(first)
        evidence = self.ev("message.received", to="desk", text="additional detail", **by("job"))
        q = self.post("blocker", "Need a decision now.")
        self.ev("turn.started", "desk", marker=first)
        self.assertEqual(self.sent(), [evidence])
        text = self.input(evidence, read=False)
        self.assertIn("Need a decision now.", text)
        _, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": text})
        self.ev("turn.started", "desk", **data)
        self.assertEqual(self.msg(q)["read_seq"], self.msg(evidence)["read_seq"])
        a = self.answer(q, "Hold the operation.")
        self.assertEqual(self.sent("job"), [a])
        self.input(a)
        end = self.ev("core.run_ended", rid, reason="exit", code=0)
        self.input(end)
        seq = self.result("All constraints checked")
        reports = [m["id"] for m in self.st["messages"].values() if m.get("task") == self.did]
        self.assertEqual(reports, [f"m{seq}x1"])
        self.assertFalse(executors.promotable(self.st))
        self.assertEqual(self.st, reducer.replay(self.events))

    def blocker(self):
        self.ev("turn.result", "desk", text="Awaiting the check.")
        q = self.post("blocker", "A source is missing.", record=True)
        self.trail()
        return q, self.input(q)

    def test_owner_cancellation_invalidates_the_pending_recap_of_the_order(self):
        q, _ = self.blocker()
        answer = self.answer(q, "Check the other source.")
        self.ev("host.error", "job", do="type", message=answer, attempt=1, error="stale")
        status = service.Recaps.finish(self, "desk", "I asked for a second check.")
        self.assertIn(answer, self.st["decision_waits"])
        data = dict(by="codex", text="Waiting for a second check.", recap_of=status["recap_of"])
        self.assertTrue(reducer.current_recap(self.st, "desk", data, self.events[-1]["ts"]))
        self.snapshot()
        self.ev("message.cancel", answer, **OWNER)
        self.assertNotIn(answer, self.st.get("decision_waits", {}))
        self.ev("session.recap", "desk", src="host", **data)
        self.assertNotIn("away", self.st["sessions"]["desk"])

    def test_first_question_keeps_the_wait_restriction_on_the_confirmed_card(self):
        q, question = self.blocker()
        self.assertIn("Direct task list, status and record current. No repeat check needed.", question)
        self.assertIn("Verify required sources.", question)
        self.assertRegex(question, rf"hub send job --answer {q}\b")
        self.assertIn("Never combine `--waiting` with task mail.", question)
        read = self.st["delegations"][self.did]["card_read"]
        self.assertTrue(read["covered"])
        self.assertEqual(read["mid"], q)
        before = copy.deepcopy(self.st)
        card = taskrec.read(self.dir, self.st, self.did)
        with self.assertRaises(SystemExit):
            self.command("desk", "send", "job", "--answer", q, "--record", "--waiting", "review", "Hold.")
        self.assertEqual(before, self.st)
        self.assertEqual(card, taskrec.read(self.dir, self.st, self.did))

    def test_unknown_row_keeps_the_first_question_but_requires_the_full_record(self):
        taskrec.note(self.dir, self.st, self.did, "other", "Additional constraint.")
        q, question = self.blocker()
        self.assertRegex(question, rf"hub send job --answer {q}\b")
        self.assertIn("Never combine `--waiting` with task mail.", question)
        self.assertIn(f"hub task show {self.did} --full", question)
        self.assertNotIn("record current", question)
        self.assertNotIn("No repeat check needed", question)
        self.assertNotIn("all changes accounted for", question)
        self.assertNotIn("card_read", self.st["delegations"][self.did])
