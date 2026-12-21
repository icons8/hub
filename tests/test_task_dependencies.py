"""Replay executor requests, acceptance and hub run outcomes. No processes."""
import tests  # noqa: F401
import unittest
from types import SimpleNamespace

from core import executors, reducer
from core.daemon import Hub

OWNER = {"channel": "cli", "owner": True}
CURRENT = dict(notice_delivery=2, run_delivery=1, coord_delivery=3, coord_actions=1, coord_dispatch=1,
               task_dependencies=1)


def by(name):
    return {"channel": "session", "sender": name, "owner": False}


class Facts(unittest.TestCase):
    def setUp(self):
        self.st, self.events, self.actions = reducer.empty(), [], []
        self.ev("core.started", **CURRENT)
        for n in ("lead", "one", "two"):
            self.ev("session.requested", n, cwd="/w", session_id="s-" + n,
                    **({"executor": True, "raised_by": "lead"} if n == "one" else OWNER))
            self.ev("session.started", n)

    def ev(self, kind, name=None, /, reject=False, delay=1, **data):
        seq = self.st["seq"] + 1
        ts = (self.events[-1]["ts"] if self.events else 1000) + delay
        ev = dict(type=kind, entity=name, seq=seq, ts=ts, data=data, src="core")
        self.st, actions, why = reducer.reduce(self.st, ev)
        if reject:
            self.assertTrue(why, kind)
            self.assertNotIn("Error", str(why))
            return
        self.assertIsNone(why, (kind, why))
        self.events.append(ev)
        self.actions.extend(actions)
        return seq

    def task(self, name="one", setter="lead"):
        seq = self.ev("delegation.created", session=name, for_session=setter, context="measure", **by(setter))
        self.ev("turn.started", name, marker=f"m{seq}")
        return f"d{seq}"

    def reports(self):
        return [m for m in self.st["messages"].values() if m["session"] == "lead"]

    def replay(self):
        self.assertEqual(self.st, reducer.replay(self.events))


class After(Facts):
    def queue(self, *ids, name="check", **kw):
        self.ev("task.run_after", name, task="verify", after=list(ids), **by("lead"), **kw)

    def accept(self, did, who="lead"):
        self.ev("delegation.done", did, success=self.st["delegations"][did]["replied_seq"], **by(who))

    def test_cli_to_queue_and_confirmation_without_an_extra_wait_or_message(self):
        import contextlib
        import io
        import os
        import runpy
        import subprocess
        import sys
        import tempfile
        from unittest import mock
        import platforms
        from core import journal, perms, spool
        from tests.test_waiting import HUB

        one = self.task()
        folder = tempfile.mkdtemp(prefix="task-after-")
        env = dict(HUB_STATE_DIR=folder, HUB_CONFIG_DIR=folder, HUB_SESSION="lead")
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected client")), \
                mock.patch.object(journal, "load_state", side_effect=lambda path: self.st), \
                mock.patch.object(spool, "put", side_effect=lambda box, k, n, data, **kw: self.ev(k, n, **data)), \
                mock.patch.object(journal, "decided", side_effect=lambda *a, **k: (self.st["seq"], None)), \
                contextlib.redirect_stdout(out):
            main = runpy.run_path(HUB)["main"]
            main(["task", "after", "verify", one, "check work", "--work", "normal", "--waiting", "checks"])
            self.assertEqual(self.st["runs"]["verify"]["task"], "check work")
            self.assertEqual(self.st["sessions"]["lead"]["waiting"]["target"], "verify")
            self.assertFalse(self.reports())
            main(["task", "queue"])
            self.assertIn(one, out.getvalue())
            reviewed = self.ev("turn.result", "one", text="measured")
            self.assertIn(f"hub task done {one} --success {reviewed}", self.reports()[0]["text"])
            main(["task", "done", one, "--success", str(reviewed)])
            self.assertEqual(executors.promotable(self.st), ["verify"])

    def test_changed_attempt_rejection_crash_and_cycle(self):
        one = self.task()
        self.queue(one)
        self.ev("turn.result", "one", text="first")
        seq = self.ev("message.received", to="one", text="rework", about=one, **by("lead"))
        self.ev("turn.started", "one", marker=f"m{seq}")
        self.ev("turn.result", "one", text="second")
        self.accept(one)
        self.assertFalse(executors.promotable(self.st))
        self.tick()
        self.assertNotIn("check", self.st["runs"])
        two = self.task("two")
        self.st["sessions"]["lead"].update(state="busy", delegation=two)
        self.queue(two, reject=True)
        self.st["sessions"]["lead"].update(state="idle", delegation=None)
        self.queue(two)
        self.ev("turn.result", "two", is_error=True, text="failure")
        self.assertFalse(executors.promotable(self.st))
        self.tick()
        self.assertNotIn("check", self.st["runs"])

    def test_cancelled_prerequisite_cannot_expose_an_old_receipt(self):
        one = self.task()
        self.ev("turn.result", "one", text="first")
        self.accept(one)
        self.queue(one)
        self.ev("task.run_ready", "check", channel="core")
        self.ev("message.received", to="one", text="rework", wake=True, about=one, **OWNER)
        self.assertEqual(self.st["delegations"][one]["state"], "working")
        self.ev("delegation.done", one, **by("lead"))
        self.assertFalse(executors.promotable(self.st))
        self.queue(one, name="second", reject=True)

    def test_recover_crash_between_session_and_assignment_without_an_unexplained_wait(self):
        one = self.task()
        self.ev("turn.result", "one", text="first")
        self.accept(one)
        self.queue(one, wait_for_reply="verify")
        self.ev("task.run_ready", "check", channel="core")
        kind, name, data = executors.events_for(self.st, "check", self.st["runs"]["check"], "/w", None)[0]
        self.ev(kind, name, **data)
        self.ev("core.started", **CURRENT)
        self.ev("core.started", **CURRENT)
        self.assertEqual(len([m for m in self.reports() if "check" in m["text"]]), 1)
        self.assertFalse(executors.promotable(self.st))
        self.replay()

    def test_budget_and_places_and_queued_pause_during_preparation(self):
        one = self.task("two")
        self.queue(one)
        self.ev("turn.result", "two", text="measured")
        self.accept(one)
        self.st["owner"]["executors"] = {"max_per_other": 1}
        self.assertFalse(executors.promotable(self.st))  # one already belongs to lead
        self.st["owner"]["executors"] = {"max_per_other": 2}
        self.st["limits"] = {"windows": {"seven_day": {"used": 0.9, "resets": 2000}}}
        self.assertFalse(executors.promotable(self.st, now=1100))
        self.st["limits"] = {}
        self.ev("task.run_ready", "check", channel="core")
        self.ev("task.queue_paused", **OWNER)
        self.assertFalse(executors.promotable(self.st))
        self.assertEqual(self.st["runs"]["check"]["state"], "after")
        self.ev("task.queue_resumed", **OWNER)
        self.assertEqual(executors.promotable(self.st), ["check"])

    def test_all_receipts_then_pause_slots_admission_and_one_launch(self):
        one, two = self.task(), self.task("two")
        self.queue(one, two)
        self.assertIn(two, self.st["runs"]["check"]["why"])
        self.ev("turn.result", "one", text="measured")
        self.ev("turn.result", "two", text="also measured")
        self.assertFalse(executors.promotable(self.st))
        self.accept(two)
        self.assertFalse(executors.promotable(self.st))
        self.ev("task.queue_paused", **OWNER)
        self.accept(one)
        self.assertFalse(executors.promotable(self.st))
        self.ev("task.queue_resumed", **OWNER)
        self.assertEqual(executors.promotable(self.st), ["check"])
        self.ev("task.run_ready", "check", channel="core")
        self.ev("core.after_held", "check", module="window", reason="closed")
        self.assertFalse(executors.promotable(self.st))
        self.ev("core.after_held", "check", release=True)
        self.assertEqual(executors.promotable(self.st), ["check"])
        self.ev("task.run_ready", "check", channel="core")
        run = self.st["runs"]["check"]
        self.assertNotIn(run["state"], ("queued", "ready"))  # a rollback cannot raise even a prepared request
        for kind, name, data in executors.events_for(self.st, "check", run, "/w", None):
            self.ev(kind, name, **data)
        self.assertNotIn("check", self.st["runs"])
        self.assertEqual([d["session"] for d in self.st["delegations"].values()].count("check"), 1)
        self.replay()

    def test_no_success_from_a_reply_a_stranger_a_silent_turn_or_a_stale_receipt(self):
        one = self.task()
        self.ev("delegation.done", one, reject=True, success=1, **by("lead"))
        seq = self.ev("turn.result", "one", text="measured")
        for author, receipt in (("one", seq), ("two", seq), ("lead", seq - 1)):
            self.ev("delegation.done", one, reject=True, success=receipt, **by(author))
        two = self.task("two")
        silent = self.ev("turn.result", "two", text="—")
        self.ev("delegation.done", two, reject=True, success=silent, **by("lead"))

    def test_no_forward_foreign_duplicate_or_forced_edge(self):
        one, two = self.task(), self.task("two", "one")
        for ids in ([], [one, one], ["d999"], [two], ["check"], [None]):
            self.queue(*ids, reject=True)
        self.queue(one)
        self.queue(one, reject=True)
        for kind in ("task.run_go", "task.run_ready"):
            self.ev(kind, "check", reject=True, **OWNER)
        self.ev("task.run_cancelled", "check", reject=True, **by("two"))
        self.ev("task.run_cancelled", "check", **by("lead"))
        self.ev("turn.result", "one", text="ok")
        self.accept(one)
        self.assertFalse(executors.promotable(self.st))

    def test_closed_without_success_has_a_reason_and_does_not_hold_a_place(self):
        one = self.task()
        self.queue(one)
        self.ev("turn.result", "one", text="refused")
        self.ev("delegation.done", one, **by("lead"))
        self.assertFalse(executors.promotable(self.st))
        self.assertIn(one, self.st["runs"]["check"]["why"])
        self.tick()
        self.assertNotIn("check", self.st["runs"])
        self.assertTrue(any("check" in m["text"] and one in m["text"] for m in self.reports()))

    def daemon(self):
        # Admission and recording are real. No git, host, model or module process.
        h = Hub.__new__(Hub)
        h.config, h.admitted, h.preparing, h.admit_wait, h.admit_next = {}, set(), {}, set(), {}
        h.modules = SimpleNamespace(mods=SimpleNamespace(answering=lambda p: []))
        h.clock, h.stopping, h.state, h.tools = lambda: 1100, False, self.st, {}
        h.busy_copy = h.forwarding_into = lambda *a: False
        h.ADMIT_EVERY = 0

        def record(kind, name, data):
            self.ev(kind, name, **data)
            h.state = self.st

        h.record = record
        h.start_prepare = lambda *a, **kw: self.fail("unexpected launch")
        return h

    def tick(self):
        self.daemon().run_tasks()

    def test_module_cannot_release_a_dependency_or_reuse_cancelled_admission(self):
        import threading
        one = self.task()
        self.queue(one)
        h = self.daemon()
        calls = []

        def gate(name, point, request):
            calls.append(request["run"]["name"])
            return {"hold": "window shut"}

        h.modules.mods = SimpleNamespace(answering=lambda p: ["gate"], call=gate)
        h.run_tasks()
        self.assertFalse(calls)
        self.ev("turn.result", "one", text="ok")
        self.accept(one)
        h.state = self.st
        # A previous job with this name may still be checking out a cancelled copy.
        h.admitted.add("check")
        h.preparing["check"] = dict(key=(0, None, None), done=threading.Event())
        h.run_tasks()
        self.assertEqual(calls, ["check"])
        self.assertIn("window shut", self.st["runs"]["check"]["why"])
        self.ev("task.run_held", "check", release=True, channel="core")
        self.assertFalse(executors.promotable(self.st))
        self.ev("task.run_go", "check", reject=True, **OWNER)
        h.state = self.st
        h.modules.mods.answering = lambda p: []
        h.run_tasks()
        self.assertEqual(self.st["runs"]["check"]["state"], "after_ready")
        self.assertNotIn("check", self.st["sessions"])

    def test_interrupted_request_on_an_owner_channel_reports_to_the_hub(self):
        self.ev("session.requested", "hub", kind="hub", cwd="/w", session_id="s-hub", **OWNER)
        seq = self.ev("delegation.created", session="two", context="measure", **OWNER)
        self.ev("task.run_after", "check", task="check", after=[f"d{seq}"], **OWNER)
        self.ev("delegation.done", f"d{seq}", **OWNER)
        self.tick()
        self.assertTrue(any("check" in m["text"] and m["session"] == "hub" for m in self.st["messages"].values()))

    def test_only_same_setter_can_launch_and_old_support_never_promotes(self):
        one = self.task()
        self.queue(one, tools=["unknown-tool"], reject=True)
        self.queue(one, branch="other", here=True, repo="/w", reject=True)
        self.ev("turn.result", "one", text="requires review")
        self.assertNotIn("--success", self.reports()[0]["text"])
        self.ev("core.started", **{**CURRENT, "task_dependencies": 0})
        self.queue(one, reject=True)
        self.ev("core.started", **CURRENT)
        self.st["sessions"]["lead"]["session_id"] = "new-lead"
        self.queue(one, reject=True)

    def test_failed_request_goes_to_hub_if_the_setter_was_replaced(self):
        self.ev("session.requested", "hub", kind="hub", cwd="/w", session_id="s-hub", **OWNER)
        one = self.task()
        self.queue(one)
        self.st["sessions"]["lead"]["session_id"] = "new-lead"
        self.ev("task.queue_paused", **OWNER)
        self.tick()
        self.assertFalse(self.reports())
        self.assertEqual(len([m for m in self.st["messages"].values() if m["session"] == "hub" and "check" in m["text"]]), 1)

    def test_downgrade_and_restore_never_resurrect_a_wait(self):
        one = self.task()
        self.queue(one)
        self.ev("core.started", **CURRENT)
        self.ev("turn.result", "one", text="ok")
        self.accept(one)
        self.assertEqual(executors.promotable(self.st), ["check"])
        self.ev("core.started", **{**CURRENT, "task_dependencies": 0})
        self.assertFalse(executors.promotable(self.st))
        self.assertNotIn(self.st["runs"]["check"]["state"], ("queued", "ready"))
        self.ev("core.started", **CURRENT)
        self.assertFalse(executors.promotable(self.st))
        self.tick()
        self.assertNotIn("check", self.st["runs"])
        self.replay()


class Outcomes(Facts):
    def start(self):
        seq = self.ev("run.requested", "one", command="check", cwd="/w", until_at=2000, **by("one"))
        self.ev("core.run_started", f"run{seq}", how="unit")
        return f"run{seq}"

    def finish(self, rid, reason="exit"):
        seq = self.ev("core.run_ended", rid, reason=reason, code=0, log="/w/log")
        return f"m{seq}"

    def read(self, mid, who="one"):
        self.ev("host.done", who, do="type", message=mid, attempt=1, result="sent")
        self.ev("turn.started", who, marker=mid)

    def test_idle_worker_holds_interim_text_and_returns_one_report(self):
        one = self.task()
        rid = self.start()
        self.ev("turn.result", "one", text="checking")
        self.assertFalse(self.reports())
        self.assertEqual(self.st["delegations"][one]["state"], "working")
        mid = self.finish(rid)
        self.assertEqual(self.st["messages"][mid]["session"], "one")
        self.read(mid)
        self.ev("turn.result", "one", text="final")
        self.assertEqual(len(self.reports()), 1)
        for line in ("checking", "final"):
            self.assertIn(line, self.reports()[0]["text"])
        self.replay()
        self.ev("core.run_ended", rid, reject=True, reason="lost")

    def test_active_delivery_once_and_timeout_to_worker(self):
        self.task()
        rid = self.start()
        mid = self.finish(rid, "timeout")
        self.assertTrue(self.st["messages"][mid].get("injected"))
        self.read(mid)
        self.ev("turn.result", "one", text="timeout")
        self.assertEqual(len([a for a in self.actions if a["do"] == "type" and a.get("message") == mid]), 1)
        self.assertEqual(len(self.reports()), 1)
        self.replay()

    def test_followup_about_a_replied_task_and_a_failed_write_keep_the_result(self):
        did = self.task()
        self.ev("turn.result", "one", text="initial answer")
        self.read(self.reports()[0]["id"], "lead")
        self.ev("turn.result", "lead", text="review")
        seq = self.ev("message.received", to="one", text="please repeat", about=did, **by("lead"))
        self.ev("turn.started", "one", marker=f"m{seq}")
        self.assertEqual(self.st["delegations"][did]["state"], "replied")
        rid = self.start()
        self.ev("turn.result", "one", text="waiting for the rerun")
        self.assertEqual(len(self.reports()), 1)
        mid = self.finish(rid)
        self.ev("host.error", "one", do="type", message=mid, attempt=1, error="failed")
        self.ev("timer.fired", mid, attempt=1, delay=31)
        self.assertEqual(self.st["messages"][mid]["attempt"], 2)
        self.ev("host.done", "one", do="type", message=mid, attempt=2, result="sent")
        self.ev("turn.started", "one", marker=mid)
        self.ev("turn.result", "one", text="rerun done")
        self.assertEqual(len(self.reports()), 2)
        self.assertIn("rerun done", self.reports()[-1]["text"])
        self.assertEqual(len([m for m in self.st["messages"].values() if m.get("hub_run") == rid]), 1)
        self.replay()

    def test_a_silent_wake_does_not_make_held_interim_text_approvable(self):
        did = self.task()
        rid = self.start()
        self.ev("turn.result", "one", text="checking")
        self.read(self.finish(rid))
        seq = self.ev("turn.result", "one", text="—")
        self.ev("delegation.done", did, reject=True, success=seq, **by("lead"))

    def test_queued_outcome_does_not_answer_an_unrelated_carried_task(self):
        first = self.task()
        rid = self.start()
        self.ev("turn.result", "one", text="waiting")
        other = self.task()
        mid = self.finish(rid)
        self.assertFalse(self.st["messages"][mid].get("injected"))
        self.ev("turn.result", "one", text="")
        self.read(mid)
        self.ev("turn.result", "one", text="first result")
        self.assertIn("first result", self.st["delegations"][first]["reply"])
        self.assertEqual(self.st["delegations"][other]["state"], "working")
        self.assertIsNone(self.st["delegations"][other]["reply"])
        self.ev("turn.started", "one")
        self.assertEqual(self.st["sessions"]["one"]["last_task"], other)
        self.ev("turn.result", "one", text="second result")
        self.assertEqual(self.st["delegations"][other]["reply"], "second result")
        self.assertNotIn("second result", self.st["delegations"][first]["reply"])
        self.replay()

    def test_answered_task_followup_and_second_background_keep_the_same_attempt(self):
        from core import hubrun
        did = self.task()
        self.ev("turn.result", "one", text="plan")
        self.read(self.reports()[0]["id"], "lead")
        self.ev("turn.result", "lead", text="review")
        seq = self.ev("message.received", to="one", text="continue", about=did, **by("lead"))
        at = self.ev("turn.started", "one", marker=f"m{seq}")
        first = self.start()
        self.ev("turn.result", "one", text="first pending")
        self.read(self.finish(first))
        second = self.start()
        self.assertEqual(self.st["hub_runs"][second]["run_attempt"], at)
        self.ev("turn.result", "one", text="second pending")
        self.assertEqual(len(self.reports()), 1)
        self.read(self.finish(second))
        self.ev("turn.result", "one", text="verified")
        self.assertEqual(len(self.reports()), 2)
        self.assertEqual(self.st["delegations"][did]["reply"], "first pending\n\nsecond pending\n\nverified")
        self.assertEqual(hubrun.attempt(self.st["delegations"][did]), at)
        self.replay()

    def test_late_run_cannot_attach_to_a_replacement_attempt(self):
        one = self.task()
        rid = self.start()
        self.ev("turn.result", "one", text="checking")
        seq = self.ev("message.received", to="one", text="redo", about=one, **by("lead"))
        self.ev("turn.started", "one", marker=f"m{seq}")
        self.assertEqual(self.st["delegations"][one]["attempt_seq"], self.st["seq"])
        mid = self.finish(rid)
        m = self.st["messages"][mid]
        self.assertNotIn("for_delegation", m)
        self.assertFalse(m.get("injected"))
        self.assertIn(one, m["text"])
        self.ev("turn.result", "one", text="")
        self.read(mid)
        self.ev("turn.result", "one", text="old outcome")
        self.assertNotIn("old outcome", self.st["delegations"][one].get("reply") or "")

    def test_multiple_commands_one_interim_report_and_no_loss_on_restart(self):
        did = self.task()
        self.ev("task.run_after", "check", after=[did], task="verify", **by("lead"))
        first, second = self.start(), self.start()
        self.ev("turn.result", "one", text="checking")
        self.ev("core.started", **CURRENT)
        self.read(self.finish(second, "lost"))
        self.ev("turn.result", "one", text="one left")
        self.assertFalse(self.reports())
        self.ev("run.stop_requested", first, **by("one"))
        self.read(self.finish(first, "stopped"))
        seq = self.ev("turn.result", "one", text="both accounted for")
        self.assertEqual(len(self.reports()), 1)
        self.assertIn("one left", self.reports()[0]["text"])
        self.ev("delegation.done", did, success=seq, **by("lead"))
        self.assertEqual(executors.promotable(self.st), ["check"])
        self.replay()

    def test_unread_write_cannot_release_report_or_let_the_setter_confirm_success(self):
        one = self.task()
        rid = self.start()
        mid = self.finish(rid, "not_started")
        self.ev("host.done", "one", do="type", message=mid, attempt=1, result="sent")
        seq = self.ev("turn.result", "one", text="waiting")
        self.assertFalse(self.reports())
        self.ev("delegation.done", one, reject=True, success=seq, **by("lead"))
        self.ev("turn.started", "one", marker=mid)
        self.ev("turn.result", "one", text="cannot start")
        self.assertEqual(len(self.reports()), 1)
        self.assertIn("cannot start", self.reports()[0]["text"])

    def test_reused_name_never_gets_the_previous_workers_log(self):
        did = self.task()
        rid = self.start()
        self.st["sessions"]["one"]["session_id"] = "different"
        mid = self.finish(rid)
        self.assertNotIn(mid, self.st["messages"])
        self.assertTrue(any(a["do"] == "task_note" and a["delegation"] == did and rid in a["text"] for a in self.actions))

    def test_identity_change_while_typing_marks_the_result_undeliverable(self):
        did = self.task()
        rid = self.start()
        mid = self.finish(rid)
        self.assertEqual(self.st["messages"][mid]["state"], "typing")
        self.st["sessions"]["one"]["session_id"] = "replacement"
        self.ev("core.started", **CURRENT)
        self.assertEqual(self.st["messages"][mid]["state"], "failed")
        self.assertEqual(len([a for a in self.actions if a["do"] == "task_note" and a["delegation"] == did
                              and rid in a["text"]]), 1)

    def test_sent_but_unread_marker_cannot_bind_a_replacement_session(self):
        did = self.task()
        mid = self.finish(self.start())
        self.ev("host.done", "one", do="type", message=mid, attempt=1, result="sent")
        self.st["sessions"]["one"].update(session_id="replacement", delegation=None, state="idle")
        self.ev("turn.started", "one", marker=mid)
        self.assertNotEqual(self.st["sessions"]["one"].get("delegation"), did)

    def test_timed_release_is_not_the_verified_result_after_a_worker_failure(self):
        did = self.task()
        rid = self.start()
        self.ev("turn.result", "one", text="checking")
        seq = self.ev("timer.fired", did, delay=1800)
        self.st["sessions"]["one"]["session_id"] = "other"
        self.finish(rid)
        self.ev("delegation.done", did, reject=True, success=seq, **by("lead"))

    def test_release_at_ceiling_is_not_a_successful_report(self):
        did = self.task()
        self.start()
        self.ev("turn.result", "one", text="waiting")
        seq = self.ev("timer.fired", did, delay=1800)
        self.assertEqual(len(self.reports()), 1)
        self.ev("delegation.done", did, reject=True, success=seq, **by("lead"))
