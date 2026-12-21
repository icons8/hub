"""Use the daemon's actual feature set and task CLI on the same event stream."""
import json
import re
from types import SimpleNamespace
from unittest import mock

from core import executors, notices, reducer, taskflow, taskmail, taskrec, usage
from core.daemon import Hub
from hosts import handin, worktree
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by
from tests.test_task_flow import INFO, PROOF


class Integrated(mail.Fixture):
    command = mail.Cli.command

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        self.ev("core.started", **self.tags)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", role="agent", profile="s-desk", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="verify", **OWNER)
        self.ev("turn.started", "desk", marker=mid, src="host", codex_turn="owner")

    def test_features_belong_to_this_start(self):
        self.assertTrue(notices.batches(self.st) and notices.history(self.st) and taskflow.enabled(self.st))
        self.assertEqual(usage.scope(self.st, "desk", "owner")["source"], "owner")
        self.snapshot()
        self.ev("core.started", **dict(self.tags, service_facts=0, usage_detail=0))
        self.assertFalse(notices.batches(self.st) or notices.history(self.st) or taskflow.enabled(self.st))
        self.assertEqual(usage.scope(self.st, "desk", "owner"), {})
        self.ev("core.started", **dict(self.tags, task_history=0))
        self.assertTrue(notices.batches(self.st) and taskflow.enabled(self.st))
        self.assertFalse(notices.history(self.st))
        self.assertEqual(self.st, reducer.replay(self.events))

    def raise_worker(self, name="job", info=INFO):
        self.ev("task.run_ready", name, channel="core")
        for kind, entity, fields in executors.events_for(self.st, name, self.st["runs"][name], "/w/" + name, info):
            mid = self.ev(kind, entity, **fields)
        self.trail()
        self.ev("session.started", name)
        self.input(mid)
        return "d" + mid[1:]

    def launch_branch(self):
        self.command("desk", "task", "run", "job", "check", "--work", "normal", "--hand-in", "branch",
                     "--steps", "suite:int", "--result", "files:int", "--waiting", "verified report")
        self.did = self.raise_worker()
        d = self.st["delegations"][self.did]
        self.assertEqual(self.st["sessions"]["desk"]["waiting"]["task"], self.did)
        self.attempt = d["attempt_seq"]
        self.command("desk", "task", "after", "next", self.did, "check independently", "--work", "normal",
                     "--use", self.did + ".suite," + self.did + ".result")

    def finish(self, report):
        with mock.patch.object(handin, "flow_proof", return_value=PROOF):
            self.command("job", "task", "step", self.did, "suite", "local", "17")
            seq = self.st["seq"]
            self.command("job", "task", "step", self.did, "suite", "local", "17")
            self.assertEqual(self.st["seq"], seq)
            self.command("job", "task", "result", self.did, '{"files":2}')
        self.ev("turn.stopped", "job")
        mid = self.ev("turn.result", "job", text=report, src="host") + "x1"
        self.trail()
        seq = self.st["seq"]
        self.assertEqual(reducer.inject_refused(self.st, self.msg(mid)), reducer.HELD_BY_HUB)
        self.assertFalse(taskmail.group(self.st, self.msg(mid)))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertFalse(self.sent())
        self.snapshot()
        self.ev("core.task_checked", self.did, report=seq, proof=PROOF)
        self.trail()
        d = self.st["delegations"][self.did]
        self.assertEqual((d["flow_report"], d["flow_line_seq"]), (seq, self.st["seq"]))
        self.assertFalse(executors.unmerged_due(self.st))
        self.assertFalse(executors.promotable(self.st))
        if not self.sent():
            self.ev("timer.fired", "inbox:busy", attempt=0)
        return mid, self.input(mid)

    def test_structured_report_after_optional_history_and_partial_read(self):
        self.launch_branch()
        # A previous owner input is in progress. Dispatch the pair into that turn.
        self.ev("turn.result", "desk", text="Waiting.")
        mid = self.ev("message.received", to="desk", text="follow up", **OWNER)
        self.ev("turn.started", "desk", marker=mid, src="host", codex_turn="current")
        for i in range(60):
            essential = i in (4, 17, 26, 40, 56)
            line = f"criterion-{i:02}" if essential else f"progress-{i:02} " + "x" * 140
            row = taskrec.note(self.dir, self.st, self.did, "job", line)
            self.ev("task.noted", self.did, text=line, note_turn=self.attempt, note_progress=not essential,
                    note_line=taskrec._digest(row.rstrip("\n")), **by("job"))
        first = self.ev("message.received", to="desk", text="progress", **by("job"))
        letter = "urgent " + "fact " * 900 + "conclusion"
        second = self.post("blocker", letter, within=60)
        self.ev("message.inject", first, **OWNER)
        batch = self.input(first, read=False)
        self.assertIn(letter, batch)
        self.assertIn("--answer " + second, batch)
        self.assertIn("Never combine `--waiting`", batch)
        self.ev("turn.started", "desk", marker=first, src="host", codex_turn="current")
        self.assertNotIn("read_seq", self.msg(second))
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.ev("message.inject", second, **OWNER)
        question = self.input(second)
        self.assertIn(letter, question)
        answer = self.answer(second, "Keep the evidence.", record=True)
        self.trail()
        self.input(answer)
        self.ev("session.compacted", "job", ok=True, after=50)
        self.snapshot()
        text = taskrec.recovery(self.st, self.st["delegations"][self.did],
                                taskrec.read(self.dir, self.st, self.did), 7800, 190)
        self.assertIn("Keep the evidence.", text)
        report = "Ready\n" + "evidence " * 900 + "final clause"
        mid, text = self.finish(report)
        self.assertIn(report, text)
        self.assertIn(PROOF["head"], text)
        # A partial selection is reused only by reference to the actual
        # input that carried those rows. Verify both ends of that link.
        self.assertIn(f"Quoted rows as in {second}.", text)
        self.assertNotIn("record current", text)
        for i in (4, 17, 26, 40, 56):
            self.assertEqual(question.count(f"criterion-{i:02}"), 1)
            self.assertEqual(text.count(f"criterion-{i:02}"), 0)
        self.assertIn("omitted rows", text)
        pos = re.search(r"--after (c[0-9a-f-]+)", text)[1]
        self.assertIn("progress-01", self.command("desk", "task", "show", self.did, "--item", pos + ".3"))
        d = self.st["delegations"][self.did]
        self.assertNotIn("card_read", d)
        self.assertNotIn("progress_seen", d)
        self.assertEqual(self.msg(mid)["read_seq"], self.st["seq"])
        restored = taskrec.recovery(self.st, d, taskrec.read(self.dir, self.st, self.did), 7800, 190)
        self.assertIn(f"hub show m{d['report_seq']} --full", restored)
        self.assertIn("Keep the evidence.", restored)
        self.assertIn(PROOF["head"], restored)
        for i in (4, 17, 26, 40, 56):
            self.assertEqual(restored.count(f"criterion-{i:02}"), 1)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_a_replacement_setter_before_submission_cannot_receive_the_old_report(self):
        self.launch_branch()
        self.st["sessions"]["desk"]["session_id"] = "another"
        mid = self.ev("turn.result", "job", text="For the original setter only.", src="host") + "x1"
        self.ev("core.task_checked", self.did, report=self.st["seq"], proof=PROOF)
        self.ev("turn.stopped", "desk")
        self.assertNotIn(mid, self.sent())
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.assertIn("WARNING", self.msg(mid)["text"])
        self.assertFalse(executors.promotable(self.st))

    def test_verified_data_is_read_only_by_the_named_dependency_after_acceptance(self):
        self.launch_branch()
        mid, text = self.finish("Verified result")
        d = self.st["delegations"][self.did]
        self.assertTrue(d["card_read"]["covered"])
        self.assertEqual(d["card_read"]["mid"], mid)
        seq = d["report_seq"]
        self.assertIn(f"--success {seq}", text)
        with self.assertRaises(SystemExit):
            self.command("desk", "task", "done", self.did, "--success", str(seq - 1))
        self.assertFalse(executors.promotable(self.st))
        with mock.patch.object(handin, "flow_proof", return_value=PROOF):
            self.command("desk", "task", "done", self.did, "--success", str(seq))
        self.assertEqual(executors.promotable(self.st), ["next"])
        target = self.raise_worker("next", None)
        with self.assertRaises(SystemExit):
            self.command("job", "task", "inputs", target)
        selected = json.loads(self.command("next", "task", "inputs", target))
        self.assertEqual(selected[self.did + ".suite"]["value"], 17)
        self.assertEqual(selected[self.did + ".result"]["value"], {"files": 2})
        self.assertEqual(self.st, reducer.replay(self.events))
