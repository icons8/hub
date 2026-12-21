"""Use the CLI, the actual spool transaction and a buffered host. No process or model."""
import copy
import os
import json
from types import SimpleNamespace
from unittest import mock

from core import executors, reducer, taskrec
from core.daemon import Hub
from hosts import handin, worktree
from modules.watch import watch
from tests import test_coord_guard as guard, test_service_facts as service, test_task_mail as mail
from tests.test_core_notices import OWNER, by
from tests.test_task_flow import INFO, PLAN, PROOF


class Finish(mail.Fixture):
    command = guard.Guard.command

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        self.begin(version=3, **{k: v for k, v in self.tags.items() if k not in
                               ("coord_delivery", "notice_delivery", "run_delivery", "fyi_delivery")})
        self.ev("task.flow_requested", "job", task="review", **by("desk"), **PLAN)
        self.ev("task.run_ready", "job", channel="core")
        for kind, name, data in executors.events_for(self.st, "job", self.st["runs"]["job"], INFO["path"], INFO):
            mid = self.ev(kind, name, **data)
        self.did = "d" + mid[1:]
        self.trail()
        self.ev("session.started", "job")
        self.first = self.input(mid)
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.ev("turn.result", "desk", text="Awaiting the check.")
        probe = mock.patch.object(handin, "flow_proof", return_value=PROOF)
        self.probe = probe.start()
        self.addCleanup(probe.stop)
        stamp = mock.patch.object(handin, "flow_stamp", return_value=["copy", 10])
        self.stamp = stamp.start()
        self.addCleanup(stamp.stop)

    def cli(self, op, *args, actor="job", **kw):
        return self.command(actor, "task", op, self.did, *args, **kw)

    def step(self):
        return self.cli("step", "tests", "unit", "3")

    def submit(self, flag=True):
        return self.cli("result", '{"files":2}', *(["--no-open-work"] if flag else []))

    def report(self, read=True, src="host"):
        self.seq = int(self.ev("turn.result", "job", src=src, engine="codex", turns=1,
                               text="Complete report.\nReviewed original source.")[1:])
        self.trail()
        self.ev("core.task_checked", self.did, report=self.seq, proof=PROOF)
        self.trail()
        if read:
            return self.input(f"m{self.seq}x1")

    def accept(self, **kw):
        return self.cli("done", "--success", str(self.seq), actor="desk", **kw)

    def test_confirmed_coverage_for_both_roles_but_never_for_unknown_rows(self):
        for text in (self.first, self.cli("note", "Three checks.")):
            self.assertIn("No repeat check needed", text)
            self.assertIn("Verify required sources", text)
        q = self.post("question", "Confirm?", record=True)
        self.trail()
        question = self.input(q)
        receipt = self.command("desk", "send", "job", "--answer", q, "--record", "Confirmed.")
        answer = self.input(self.msg(q)["answer"])
        for text in (question, receipt, answer):
            self.assertIn("No repeat check needed", text)
            self.assertIn("Verify required sources", text)
        taskrec.note(self.dir, self.st, self.did, "other", "Other work.")
        self.assertNotIn("No repeat", self.cli("note", "Check."))

    def test_cli_receipts_bind_real_rows_and_preserve_json_and_independent_review(self):
        row = self.step()
        first = self.st["seq"]
        self.assertIn(f"tests recorded #{first}", row)
        self.assertIn(f"attempt #{self.attempt}", row)
        self.assertIn("result missing", row)
        self.assertIn("working", row)
        self.assertIn("record current", row)
        self.assertIn(f"tests already recorded #{first}", self.step())
        self.assertEqual(self.st["seq"], first)
        self.assertEqual(json.loads(self.cli("step", "tests", "unit")), 3)
        output = self.submit(False)
        for token in ("result recorded", "steps 1/1", "Git not verified", "not accepted", "No repeat check needed"):
            self.assertIn(token, output)
        self.assertIn("result already recorded", self.submit(False))
        with self.assertRaises(SystemExit):
            self.cli("result", actor="worker")
        with self.assertRaises(SystemExit):
            self.cli("result", actor="desk")
        report = self.report()
        self.assertNotIn("Dependent work waits", report)
        self.assertEqual(report.count("--success "), 1)
        for token in ("steps 1/1", "Git verified", "not accepted", "Review the full result", "independently"):
            self.assertIn(token, report)
        info = json.loads(self.cli("result", actor="desk"))
        self.assertEqual(info["tests"]["value"], 3)
        self.assertIs(info["result"]["git_verified"], True)
        self.assertIs(info["result"]["accepted"], False)
        accepted = self.accept()
        self.assertIn(f"accepted report #{self.seq}", accepted)
        self.assertIn("handoff", accepted)
        self.assertIs(json.loads(self.cli("result", actor="desk"))["result"]["accepted"], True)
        first = self.st["seq"]
        self.assertIn(f"already accepted report #{self.seq}", self.accept())
        self.assertEqual(self.st["seq"], first)
        with self.assertRaises(SystemExit):
            self.cli("done", "--success", str(self.seq), actor="worker")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_exact_hand_in_sleeps_once_and_can_resume(self):
        self.step()
        self.assertIn("--no-open-work", self.first)
        self.assertIn("no open work declared", self.submit())
        self.snapshot()
        self.report()
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["state"], "asleep")
        self.assertEqual([a["do"] for a in self.actions if a.get("session") == "job"], ["release", "end_tree"])
        self.assertFalse(any(m["text"].startswith("HANDOFF-REQUEST") for m in self.st["messages"].values()))
        self.assertEqual(self.st, reducer.replay(self.events))
        mid = self.ev("message.received", to="job", text="another question", wake=True, about=self.did, **by("desk"))
        self.assertEqual(self.st["sessions"]["job"]["state"], "starting")
        self.ev("host.done", "job", do="release", result="ok")
        self.ev("session.started", "job")
        self.input(mid)
        self.assertEqual(self.msg(mid)["state"], "delivered")
        task = self.st["delegations"][self.did]
        self.assertEqual(task["state"], "working")
        self.assertNotIn("finish_seq", task)
        self.assertNotIn("outputs", task)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_fallback_labels_closed_task_and_releases_without_requesting_a_dead_recap(self):
        self.step()
        self.submit(False)
        self.report()
        self.accept()
        mid, = self.sent("job")
        handoff = self.input(mid)
        self.assertIn("HANDOFF-REQUEST", handoff)
        self.assertIn(f"{self.did} closed", handoff)
        self.assertIn("task inputs", handoff)
        for i in range(2):
            self.ev("turn.tool", "job", src="host", id=str(i), name="Read", input={})
        self.ev("turn.stopped", "job", src="host")
        self.ev("turn.result", "job", src="host", engine="codex", turns=1, text="HANDOFF-DONE\nDone.")
        self.assertEqual([a["do"] for a in self.actions if a.get("session") == "job"], ["release", "end_tree"])
        self.assertNotIn("recap_due", self.st["sessions"]["job"])
        self.assertEqual(self.st, reducer.replay(self.events))
        monitor = service.Monitor.monitor(self, self.events)
        now = self.events[-1]["ts"] + watch.WINDOW_SECONDS + 1
        with mock.patch.object(watch.spool, "put"):
            monitor.decide(now)
            self.assertFalse(self.asked)
            self.ev("host.error", "job", ts=now+1, do="release", error="genuine release failure")
            monitor.feed(self.events[-1], now+1)
            monitor.decide(now + watch.WINDOW_SECONDS + 2)
            self.assertEqual(len(self.asked), 1)
            self.assertIn("genuine release failure", self.asked[0])

    def test_obligations_alone_prevent_the_shortcut(self):
        self.step()
        self.submit()
        self.report()
        original = copy.deepcopy(self.st)
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["state"], "asleep")
        event = self.events[-1]
        self.assertIn("finish_card", event["data"])
        cases = dict(waiting={"ts": event["ts"], "text": "open"}, questions={"worker": {"task": self.did}},
                     requests=[{"state": "requested", "tool": "calendar"}], attention=True, inserted_unread=["m1"],
                     board={"id": "card"}, owner_talks=True, background={"job": {"id": "job"}},
                     background_done=event["ts"], pending=[{"request_id": "p1"}], recap_due={"seq": self.seq},
                     mcp_waits={"calendar": "login"})
        for field, value in cases.items():
            with self.subTest(field=field):
                st = copy.deepcopy(original)
                st["sessions"]["job"][field] = value
                after, actions, why = reducer.reduce(st, event)
                self.assertIsNone(why)
                self.assertNotEqual(after["sessions"]["job"]["state"], "asleep")
                self.assertNotIn("finish_seq", after["delegations"][self.did])
        extra = dict(runs={"kid": {"by": "job", "state": "queued"}},
                     schedule={"next": {"by": "job", "session": "worker", "state": "active", "kind": "at"}},
                     decision_waits={"m8": {"task": self.did, "attempt": self.attempt}},
                     flow_checks={"999": {"task": self.did}},
                     hub_runs={"h1": {"session": "job", "state": "ended", "outcome": "m44"}},
                     delegations={"d88": {"session": "worker", "by": "job", "state": "working", "id": "d88"}})
        for field, values in extra.items():
            with self.subTest(field=field):
                st = copy.deepcopy(original)
                st.setdefault(field, {}).update(values)
                after, actions, why = reducer.reduce(st, event)
                self.assertIsNone(why)
                self.assertNotEqual(after["sessions"]["job"]["state"], "asleep")
                self.assertNotIn("finish_seq", after["delegations"][self.did])
        for job in ({"by": "desk", "command": "hub session wake job again", "state": "active", "kind": "at"},
                    {"by": "desk", "session": "job", "state": "active", "kind": "at"}):
            st = copy.deepcopy(original)
            st.setdefault("schedule", {})["wake-job"] = job
            after, _, why = reducer.reduce(st, event)
            self.assertIsNone(why)
            self.assertEqual(after["sessions"]["job"]["closing"], "handoff")

    def test_late_message_prevents_sleep(self):
        self.step()
        self.submit()
        self.report()
        self.accept(race=lambda: self.ev("message.received", to="job", text="Late input.", **OWNER))
        self.assertNotEqual(self.st["sessions"]["job"]["state"], "asleep")
        self.assertFalse(any(a["do"] == "release" for a in self.actions))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_no_proof_for_a_late_card_change_or_a_forged_card(self):
        self.step()
        self.submit()
        self.report()
        self.accept(race=lambda: taskrec.note(self.dir, self.st, self.did, "other", "Review more."))
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")
        self.assertNotIn("finish_card", self.events[-1]["data"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_change_in_git_between_client_check_and_acceptance_blocks_shortcut(self):
        self.step()
        self.submit()
        self.report()
        self.accept(race=lambda: setattr(self.stamp, "return_value", ["copy", 11]))
        self.assertNotIn("finish_card", self.events[-1]["data"])
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_unrelated_sessions_keep_their_ordinary_recap_and_handoff(self):
        self.ev("session.close_requested", "worker", **OWNER)
        mid, = self.sent("worker")
        self.assertEqual(self.msg(mid)["text"], reducer.handoff_text("worker"))
        self.input(mid)
        for i in range(2):
            self.ev("turn.tool", "worker", src="host", id=str(i), name="Read", input={})
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", engine="codex", turns=1, text="Still working.")
        self.assertNotIn("release", [a["do"] for a in self.actions])
        self.assertIn("recap", [a["do"] for a in self.actions])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_partial_record_and_retry_cannot_declare_on_an_earlier_submission(self):
        self.step()
        taskrec.note(self.dir, self.st, self.did, "other", "Another required check.")
        self.assertIn("no closure proof", self.submit())
        self.assertIn("no closure proof", self.submit())
        self.report()
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_no_read_receipt_no_shortcut(self):
        self.step()
        self.submit()
        self.report(read=False)
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_only_the_actual_host_report_and_exact_delivery_can_replace_handoff(self):
        self.step()
        self.submit()
        self.report(src="session")
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_prior_output_without_declaration_is_not_upgraded_by_a_retry(self):
        self.step()
        self.submit(False)
        seq = self.st["seq"]
        self.assertIn("no closure proof", self.submit())
        self.assertEqual(self.st["seq"], seq)
        self.report()
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_pending_decision_or_missing_answer_never_appears_settled(self):
        q = self.post("question", "Is another pass required?")
        self.input(q)
        self.step()
        self.assertIn("no closure proof", self.submit())

    def test_dependant_takes_verified_output_without_waking_producer(self):
        self.step()
        self.submit()
        self.ev("task.flow_requested", "next", after=[self.did], use=f"{self.did}.tests", task="verify",
                **by("desk"))
        report = self.report()
        self.assertIn("Dependent work waits", report)
        self.assertEqual(report.count("--success "), 1)
        self.assertIn("asleep", self.accept())
        self.ev("task.run_ready", "next", channel="core")
        for kind, name, data in executors.events_for(self.st, "next", self.st["runs"]["next"], "/w/next", None):
            mid = self.ev(kind, name, **data)
        self.trail()
        self.ev("session.started", "next")
        self.input(mid)
        received = json.loads(self.command("next", "task", "inputs", "d" + mid[1:]))
        self.assertEqual(list(received), [self.did + ".tests"])
        self.assertEqual(received[self.did + ".tests"]["value"], 3)
        self.assertEqual(self.st["sessions"]["job"]["state"], "asleep")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_following_review_can_reuse_only_the_published_measurements_of_the_accepted_version(self):
        self.step()
        self.submit()
        finish = service.Recaps.finish
        body = ("All 4 tests passed.\n- Branch `work/part`.\n"
                "- Checks `hours=16`, `format=json`, `visible=false` — PASS.\nRelease forbidden.")
        ready = finish(self, "job", body)
        self.seq = ready["recap_of"]
        self.trail()
        self.ev("core.task_checked", self.did, report=self.seq, proof=PROOF)
        self.trail()
        self.input(f"m{self.seq}x1")
        self.ev("session.recap", "job", by="codex", src="host", recap_of=self.seq, text=ready["prepared"])
        self.assertIn("hours=16", self.st["sessions"]["job"]["away"]["text"])
        self.accept()
        text = f"Report accepted. QA received `{self.did}.result`. Awaiting independent verification."
        act = finish(self, "desk", text)
        quote = act["prepared"]
        self.assertIn("hours=16", quote)
        self.assertIn("All 4 tests passed", quote)
        self.assertNotIn("received", quote)
        self.assertNotIn("work/part", quote)
        self.assertLessEqual(len(quote), 600)
        data = dict(by="codex", recap_of=act["recap_of"], text=quote)
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, "desk", data, now))
        self.st["sessions"]["job"]["away"]["text"] = "Newer private material."
        self.assertFalse(reducer.current_recap(self.st, "desk", data, now))

    def test_old_start_has_no_claim_or_new_acknowledgement(self):
        self.ev("core.started", **dict(self.tags, coord_finish=0))
        with self.assertRaises(SystemExit):
            self.submit()
        self.assertNotIn("tests recorded", self.step())
        self.submit(False)
        self.assertNotIn("seq", self.st["delegations"][self.did]["outputs"]["result"])
        self.report()
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")

    def test_restart_and_rollback_cannot_reuse_proof(self):
        self.step()
        self.submit()
        self.report()
        self.snapshot()
        self.ev("core.started", **dict(self.tags, coord_finish=0))
        self.ev("core.started", **self.tags)
        self.accept()
        self.assertEqual(self.st["sessions"]["job"]["closing"], "handoff")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_schedule_command_cannot_read_live_step_or_setter_result(self):
        self.step()
        with mock.patch.dict(os.environ, HUB_SCHEDULE_JOB="daily"), self.assertRaises(SystemExit):
            self.cli("step", "tests", "unit")
        self.submit()
        self.report()
        with mock.patch.dict(os.environ, HUB_SCHEDULE_JOB="daily"), self.assertRaises(SystemExit):
            self.cli("result", actor="desk")

    def test_retry_after_replacement_during_git_does_not_confirm_or_disclose_the_step(self):
        self.step()
        def replaced(_):
            self.st = copy.deepcopy(self.st)
            self.st["sessions"]["job"]["session_id"] = "replacement"
            return PROOF
        self.probe.side_effect = replaced
        with self.assertRaises(SystemExit):
            self.step()

    def test_partial_failure_cannot_certify_the_requested_row(self):
        old = copy.deepcopy(self.st)
        with self.assertRaises(SystemExit):
            self.cli("step", "tests", "unit", "3", load=lambda path: old)
        self.assertIn("tests already recorded", self.step())
        with self.assertRaises(SystemExit):
            self.cli("step", "tests", "unit", "4")
        self.submit()
        self.ev("turn.result", "job", text="Check.")
        self.trail()
        self.ev("core.task_checked", self.did, report=self.st["seq"], proof=None)
        self.assertIn("not verified", self.msg(self.sent()[0])["text"])
        with self.assertRaises(SystemExit):
            self.cli("result", actor="desk")

    def test_lost_acceptance_receipt_recovers_without_second_close(self):
        self.step()
        self.submit()
        self.report()
        old = copy.deepcopy(self.st)
        with self.assertRaisesRegex(SystemExit, "Acceptance unconfirmed"):
            self.accept(load=lambda path: old)
        seq = self.st["seq"]
        self.assertIn("already accepted", self.accept())
        self.assertEqual(self.st["seq"], seq)
        self.assertEqual(self.st["sessions"]["job"]["state"], "asleep")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_missing_acknowledgement_is_not_success(self):
        with mock.patch("core.journal.decided", return_value=(None, None)), mock.patch.dict(os.environ, HUB_CLI_WAIT="0"):
            with self.assertRaisesRegex(SystemExit, "unconfirmed"):
                self.step()
        self.assertIn("already recorded", self.step())
