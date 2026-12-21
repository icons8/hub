"""Addressed decisions through the CLI, journal and real fold. No external process."""
import contextlib
import io
import os
import re
import runpy
import subprocess
import sys
from types import SimpleNamespace
from unittest import mock

import platforms
from core import executors, journal, perms, reducer, spool, taskrec
from core.daemon import Hub
from tests import test_task_mail as mail, test_service_facts as service
from tests.test_core_notices import OWNER, by
from tests.test_waiting import HUB


class GuardFixture(mail.Fixture):
    finish = service.Recaps.finish

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        flags = {k: v for k, v in self.tags.items() if k not in
                 ("coord_delivery", "notice_delivery", "run_delivery", "fyi_delivery")}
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

    def command(self, name, *args, race=None, crash=False, load=None):
        # Consume the actual spool file synchronously, run the daemon transaction
        # and its projections only. The test drives the buffered host separately.
        original = spool.put

        def submit(box, *args, **kw):
            original(box, *args, **kw)
            (path, item), = spool.take(box)
            self.wire = item
            if race:
                race()
            h = Hub.__new__(Hub)
            h.state_dir, h.state, h.spare_of = self.dir, self.st, None
            h.journal = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
            h.journal.seq = self.st["seq"]
            h.clock = lambda: self.events[-1]["ts"] + 1
            h.corewrite = SimpleNamespace(on=lambda: False)
            h.modules = SimpleNamespace(publish=lambda: None, publish_views=lambda: None)
            h.pulse = lambda: None
            h.taken, h.recorded_reqs, h.checked = set(), set(), [0, None]
            self.actions = []
            h.execute = self.actions.append
            h.spooled(path, item)
            self.assertFalse(spool.take(box))
            self.events.extend(e for e in journal.read(h.journal.path) if e["seq"] > self.events[-1]["seq"])
            self.st = h.state
            if not crash:
                self.trail()

        out = io.StringIO()
        env = dict(HUB_STATE_DIR=self.dir, HUB_CONFIG_DIR=self.dir, HUB_SESSION=name)
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected client")), \
                mock.patch.object(journal, "load_state", side_effect=load or (lambda path: self.st)), \
                mock.patch.object(spool, "put", side_effect=submit), contextlib.redirect_stdout(out):
            runpy.run_path(HUB)["main"](list(args))
        return out.getvalue()

    def question(self, record=True):
        q = self.post("blocker", "Do we proceed?", within=60, record=record)
        self.trail()
        return q, self.input(q)

    def decide(self, q, *opts, text="Stop under rule Delta.", **kw):
        return self.command("desk", "send", "job", "--answer", q, *opts, text, **kw)


class Guard(GuardFixture):
    def test_racing_file_edit_requires_a_new_decision_without_dropping_deadline(self):
        q, _ = self.question()
        before = self.st["mail_due"][q]
        def edit():
            taskrec.note(self.dir, self.st, self.did, "visitor", "New limit of five.")
        rejected = self.decide(q, "--record", race=edit)
        self.assertIn("Decision conflict", rejected)
        self.assertIn("card", rejected)
        self.assertIn("hub task show " + self.did + " --full", rejected)
        self.assertNotIn("answer", self.msg(q))
        self.assertEqual(self.st["mail_due"][q], before)
        self.assertFalse(self.sent("job"))
        full = self.command("desk", "task", "show", self.did, "--full")
        self.assertIn("New limit of five.", full)
        self.assertNotIn("Stop under", full)
        token = re.search(r"--answer " + q + r" --if (\w+)", full)[1]
        self.assertIn("row verified", self.decide(q, "--record", "--if", token, text="Limit five."))
        self.assertNotIn(q, self.st["mail_due"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_other_task_is_irrelevant_but_a_new_order_is_material(self):
        q, _ = self.question()
        mid = self.ev("message.received", to="job", text="Stop now.", about=self.did, **by("desk"))
        got = self.decide(q)
        self.assertIn("Decision conflict", got)
        self.assertIn(mid, got)
        self.assertNotIn("answer", self.msg(q))
        self.assertIn(q, self.st["mail_due"])

    def test_one_projection_both_receipts_private_by_default_and_idempotent_retry(self):
        q, prompt = self.question()
        self.assertIn("--record", prompt)
        self.assertLessEqual(len(prompt.split("[Hub #")[-1].splitlines()), 2)
        self.ev("message.received", to="worker", text="A separate job.", **OWNER)
        receipt = self.decide(q, "--record")
        mid, = self.sent("job")
        self.assertIn("row verified", receipt)
        self.assertIn("read unconfirmed", receipt)
        self.assertTrue(self.events[-1]["data"]["task_mail"].get("guard"))
        self.assertTrue(self.events[-1].get(spool.FIELD))
        self.assertIn("recorded once", self.input(mid))
        self.snapshot()
        self.assertIn("already answered", self.decide(q, "--record"))
        self.assertFalse(self.sent("job"))
        self.ev("turn.result", "desk", text="Waiting.")
        q2, _ = self.question()
        self.decide(q2, text="Private instruction.")
        self.input(self.msg(q2)["answer"])
        card = taskrec.read(self.dir, self.st, self.did)
        self.assertEqual(card.count("Stop under rule Delta."), 1)
        self.assertNotIn("Private instruction", card)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_unprojected_commit_recovers_once_even_across_rollback(self):
        q, _ = self.question()
        self.assertIn("row not confirmed", self.decide(q, "--record", crash=True))
        self.assertIn("guard", self.events[-1]["data"]["task_mail"])
        self.snapshot()
        old = dict(self.tags)
        old.pop("coord_guard")
        for flags in (old, self.tags):
            self.ev("core.started", **flags)
            self.trail()
            self.assertEqual(taskrec.read(self.dir, self.st, self.did).count("Stop under rule Delta."), 1)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_unchanged_inputs_only_repeat_the_reference_and_keep_review(self):
        q, _ = self.question(record=False)
        self.decide(q)
        self.input(self.msg(q)["answer"])
        self.ev("turn.result", "desk", text="Awaiting the check.")
        for i in range(4):
            mid = self.ev("message.received", to="desk", text="Check point.", **by("job"))
            text = self.input(mid)
            if not i:
                self.assertIn("record current", text)
            else:
                self.assertNotIn("[Hub #", text)
            self.assertNotIn("No repeat check", text)
            self.assertNotIn("request #", text)
            self.assertNotIn("Verify required sources", text)
            self.ev("turn.result", "desk", text="Waiting.")
        mid = self.ev("turn.result", "job", text="Full result.") + "x1"
        self.trail()
        text = self.input(mid)
        self.assertIn("Review the full result", text)
        self.assertIn("independently", text)

    def test_partial_preview_reuses_only_confirmed_rows_and_never_moves_the_cursor(self):
        for i in range(12):
            self.command("job", "task", "note", self.did, "--progress", f"Sample {i}. " + "x" * 210)
        first = self.ev("message.received", to="desk", text="First reading.", **by("job"))
        start = self.input(first)
        self.assertIn("Sample 11.", start)
        self.assertIn("--item", start)
        self.ev("turn.result", "desk", text="Waiting.")
        q, prompt = self.question()
        self.assertIn("--item", prompt)
        self.assertIn("Partial record", prompt)
        self.assertNotIn("Sample 11.", prompt)
        self.assertNotIn("record current", prompt)
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.assertIn("answered,", self.decide(q))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_private_update_after_question_and_compaction_invalidate_the_version(self):
        q, _ = self.question()
        mid = self.ev("message.received", to="desk", text="New information.", **by("job"))
        result = self.decide(q)
        self.assertIn("Decision conflict", result)
        self.assertIn(mid, result)
        self.assertNotIn("New information.", result)
        self.assertNotIn("answer", self.msg(q))
        self.ev("session.compacted", "desk", ok=True, after=50)
        self.assertIn("Decision conflict", self.decide(q))

    def test_very_long_recorded_answer_proves_projection_without_disclosing_a_private_tail(self):
        q, _ = self.question()
        text = "Pause until cleared. " * 40 + "Private tail."
        self.assertIn("excerpt", self.decide(q, "--record", text=text))
        mid = self.msg(q)["answer"]
        got = self.input(mid)
        self.assertIn("Private tail.", got)
        self.assertIn("recorded once", got)
        self.assertIn("excerpt", got)
        self.assertNotIn("Private tail.", taskrec.read(self.dir, self.st, self.did))
        self.assertNotIn("Private tail.", str(self.finish("desk", "I sent an answer.")))

    def test_public_review_retains_table_facts_and_final_status_without_private_source(self):
        q, _ = self.question()
        self.decide(q, text="Private action under rule VIOLET-38.")
        self.input(self.msg(q)["answer"])
        self.ev("turn.result", "desk", text="Waiting for the review.")
        mid = self.ev("turn.result", "job", src="host", text=service.REPORT) + "x1"
        self.trail()
        self.input(mid)
        report = ("The check remains blocked by rule APRIL-11.\n\n"
                  "| Check | Result | Notes |\n|---|---|---|\n"
                  "| Alpha | FAIL | No attachment |\n| Zed | PASS | Source matches |\n\n"
                  + "The references were checked.\n" * 24 + "The review remains open.")
        action = self.finish("desk", report)
        text = action.get("prepared", "")
        self.assertIn("APRIL-11", text)
        self.assertIn("Alpha | FAIL", text)
        self.assertIn("Zed | PASS", text)
        self.assertIn("…", text)
        self.assertNotIn("VIOLET", text)
        self.assertTrue(text.endswith("The review remains open."))
        self.assertLessEqual(len(text), 600)
        data = dict(by="codex", text=text, recap_of=action["recap_of"])
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, "desk", data, now))
        self.assertFalse(reducer.current_recap(self.st, "desk", dict(data, text=text.replace("Zed", "Beta")), now))
        self.ev("message.received", to="job", text="Recheck.", about=self.did, **by("desk"))
        self.assertFalse(reducer.current_recap(self.st, "desk", data, now))

    def test_long_public_answer_and_private_answer_use_distinct_sources(self):
        q, _ = self.question()
        text = "Pause until cleared.\n" + "Wait for the independent review.\n" * 12 + "Apply rule ORANGE-19."
        self.decide(q, "--record", text=text)
        self.input(self.msg(q)["answer"])
        action = self.finish("desk", "I sent the decision.")
        self.assertIn("ORANGE-19", action.get("prepared", ""))
        self.assertIn("I sent the decision.", action["prepared"])
        self.assertLessEqual(len(action["prepared"]), 600)
        q, _ = self.question()
        self.decide(q, text="Private action under rule VIOLET-38.")
        self.input(self.msg(q)["answer"])
        action = self.finish("desk", "I applied rule INDIGO-05.")
        self.assertIn("INDIGO-05", action["prepared"])
        self.assertNotIn("VIOLET", str(action))
        self.assertNotIn("ORANGE", str(action))
        data = dict(by="codex", text="A different decision.", recap_of=action["recap_of"])
        self.assertFalse(reducer.current_recap(self.st, "desk", data, self.events[-1]["ts"]))

    def test_reverse_direction_keeps_both_receipts_for_a_shared_answer(self):
        self.ev("turn.started", "desk", prompt_head="Question about sources")
        q = self.post("question", "Is the receipt available?", "desk", "job")
        self.input(q)
        self.ev("turn.result", "desk", text="Awaiting the receipt.")
        got = self.command("job", "send", "desk", "--answer", q, "--record", "Yes, verified.")
        self.assertIn("row verified", got)
        self.assertIn("recorded once", got)
        got = self.input(self.msg(q)["answer"])
        self.assertIn("row verified", got)
        self.assertIn("recorded once", got)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_missed_input_evidence_fails_closed_even_for_old_client_and_renews_from_full_view(self):
        q = self.post("question", "Proceed without verification?")
        self.input(q, confirm=False)
        self.assertIn("Decision conflict", self.decide(q))
        self.assertNotIn("answer", self.msg(q))
        # A previous CLI omits the guard, but the new core still knows this
        # question required one. A forged file digest is not a daemon read.
        original = spool.put
        def legacy(box, kind, entity, data, **kw):
            data["task_mail"].pop("guard", None)
            data["task_mail"]["kind"] = "answer"
            data["task_card"] = "guessed"
            return original(box, kind, entity, data, **kw)
        with mock.patch.object(spool, "put", side_effect=legacy):
            self.assertIn("Decision conflict", self.decide(q))
        self.assertIn("--if ", self.command("desk", "task", "show", self.did, "--full"))
        self.assertNotIn("answer", self.msg(q))

    def test_an_expired_blocker_is_still_open_and_has_one_reminder(self):
        q, _ = self.question()
        self.ev("timer.fired", "mail:" + q, ts=self.st["mail_due"][q], attempt=0)
        self.assertIn("Decision conflict", self.decide(q))
        self.assertNotIn("answer", self.msg(q))
        self.assertEqual(sum(m.get("overdue_for") == q for m in self.st["messages"].values()), 1)
        full = self.command("desk", "task", "show", self.did, "--full")
        self.assertIn("overdue", full)

    def test_old_spool_reader_cannot_accept_a_new_conditional_request_as_unconditional(self):
        q, _ = self.question()
        self.assertNotIn("--if ", self.command("desk", "task", "show", self.did, "--full"))
        saved = self.st.copy()
        self.snapshot()
        self.decide(q)
        saved.pop("coord_guard_seq", None)
        old, effects, why = reducer.reduce(saved, dict(self.wire, seq=saved["seq"] + 1))
        self.assertTrue(why)
        self.assertFalse(effects)
        self.assertNotIn("answer", old["messages"][q])

    def test_projection_interruption_never_leaves_a_partial_line_that_blocks_retry(self):
        q, _ = self.question()
        card = taskrec.read(self.dir, self.st, self.did)
        with mock.patch.object(platforms.current, "replace", side_effect=OSError("interrupted")):
            response = self.decide(q, "--record")
        self.assertIn("row not confirmed", response)
        self.assertEqual(taskrec.read(self.dir, self.st, self.did), card)
        self.assertIn("row verified", self.decide(q, "--record"))
        self.assertEqual(taskrec.read(self.dir, self.st, self.did).count("Stop under rule Delta."), 1)

    def test_public_table_larger_than_budget_retains_all_ids_and_results(self):
        q, _ = self.question()
        self.decide(q)
        self.input(self.msg(q)["answer"])
        self.ev("turn.result", "desk", text="Awaiting the check.")
        mid = self.ev("turn.result", "job", src="host", text=service.REPORT) + "x1"
        self.trail()
        self.input(mid)
        report = ("The inventory remains incomplete.\n\n| Part | Result | Comment |\n|---|---|---|\n"
                  + "".join(f"| Part {i} | Pending | " + "Awaiting receipt. " * 7 + "|\n" for i in range(7))
                  + "\nThe final status is blocked.")
        text = self.finish("desk", report).get("prepared", "")
        for i in range(7):
            self.assertIn(f"Part {i} | Pending", text)
        self.assertIn("…", text)
        self.assertTrue(text.endswith("The final status is blocked."))
        self.assertLessEqual(len(text), 600)

    def test_no_extra_instruction_on_each_acknowledged_progress_line(self):
        for i in range(2):
            receipt = self.command("job", "task", "note", self.did, "--progress", f"Sample {i}.")
            self.assertIn("row verified", receipt)
            self.assertLessEqual(len(receipt.strip().splitlines()), 2)

    def test_cut_status_must_not_certify_an_order_and_a_queued_change_invalidates_a_private_recap(self):
        q, _ = self.question()
        self.decide(q, "--record")
        self.input(self.msg(q)["answer"])
        action = self.finish("desk", "I sent an answer.", cut=5000)
        self.assertNotIn("Stop under rule Delta.", str(action))
        q, _ = self.question()
        self.decide(q)
        self.input(self.msg(q)["answer"])
        action = self.finish("desk", "I sent a separate answer.")
        data = dict(by="codex", text=action["prepared"], recap_of=action["recap_of"])
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, "desk", data, now))
        self.ev("message.received", to="job", text="Revised instructions.", about=self.did, **by("desk"))
        self.assertFalse(reducer.current_recap(self.st, "desk", data, now))

    def test_question_read_receipt_and_pending_permissions_must_still_match(self):
        q, _ = self.question()
        original = self.msg(q)["read_seq"]
        self.msg(q)["read_seq"] = self.st["seq"] + 20
        self.assertIn("Decision conflict", self.decide(q))
        self.msg(q)["read_seq"] = original
        self.st["sessions"]["job"]["pending"] = [{"request_id": "new-approval"}]
        self.assertIn("Decision conflict", self.decide(q))
        self.assertNotIn("answer", self.msg(q))

    def test_middle_identifiers_survive_distinct_prose_in_the_public_disposition(self):
        q, _ = self.question()
        self.decide(q, text="Private detail under rule VIOLET-38.")
        self.input(self.msg(q)["answer"])
        report = ("The inventory remains incomplete.\n"
                  "The applicable rule is COPPER-29.\n"
                  + "".join(f"The reviewer inspected the sample in section {letter}.\n"
                            for letter in "abcdefghijklmnopqrst")
                  + "The inventory remains blocked.")
        action = self.finish("desk", report)
        text = action.get("prepared", "")
        self.assertIn("COPPER-29", text)
        self.assertNotIn("VIOLET", text)
        self.assertTrue(text.endswith("The inventory remains blocked."))
        self.assertLessEqual(len(text), 600)
