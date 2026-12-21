"""An explicit Git hand-in and typed outputs travel with one reviewed report."""
import tests  # noqa: F401
import contextlib
import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest import mock

import platforms
from core import executors, journal, perms, reducer, spool, taskflow
from core.daemon import Hub
from hosts import handin, worktree
from tests.test_executor_unmerged import commit, git, repo
from tests.test_task_dependencies import CURRENT, Facts, by
from tests.test_waiting import HUB

START = dict(CURRENT, task_flow=1, coord_mail=1, coord_decisions=1, service_facts=1)
BASE, TIP = "a" * 40, "b" * 40
INFO = dict(repo="/r", path="/r/w", base="main", branch="task/build", base_sha=BASE,
            flow_start=BASE, flow_owner="c" * 64)
PROOF = dict(head=TIP, target=BASE, fingerprint="f" * 64, ahead=1)
PLAN = dict(hand_in="branch", steps="tests:int", result="files:int")


class Flow(Facts):
    def setUp(self):
        super().setUp()
        self.ev("core.started", **START)

    def start(self, name="build", info=INFO):
        self.ev("task.run_ready", name, channel="core")
        cwd = info["path"] if info else "/w/" + name
        for kind, entity, fields in executors.events_for(self.st, name, self.st["runs"][name], cwd, info):
            seq = self.ev(kind, entity, **fields)
        self.ev("session.started", name)
        self.ev("turn.started", name, marker=f"m{seq}")
        return f"d{seq}"

    def request(self, **fields):
        self.ev("task.flow_requested", "build", task="prepare", **by("lead"), **fields)
        self.did = self.start()

    def save(self, key="tests", value=12, arg="unit", proof=PROOF, sender="build", reject=False):
        task = self.st["delegations"][self.did]
        return self.ev("task.output", self.did, key=key, value=value, input=arg, proof=proof,
                       attempt=task["attempt_seq"], sid=self.st["sessions"][sender]["session_id"],
                       reject=reject, **by(sender))

    def seal(self):
        self.save("result", {"files": 2}, "")

    def finish(self):
        self.seq = self.ev("turn.result", "build", text="full report\n" + "detail " * 300 + "end")

    def check(self, proof=PROOF):
        self.ev("core.task_checked", self.did, report=self.seq, proof=proof)

    def accept(self, reject=False, **fields):
        self.ev("delegation.done", self.did, success=self.seq, reject=reject, **by("lead"), **fields)

    def queue(self):
        self.ev("task.flow_requested", "verify", after=[self.did], use=f"{self.did}.tests,{self.did}.result",
                task="check", **by("lead"))

    def test_not_ordinary_work_and_no_implicit_downgrade(self):
        for bad in (dict(hand_in="maybe"), dict(hand_in="branch", here=True), dict(hand_in="research", branch="dev"),
                    dict(use="d17.result"), dict(steps="one:int,one:str"), dict(result="x:python"), {}):
            self.ev("task.flow_requested", "build", task="prepare", reject=True, **by("lead"), **bad)
        self.ev("core.started", **CURRENT)
        self.ev("task.flow_requested", "build", task="prepare", reject=True, **by("lead"), **PLAN)
        self.ev("task.run_requested", "build", task="leave separate", **by("lead"))
        self.ev("session.requested", "build", executor=True, session_id="s", raised_by="lead", worktree=INFO, cwd="/w")
        did = self.task("build")
        seq = self.ev("turn.result", "build", text="ready for integration")
        self.assertIn(("build", did, seq, INFO), executors.unmerged_due(self.st))

    def test_one_complete_report_and_card_after_restart_without_merge_wake(self):
        self.request(**PLAN)
        self.assertNotIn("merge --ff-only", self.st["delegations"][self.did]["context"])
        self.save()
        self.seal()
        self.queue()
        self.finish()
        self.assertEqual(self.reports()[0]["state"], "queued")
        self.accept(reject=True, proof=PROOF)
        self.ev("core.started", **START)
        self.check()
        self.check()
        report, = self.reports()
        self.assertEqual((report["id"], report["state"]), (f"m{self.seq}x1", "typing"))
        self.assertTrue(report["text"].startswith("full report\n" + "detail " * 300 + "end"))
        for token in (BASE, TIP, "task/build", "main", f"--success {self.seq}"):
            self.assertIn(token, report["text"])
        self.assertEqual(sum(TIP in a.get("text", "") for a in self.actions if a["do"] == "task_note"), 1)
        self.assertFalse(executors.unmerged_due(self.st))
        self.assertFalse(executors.promotable(self.st))
        self.accept(reject=True)
        self.accept(reject=True, proof={**PROOF, "head": BASE})
        self.accept(proof=PROOF)
        self.assertEqual(executors.promotable(self.st), ["verify"])
        self.replay()

    def test_once_per_attempt_conflicts_types_and_broken_records(self):
        self.request(**PLAN)
        self.save(sender="two", reject=True)
        self.save(value=True, reject=True)
        self.save("result", {"files": 2}, "", reject=True)
        self.save()
        self.save()
        self.save(arg="other", reject=True)
        self.save(value=13, reject=True)
        self.save("result", {"files": 2, "more": 1}, "", reject=True)
        self.save("result", {"files": 2}, "", proof={**PROOF, "head": BASE}, reject=True)
        self.seal()
        self.seal()
        self.queue()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        self.st["delegations"][self.did]["outputs"]["tests"]["value"] = 99
        self.assertFalse(executors.promotable(self.st))

    def test_manual_insert_cannot_bypass_check_and_only_unchanged_research_qualifies(self):
        self.request(hand_in="research")
        proof = dict(PROOF, head=BASE, ahead=0)
        self.save("result", {}, "", proof)
        self.ev("turn.started", "lead")
        self.finish()
        self.assertEqual(reducer.inject_refused(self.st, self.reports()[0]), reducer.HELD_BY_HUB)
        self.check(proof)
        self.assertNotIn("WARNING", self.reports()[0]["text"])
        self.accept(proof=proof)
        self.replay()

    def test_check_does_not_clear_a_copy_claimed_by_another_session(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.finish()
        self.st["sessions"]["two"].update(worktree=dict(INFO), cwd=INFO["path"])
        self.check()
        self.assertIn("WARNING", self.reports()[0]["text"])
        self.accept(reject=True, proof=PROOF)

    def test_attempt_change_after_launch_cannot_substitute_new_values_for_inputs(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.queue()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        target = self.start("verify", None)
        def get():
            return taskflow.inputs(self.st, self.st["delegations"][target], "verify")

        self.assertEqual(get()[self.did + ".tests"]["value"], 12)
        seq = self.ev("message.received", to="build", text="rework", wake=True, about=self.did,
                      channel="cli", owner=True)
        self.ev("turn.started", "build", marker=f"m{seq}")
        self.save(value=25)
        self.seal()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        with self.assertRaises(taskflow.Rejected):
            get()
        self.assertIn("inputs changed", taskflow.input_version(self.st, self.st["delegations"][target]))
        self.replay()

    def test_terminal_dependency_receipt_discloses_only_the_verified_source_version(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.ev("task.flow_requested", "verify", after=[self.did], use=f"{self.did}.result",
                task="check", **by("lead"))
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        target = self.start("verify", None)
        task = self.st["delegations"][target]
        self.assertEqual(taskflow.input_version(self.st, task), f", {self.did}.result #{self.seq} accepted")
        self.assertEqual(taskflow.inputs(self.st, task, "verify")[f"{self.did}.result"]["value"], {"files": 2})
        with self.assertRaises(taskflow.Rejected):
            taskflow.inputs(self.st, task, "lead")
        self.replay()

    def test_corrupt_output_must_not_crash_the_queue_or_open_a_dependency(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.queue()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        d = self.st["delegations"][self.did]
        for invalid in ("broken", {"result": True}, None, {}, {"tests": {"value": 21}}):
            d["outputs"] = invalid
            self.assertFalse(executors.promotable(self.st))

    def test_missing_flow_identity_must_not_promote_as_untyped(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.queue()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        del self.st["delegations"][self.did]["flow_id"]
        self.assertFalse(executors.promotable(self.st))

    def test_quiet_turn_without_submission_never_instructs_the_worker_to_merge(self):
        self.request(hand_in="branch")
        self.ev("turn.result", "build", text="—")
        self.assertFalse(executors.unmerged_due(self.st))
        self.assertIn("WARNING", self.reports()[0]["text"])
        self.replay()

    def test_changed_flow_request_cannot_reuse_prior_evidence(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.queue()
        self.finish()
        self.check()
        self.accept(proof=PROOF)
        self.st["runs"]["verify"]["flow"]["use"].clear()
        self.assertFalse(executors.promotable(self.st))

    def test_old_binary_that_keeps_snapshot_fields_cannot_revive_a_request(self):
        self.ev("task.flow_requested", "build", task="prepare", **by("lead"), **PLAN)
        self.assertIn("build", executors.promotable(self.st))
        self.st["started_seq"] += 1
        self.assertFalse(executors.promotable(self.st))
        self.st["seq"] += 1
        self.ev("core.started", **START)
        self.assertFalse(executors.promotable(self.st))

    def test_unknown_changed_or_declined_hand_in_warns_and_never_approves(self):
        for mode, proof in (("research", PROOF), ("branch", None), ("branch", dict(PROOF, fingerprint="0" * 64)),
                            ("branch", "declined")):
            with self.subTest(mode=mode, proof=proof):
                self.setUp()
                self.request(hand_in=mode)
                if proof != "declined":
                    self.save("result", {}, "")
                self.finish()
                self.check(None if proof == "declined" else proof)
                self.assertIn("WARNING", self.reports()[0]["text"])
                self.assertNotEqual(self.reports()[0]["state"], "queued")
                self.replay()
                self.accept(reject=True, proof=PROOF)

    def test_stale_check_after_reassignment_or_new_attempt(self):
        self.request(**PLAN)
        self.save()
        self.seal()
        self.queue()
        self.finish()
        seq = self.ev("message.received", to="build", text="rework", about=self.did, **by("lead"))
        self.ev("turn.started", "build", marker=f"m{seq}")
        self.check()
        self.assertIn("WARNING", self.reports()[0]["text"])
        self.assertFalse(executors.promotable(self.st))
        self.save("result", {"files": 2}, "", reject=True)
        self.save(value=25)
        self.seal()
        self.finish()
        self.st["sessions"]["build"]["raised_by"] = "two"
        self.check()
        self.assertIn("WARNING", self.reports()[-1]["text"])
        self.accept(reject=True, proof=PROOF)

    def test_failed_or_cancelled_and_interrupted_support_never_promote(self):
        for what in ("failed", "cancelled", "rollback"):
            with self.subTest(what=what):
                self.setUp()
                self.request(**PLAN)
                self.save()
                self.seal()
                self.queue()
                if what == "failed":
                    self.ev("turn.result", "build", text="failure", is_error=True)
                else:
                    self.finish()
                    if what == "cancelled":
                        self.ev("delegation.done", self.did, **by("lead"))
                    else:
                        self.ev("core.started", **CURRENT)
                        self.ev("core.started", **START)
                    self.check()
                    self.assertIn("WARNING", self.reports()[0]["text"])
                self.assertFalse(executors.promotable(self.st))
                self.replay()
                if what != "failed":
                    self.accept(reject=True, proof=PROOF)

    def test_cli_selected_inputs_only_after_review_and_no_subprocess(self):
        folder = tempfile.mkdtemp(prefix="task-flow-")
        env = dict(HUB_STATE_DIR=folder, HUB_CONFIG_DIR=folder, HUB_SESSION="lead")
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected client")), \
                mock.patch.object(journal, "load_state", side_effect=lambda path: self.st), \
                mock.patch.object(spool, "put", side_effect=lambda box, k, n, data, **kw: self.ev(k, n, **data)), \
                mock.patch.object(journal, "decided", side_effect=lambda *a, **k: (self.st["seq"], None)), \
                mock.patch.object(handin, "flow_proof", return_value=PROOF) as probe, contextlib.redirect_stdout(out):
            main = runpy.run_path(HUB)["main"]
            main(["task", "run", "build", "check", "--work", "normal", "--hand-in", "branch",
                  "--result", "files:int", "--steps", "tests:int"])
            self.did = self.start()
            main(["task", "after", "verify", self.did, "verify", "--work", "normal", "--use", self.did + ".tests"])
            main(["task", "queue"])
            main.__globals__["ME"] = "build"
            main(["task", "step", self.did, "tests", "unit", "12"])
            before = len(self.events)
            main(["task", "step", self.did, "tests", "unit", "12"])
            self.assertEqual(len(self.events), before)
            with self.assertRaises(SystemExit):
                main(["task", "step", self.did, "tests", "unit", "13"])
            main(["task", "step", self.did, "tests", "unit"])
            self.assertEqual(out.getvalue().splitlines()[-1], "12")
            main(["task", "result", self.did, '{"files":2}'])
            self.finish()
            self.check()
            main.__globals__["ME"] = "lead"
            main(["task", "result", self.did])
            self.assertEqual(json.loads(out.getvalue().splitlines()[-1])["result"]["value"], {"files": 2})
            probe.return_value = None
            with self.assertRaises(SystemExit):
                main(["task", "done", self.did, "--success", str(self.seq)])
            probe.return_value = PROOF
            main(["task", "done", self.did, "--success", str(self.seq)])
            target = self.start("verify", None)
            with self.assertRaises(SystemExit):
                main(["task", "inputs", target])
            main.__globals__["ME"] = "verify"
            main(["task", "inputs", target])
            values = json.loads(out.getvalue().splitlines()[-1])
            self.assertEqual(list(values), [self.did + ".tests"])
            self.assertEqual(values[self.did + ".tests"]["value"], 12)
            self.assertEqual(values[self.did + ".tests"]["head"], TIP)
            self.replay()


class GitFlow(Facts):
    def test_changed_commit_between_background_and_fold_never_gives_a_receipt(self):
        self.git_hand_in(change=True)

    def test_real_git_check_delivers_the_branch_once_and_detects_a_changed_copy(self):
        self.git_hand_in(change=False)

    def git_hand_in(self, change):
        with tempfile.TemporaryDirectory() as folder:
            top = repo(folder)
            conf = Path(folder, "hub.json")
            conf.write_text('{"host":"codex"}', encoding="utf-8")
            with mock.patch.dict(os.environ, {"HUB_CONFIG": str(conf)}):
                h = Hub(os.path.join(folder, "state"), mock.Mock())
                h.execute = lambda action: None
                h.PREPARE_WAIT = 60
                h.record("core.started", None, START)
                h.record("session.requested", "lead", dict(session_id="s", cwd=top, owner=True, channel="cli"))
                h.record("session.started", "lead")
                h.record("task.flow_requested", "build", dict(task="prepare", hand_in="branch", **by("lead")))
                h.run_tasks()
                self.assertIn("build", h.state["sessions"])
                sess = h.state["sessions"]["build"]
                d, = h.state["delegations"].values()
                info = sess["worktree"]
                path = info["path"]
                commit(path)
                stamp = handin.flow_stamp(info)
                proof = handin.flow_proof(info)
                self.assertIsNotNone(stamp)
                self.assertEqual(stamp, handin.flow_stamp(info))
                sha = git(path, "rev-parse", "HEAD")
                self.assertEqual(proof["head"], sha)
                h.record("session.started", "build")
                seq = h.record("turn.started", "build", {"marker": d["message"]})["seq"]
                h.record("task.output", d["id"], dict(key="result", input="", value={}, proof=proof,
                                                      attempt=seq, sid=sess["session_id"], **by("build")))
                report = h.record("turn.result", "build", {"text": "finished"})["seq"]
                h.check_merged()
                h.merged_worker.join(30)
                if change:
                    commit(path, "late.txt")
                h.check_merged()
                h.check_merged()
                received = [m for m in h.state["messages"].values() if m.get("task") == d["id"]]
                self.assertEqual(len(received), 1)
                if change:
                    self.assertIn("WARNING", received[0]["text"])
                    self.assertNotIn("flow_seal", d)
                    return
                self.assertIn(sha, received[0]["text"])
                self.assertEqual(received[0]["id"], f"m{report}x1")
                self.assertFalse(executors.unmerged_due(h.state))
                with mock.patch.object(worktree, "owner_of", return_value={"state": "different"}):
                    self.assertIsNone(handin.flow_proof(info))
                with mock.patch.object(worktree, "ancestor", side_effect=lambda *a: commit(path, "race") or True):
                    self.assertIsNone(handin.flow_proof(info))
                Path(path, "new.txt").write_text("dirty", encoding="utf-8")
                self.assertIsNone(handin.flow_proof(info))
                commit(path, "new.txt")
                self.assertNotEqual(handin.flow_proof(info), proof)
                git(path, "checkout", "--detach")
                self.assertIsNone(handin.flow_proof(info))
