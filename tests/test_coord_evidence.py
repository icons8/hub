"""Replay the task CLI, addressed inputs and Codex recaps without a process."""
import copy
from types import SimpleNamespace
from unittest import mock

from core import executors, notices, reducer, taskrec
from core.daemon import Hub
from hosts import codex_life
from tests import test_task_mail as mail, test_service_facts as service
from tests.test_core_notices import OWNER, by


class Evidence(mail.Fixture):
    command = mail.Cli.command
    finish = service.Recaps.finish

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        self.tags.pop("coord_guard", None)  # replay the previous evidence protocol, including its legacy CLI
        flags = {k: v for k, v in self.tags.items() if k not in ("coord_delivery", "notice_delivery", "run_delivery",
                                                               "fyi_delivery")}
        self.begin(version=3, **flags)
        self.launch()
        for kind, name, data in executors.events_for(self.st, "job", self.st["runs"]["job"], "/w", None):
            mid = self.ev(kind, name, **data)
        self.did = "d" + mid[1:]
        self.trail()
        self.ev("session.started", "job")
        self.first = self.input(mid)
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.ev("turn.result", "desk", text="Awaiting the check.")

    def ask(self, flag="--blocker"):
        receipt = self.command("job", "send", "desk", flag, "--record", "The index is missing. Proceed?")
        q, = self.sent()
        return q, receipt, self.input(q)

    def reply(self, q, text="Pause under rule Delta. The index is missing."):
        receipt = self.command("desk", "send", "job", "--answer", q, "--record", text)
        a, = self.sent("job")
        return a, receipt, self.input(a)

    def check_worker(self, text):
        self.assertIn("record current", text)
        self.assertIn("No repeat", text)
        self.assertIn("card " + taskrec.fingerprint(taskrec.read(self.dir, self.st, self.did)), text)

    def test_assignment_question_answer_progress_and_repeat_have_one_current_record(self):
        self.check_worker(self.first)
        self.assertNotIn("read it first", self.first)
        self.assertIn("--progress", self.first)
        self.assertIn("next work message", self.first)
        self.assertIn("ordinary `hub send`", self.first)
        self.assertIn("Never combine", self.first)
        for flag in ("--ask", "--blocker"):
            q, receipt, text = self.ask(flag)
            self.check_worker(receipt)
            self.assertIn("row verified", receipt)
            self.assertIn("read unconfirmed", receipt)
            self.assertIn("Direct task list, status and record current", text)
            self.assertIn("No repeat", text)
            self.assertIn("required sources", text)
            self.assertEqual(text.count("--answer " + q), 1)
            self.assertIn("Never combine", text)
            self.assertIn("unchanged since " + q, self.command("desk", "task", "show", self.did))
            a, status, answer = self.reply(q)
            self.assertIn("row verified", status)
            self.assertIn("No repeat", status)
            self.assertIn("No separate hub waiting", status)
            self.check_worker(answer)
            self.assertIn(q + " read at #", answer)
            self.assertIn(a, answer)
            self.assertIn("row verified", answer)
            self.ev("turn.result", "desk", text="Awaiting the check.")
            if flag == "--ask":
                note = self.command("job", "task", "note", self.did, "--progress", "Awaiting the index.")
                self.check_worker(note)
                self.assertIn("row verified", note)
                self.assertFalse(self.sent())
                self.snapshot()
            else:
                self.assertIn("Awaiting the index.", text)
                self.assertIn("since ", text)
        self.ev("turn.result", "job", text="Complete report with all attempts.")
        self.trail()
        report = self.input(self.sent()[0])
        self.assertIn("Direct task list, status and record current", report)
        self.assertIn("Review the full result", report)
        self.assertIn("independently", report)
        self.assertIn("Complete report with all attempts.", report)
        self.assertIn("Awaiting the index.", self.command("desk", "task", "show", self.did, "--full"))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_unseen_row_is_not_certified_by_later_progress_or_answer(self):
        q, _, _ = self.ask()
        taskrec.note(self.dir, self.st, self.did, "visitor", "Unseen constraint.")
        note = self.command("job", "task", "note", self.did, "A new observation.")
        self.assertIn("row verified", note)
        _, receipt, answer = self.reply(q)
        for text in (note, receipt, answer):
            self.assertNotIn("record current", text)
            self.assertNotIn("No repeat", text)
            self.assertNotIn("Unseen constraint", text)
            self.assertIn(f"hub task show {self.did} --full", text)

    def test_setter_write_requires_a_verified_prefix_and_only_its_own_new_row(self):
        self.ask()
        receipt = self.command("desk", "task", "note", self.did, "Review requested.")
        self.assertIn("row verified", receipt)
        self.assertIn("record current", receipt)
        taskrec.note(self.dir, self.st, self.did, "another", "Additional restriction.")
        response = self.command("desk", "task", "note", self.did, "Review in progress.")
        self.assertIn("row verified", response)
        self.assertNotIn("record current", response)
        self.assertIn("--full", response)
        self.assertNotIn("Additional restriction", response)

    def test_forged_initial_text_and_unread_prefix_are_not_full_evidence(self):
        q, _, _ = self.ask()
        d = self.st["delegations"][self.did]
        before = copy.deepcopy(self.st)
        for field in ("initial", "prefix", "future"):
            self.st = copy.deepcopy(before)
            if field == "initial":
                self.msg(d["message"])["text"] = "Different constraints."
            elif field == "prefix":
                self.msg(q).pop("read_seq")
            else:
                self.msg(q)["read_seq"] = self.st["seq"] + 200
            text = self.command("desk", "task", "show", self.did)
            self.assertIn("check the report", text, field)
            self.assertNotIn("unchanged since", text)

    def test_corrupt_signatures_do_not_overwrite_an_expected_letter(self):
        q, _, _ = self.ask()
        self.note("New evidence.")
        mid = self.post("question", "Is it ready?", record=True)
        self.trail()
        d = self.st["delegations"][self.did]
        d["history_notes"][0][0] = d["progress"][0][0] = int(mid[1:])
        text = self.input(mid)
        self.assertIn("--full", text)
        self.assertNotIn("record current", text)
        self.assertEqual(d["card_read"]["mid"], q)

    def test_worker_must_have_every_recorded_decision_in_this_conversation(self):
        q, _, _ = self.ask()
        a = self.answer(q, "Wait for the next check.", record=True)
        self.trail()
        saved = copy.deepcopy(self.st)
        for field in ("epoch", "attempt", "identity", "failed", "index", "unread"):
            self.st = copy.deepcopy(saved)
            d = self.st["delegations"][self.did]
            if field == "epoch":
                self.st["sessions"]["job"]["card_epoch"] = self.st["seq"]
            elif field == "attempt":
                d["attempt_seq"] += 1
            elif field == "identity":
                self.st["sessions"]["job"]["session_id"] = "another"
            elif field == "failed":
                self.msg(q)["state"] = "failed"
            elif field == "index":
                d["history_mail"].remove(q)
            if field == "unread":
                text = self.command("job", "task", "note", self.did, "New progress.")
            else:
                text = taskrec.delivery(self.dir, self.st, "job", a)[0]
            self.assertIn("--full", text, field)
            self.assertNotIn("No repeat", text)

    def test_cancelled_answer_and_reissue_do_not_claim_unseen_rows(self):
        q, _, _ = self.ask()
        a = self.answer(q, "Pending operation.", record=True)
        self.trail()
        self.ev("host.error", "job", do="type", message=a, attempt=1, error="busy")
        self.ev("message.cancel", a, **OWNER)
        q2, receipt, question = self.ask()
        _, status, answer = self.reply(q2)
        for text in (receipt, question, status, answer):
            self.assertNotIn("record current", text)
            self.assertIn("--full", text)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_worker_progress_cannot_confirm_a_future_or_misattributed_answer(self):
        q, _, _ = self.ask()
        a, _, _ = self.reply(q)
        saved = copy.deepcopy(self.st)
        for field in ("future", "wrong", "unsent"):
            self.st = copy.deepcopy(saved)
            if field == "future":
                self.msg(a)["read_seq"] = self.st["seq"] + 30
            elif field == "wrong":
                self.msg(q)["answer"] = "m123456"
            else:
                self.msg(a)["state"] = "queued"
            text = taskrec.record_status(self.dir, self.st, self.st["delegations"][self.did], worker=True)
            self.assertNotIn("record current", text, field)
            self.assertIn("--full", text)

    def test_only_the_actual_current_public_decision_and_status_reach_the_recap(self):
        for decision in ("Pause for missing evidence under rule Delta.", "Reopen under rule Gamma. All files arrived."):
            q, _, _ = self.ask()
            a, _, _ = self.reply(q, decision)
            status = "I sent the decision to the reviewer."
            action = self.finish("desk", status)
            text = action.get("prepared", "")
            self.assertIn(decision, text)
            self.assertIn(status, text)
            self.assertIn(a, text)
            if "Gamma" in decision:
                self.assertNotIn("Delta", text)
            result = dict(text=text, by="codex", recap_of=action["recap_of"])
            now = self.events[-1]["ts"]
            self.assertTrue(reducer.current_recap(self.st, "desk", result, now))
            forged = dict(result, text=text + " It will be closed later.")
            self.assertFalse(reducer.current_recap(self.st, "desk", forged, now))
            self.ev("session.recap", "desk", src="host", **result)
            self.assertFalse(reducer.current_recap(self.st, "desk", result, now))
            self.assertEqual(self.st["sessions"]["desk"]["away"]["text"], text)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_recap_revalidates_the_read_order_and_attempt_before_publication(self):
        q, _, _ = self.ask()
        a, _, _ = self.reply(q)
        action = self.finish("desk", "I sent the decision.")
        result = dict(text=action["prepared"], by="codex", recap_of=action["recap_of"])
        saved = copy.deepcopy(self.st)
        for field in ("read_seq", "answer", "mail_record", "text", "identity", "attempt", "last_order", "question"):
            self.st = copy.deepcopy(saved)
            if field == "identity":
                self.st["sessions"]["job"]["session_id"] = "other"
            elif field == "attempt":
                self.st["delegations"][self.did]["attempt_seq"] += 1
            elif field == "last_order":
                self.st["delegations"][self.did].pop(field)
            elif field == "answer":
                self.msg(q).pop(field)
            elif field == "question":
                self.msg(q)["sender"], self.msg(q)["session"] = "desk", "job"
                self.msg(q)["mail_sessions"].reverse()
            elif field == "text":
                self.msg(a)[field] = "A different action."
            else:
                self.msg(a).pop(field)
            self.assertFalse(reducer.current_recap(self.st, "desk", result, self.events[-1]["ts"]), field)
            self.ev("session.recap", "desk", src="host", **result)
            self.assertNotIn("away", self.st["sessions"]["desk"])

    def test_private_or_unsafe_order_cannot_supply_a_public_quote(self):
        q, _, _ = self.ask()
        a = self.answer(q, "Confidential review detail.", record=False)
        self.input(a)
        action = self.finish("desk", "The review is waiting.")
        self.assertNotIn("Confidential", str(action))
        q, _, _ = self.ask()
        self.reply(q, "Follow https://example.invalid/hidden")
        action = self.finish("desk", "The review is waiting.")
        self.assertNotIn("hidden", str(action))

    def test_parallel_answers_do_not_turn_the_last_one_into_the_only_decision(self):
        q, _, _ = self.ask()
        other = self.post("question", "Another constraint?", record=True)
        self.trail()
        self.input(other)
        self.reply(q, "The index is missing.")
        self.reply(other, "The font is approved.")
        self.assertEqual(len(self.st["decision_waits"]), 2)
        action = self.finish("desk", "I sent separate answers.")
        self.assertNotIn("The font is approved.", action.get("prepared", ""))
        self.assertEqual(len(self.st["sessions"]["desk"]["recap_due"]["orders"]), 2)

    def test_long_review_uses_only_original_facts_and_cannot_invent_a_future_action(self):
        q, _, _ = self.ask()
        a, _, _ = self.reply(q)
        self.ev("turn.result", "desk", text="Awaiting review.")
        mid = self.ev("turn.result", "job", src="host", text=service.REPORT) + "x1"
        self.trail()
        self.input(mid)
        report = ("The inventory remains incomplete.\n" + "The references were checked.\n" * 22 +
                  "The mandatory appendix is missing.\nClosure is unavailable.")
        action = self.finish("desk", report, codex_turn="review")
        self.assertNotIn("prepared", action)
        self.assertIn("review", action)
        host, proc, _ = service.buffered()
        host.state_dir = self.dir
        host.recap("desk", **{k: v for k, v in action.items() if k not in ("do", "session")})
        turn = {"id": "review", "items": [{"type": "agentMessage", "text": "Unrelated history."}]}
        with mock.patch("core.codexmodel.ask", return_value={"recap": "24 2 24 9999 Will close later."}) as ask:
            codex_life.response(proc, "desk", "thread/turns/list", {}, {"id": 1, "result": {"data": [turn]}})
            name, packet, _ = host.inbox.get(timeout=5)
        self.assertEqual(ask.call_count, 1)
        self.assertIn("mandatory appendix", ask.call_args.args[0])
        self.assertNotIn("Unrelated history", ask.call_args.args[0])
        (_, _, data), = codex_life.notice(proc, name, packet["method"], packet["params"])
        text = data["text"]
        self.assertLessEqual(len(text), 600)
        self.assertIn(self.msg(a)["text"], text)
        self.assertIn("inventory remains incomplete", text)
        self.assertEqual(text.count("mandatory appendix"), 1)
        self.assertIn("Closure is unavailable.", text)
        self.assertNotIn("Will close later", text)
        self.assertIn("…", text)
        self.assertTrue(reducer.current_recap(self.st, "desk", data, self.events[-1]["ts"]))
        for bad in (text.replace("Closure is unavailable.", "Closure is scheduled."),
                    text.replace("…\n", ""), text.replace("The mandatory", "The optional")):
            self.assertFalse(reducer.current_recap(self.st, "desk", dict(data, text=bad), self.events[-1]["ts"]))
        self.snapshot()
        self.ev("session.recap", "desk", src="host", **data)
        self.assertEqual(self.st["sessions"]["desk"]["away"]["text"], text)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_a_warning_too_long_to_quote_uses_the_normal_summary_path(self):
        q, _, _ = self.ask()
        self.reply(q)
        self.ev("turn.result", "desk", text="Awaiting review.")
        mid = self.ev("turn.result", "job", src="host", text=service.REPORT) + "x1"
        self.trail()
        self.input(mid)
        report = ("The inventory remains incomplete.\n" + "Missing mandatory appendix. " * 24 +
                  "Inspection blocked.\nThe other items passed.")
        action = self.finish("desk", report, codex_turn="review")
        self.assertNotIn("review", action)
        self.assertNotIn("prepared", action)
        self.assertEqual(action["recap_of"], self.st["seq"])

    def test_short_review_keeps_the_exact_order_and_full_author_result(self):
        q, _, _ = self.ask()
        a, _, _ = self.reply(q)
        self.ev("turn.result", "desk", text="Pending.")
        mid = self.ev("turn.result", "job", src="host", text=service.REPORT) + "x1"
        self.trail()
        self.input(mid)
        action = self.finish("desk", service.REPORT)
        self.assertIn(self.msg(a)["text"], action["prepared"])
        self.assertIn("Guide | Missing", action["prepared"])
        self.assertIn("editor has the source list", action["prepared"])
        data = dict(by="codex", text=action["prepared"], recap_of=action["recap_of"])
        old = copy.deepcopy(self.st)
        self.msg(mid)["report_turn"] += 1
        self.assertFalse(reducer.current_recap(self.st, "desk", data, self.events[-1]["ts"]))
        self.st = old
        self.ev("message.received", to="job", text="Try again.", about=self.did, **by("desk"))
        self.assertFalse(reducer.current_recap(self.st, "desk", data, self.events[-1]["ts"]))

    def test_old_start_and_rollback_preserve_the_old_contract(self):
        self.assertTrue(notices.evidence(self.st))
        self.snapshot()
        old = dict(self.tags)
        old.pop("coord_evidence")
        self.ev("core.started", **old)
        self.assertFalse(notices.evidence(self.st))
        self.assertTrue(notices.history(self.st))
        self.ev("core.started", **self.tags)
        self.assertTrue(notices.evidence(self.st))
        self.assertIn("--full", self.command("job", "task", "note", self.did, "After restart."))
        self.assertEqual(self.st, reducer.replay(self.events))
