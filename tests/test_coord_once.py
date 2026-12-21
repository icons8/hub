"""Owner replies and the independent review share one result. No host process."""
from types import SimpleNamespace

from unittest import mock

from core import delegations, journal, passive, reducer, taskrec
from core.daemon import Hub
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by


class OwnerReview(mail.Fixture):
    command = mail.Cli.command

    def setUp(self):
        super().setUp()
        self.tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))

    def begin_review(self, legacy=False):
        self.ev("core.started", **dict(self.tags, coord_once=int(not legacy)))
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        for name in ("desk", "worker"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name,
                    **({"kind": "hub"} if name == "desk" else {}), **OWNER)
            self.ev("session.started", name)
        root = self.ev("message.received", to="desk", text="verify", **OWNER)
        self.confirm(root)
        self.ev("turn.started", "desk", marker=root, src="host")
        first = self.ev("delegation.created", session="worker", context="send review links",
                        **{"for": root}, **by("desk"))
        self.did = "d" + first[1:]
        self.trail()
        self.confirm(first)
        self.ev("turn.started", "worker", marker=first, src="host")
        self.ev("turn.result", "desk", src="host", text="Assigned.")
        return self.msg(first)["text"]

    def followup(self):
        initial = self.ev("turn.result", "worker", src="host", text="Initial status.")
        self.confirm(initial)
        self.ev("turn.started", "desk", marker=initial, src="host")
        self.ev("turn.result", "desk", src="host", text="—")
        return int(self.ev("turn.started", "worker", src="host")[1:])

    def material(self):
        self.links = " ".join(f"https://example.org/reports/{n}/data" for n in range(40))
        return self.command("worker", "task", "note", self.did, self.links)

    def finish_review(self):
        self.ev("turn.stopped", "worker", src="host")
        ref = self.ev("turn.result", "worker", text="Full findings.", src="host")
        self.trail()
        self.assertEqual(self.task().get("report_seq"), int(ref[1:]), self.task())
        self.assertEqual(self.st["sessions"]["worker"]["state"], "idle")
        return ref

    def test_long_materials_before_report_then_single_version_on_next_input(self):
        contract = self.begin_review()
        attempt = self.followup()
        receipt = self.material()
        self.assertIn(self.links, self.command("desk", "task", "show", self.did, "--full"))
        self.assertIn("review links in", contract)
        self.assertIn(f"desk, attempt #{attempt}", receipt)
        self.assertNotIn("report #", receipt)
        self.assertFalse(self.sent())
        ref = self.finish_review()
        self.assertFalse(self.sent())
        self.assertEqual(self.st["sessions"]["worker"]["owner_out"], int(ref[1:]))
        self.ev("owner.seen", "worker", seq=int(ref[1:]), **OWNER)
        self.ev("core.started", **self.tags)
        mid = self.ev("message.received", to="desk", text="Next check.", **OWNER)
        text, = [a["text"] for a in self.actions if a["do"] == "type"]
        self.assertEqual(text.count(f"hub show {ref} --full"), 1)
        self.assertIn(f"{self.did} --report {ref[1:]}", text)
        self.assertNotIn(self.links, text)
        self.confirm(mid)
        self.assertNotIn("passive_read", self.msg(mid))
        self.ev("turn.started", "desk", marker=mid, src="host")
        self.assertIn(ref, self.msg(mid)["passive_read"])
        self.assertIn("review", self.command("desk", "task", "show", self.did))
        self.command("desk", "task", "done", self.did, "--report", ref[1:])
        self.assertEqual(self.task()["state"], "done")
        self.assertNotIn("success_seq", self.task())
        self.assertIsNone(delegations.quiet(self.st, self.task()))
        self.assertEqual(self.st, reducer.replay(self.events))

    def task(self):
        return self.st["delegations"][self.did]

    def test_only_seen_current_version_can_skip_worker_reminder_not_review(self):
        self.begin_review()
        self.followup()
        self.material()
        ref = self.finish_review()
        self.assertEqual(delegations.quiet(self.st, self.task())[1], 0)
        self.ev("owner.seen", "worker", seq=int(ref[1:]), **OWNER)
        when, step, *_ = delegations.quiet(self.st, self.task())
        self.assertEqual(step, 1)
        self.ev("timer.fired", self.did, ts=when)
        self.assertEqual(len(self.sent()), 1)
        self.assertFalse(self.sent("worker"))
        self.assertIsNone(delegations.quiet(self.st, self.task()))

    def test_ordinary_news_before_result_and_without_result_are_never_filtered(self):
        self.begin_review()
        self.followup()
        self.material()
        mid = self.ev("message.received", to="desk", text=self.links, **by("worker"))
        self.assertEqual(self.sent(), [mid])
        self.confirm(mid)
        self.ev("turn.started", "desk", marker=mid, src="host")
        self.ev("turn.result", "worker", src="host", text="error", is_error=True)
        self.assertNotIn("passive_notes", self.st["sessions"]["desk"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_existing_input_gets_whole_material_by_reference_before_author_finishes(self):
        self.begin_review()
        self.followup()
        self.material()
        note = self.events[-1]
        ref = f"m{note['seq']}"
        mid = self.ev("message.received", to="desk", text="Independent check.", **OWNER)
        line, = [a["text"] for a in self.actions if a["do"] == "type"]
        self.assertIn(f"hub show {ref} --full", line)
        self.assertIn("report pending", line)
        self.confirm(mid)
        self.ev("turn.started", "desk", marker=mid, src="host")
        with mock.patch.object(journal, "event_at", return_value=note):
            self.assertIn(self.links, "\n".join(passive.entry(self.dir, self.st, ref, "desk")))
            self.assertFalse(passive.entry(self.dir, self.st, ref, "worker"))
        actual = self.finish_review()
        self.assertFalse(self.sent())
        self.assertIn("report #" + actual[1:], self.command("desk", "task", "show", self.did))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_changed_report_at_commit_rejects_stale_closure(self):
        self.begin_review()
        self.followup()
        self.material()
        ref = self.finish_review()
        self.ev("turn.started", "worker", src="host")
        self.material()
        new = self.finish_review()
        event = dict(seq=self.st["seq"] + 1, ts=1090, type="delegation.reviewed", entity=self.did,
                     data=dict(by("desk"), review_report=int(ref[1:])), src="session")
        state, actions, why = reducer.reduce(self.st, event)
        self.assertIn("changed", str(why))
        self.assertFalse(actions)
        self.assertEqual(state["delegations"][self.did]["report_seq"], int(new[1:]))
        self.assertEqual(state["delegations"][self.did]["state"], "replied")

    def test_wait_and_missing_report_do_not_establish_a_review(self):
        self.begin_review()
        self.followup()
        self.material()
        self.ev("session.waiting", "worker", text="Another check.", **by("worker"))
        self.assertIsNone(delegations.quiet(self.st, self.task()))
        self.assertNotIn("report", self.task()["owner_review"])
        self.assertNotIn("success_seq", self.task())
        self.assertFalse(self.sent())

    def test_initial_review_reuses_existing_notification(self):
        self.begin_review()
        self.material()
        ref = self.finish_review()
        self.assertEqual(self.sent(), [ref])
        self.assertIn(f"hub show {ref} --full", self.msg(ref)["text"])
        self.assertFalse(self.st["sessions"]["desk"].get("passive_notes"))
        with mock.patch.object(journal, "event_at", return_value=self.events[-1]):
            self.assertIn("Full findings.", passive.entry(self.dir, self.st, ref, "desk"))
            self.assertFalse(passive.entry(self.dir, self.st, ref, "worker"))

    def test_failed_carrier_can_retry_without_read_confirmation(self):
        self.begin_review()
        self.followup()
        self.material()
        ref = self.finish_review()
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        self.ev("host.error", "desk", do="type", message=mid, attempt=1, error="unavailable")
        self.assertNotIn("passive_read", self.msg(mid))
        self.assertIn(ref, self.st["sessions"]["desk"]["passive_notes"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_new_attempt_without_report_cannot_confirm_old_materials(self):
        self.begin_review()
        self.followup()
        self.material()
        old = self.finish_review()
        self.ev("turn.started", "worker", src="host")
        mid = self.ev("message.received", to="desk", text="New request.", **OWNER)
        self.assertEqual(self.sent(), [mid])
        self.assertNotIn("hub show " + old, self.actions[-1].get("text", ""))
        with self.assertRaises(SystemExit):
            self.command("desk", "task", "done", self.did, "--report", old[1:])
        self.assertNotEqual(self.task()["state"], "done")

    def test_old_start_is_unchanged(self):
        self.assertNotIn("review links in", self.begin_review(legacy=True))
        self.followup()
        self.material()
        self.finish_review()
        self.assertFalse(self.sent())
        self.assertNotIn("passive_notes", self.st["sessions"]["desk"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_report_closure_requires_actual_delivery_to_the_checker(self):
        self.begin_review()
        self.followup()
        self.material()
        ref = self.finish_review()
        mid = self.ev("message.received", to="desk", text="Separate work.", **OWNER)
        self.confirm(mid)
        with self.assertRaises(SystemExit):
            self.command("desk", "task", "done", self.did, "--report", ref[1:])
        self.ev("turn.started", "desk", marker=mid, src="host")
        self.command("desk", "task", "done", self.did, "--report", ref[1:])
        self.assertFalse(self.sent())
        answer = self.ev("turn.result", "desk", text="A separate useful answer.", src="host")
        self.assertEqual(self.st["sessions"]["desk"]["owner_out"], int(answer[1:]))
        self.assertEqual(self.st["sessions"]["worker"]["owner_out"], int(ref[1:]))
        self.assertEqual(self.task()["replies"], 2)
        self.assertIsNone(delegations.quiet(self.st, self.task()))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_material_index_does_not_replace_a_proved_incremental_view(self):
        self.begin_review()
        self.followup()
        self.material()
        self.finish_review()
        with mock.patch.object(taskrec, "changes", return_value="verified delta"):
            text = self.command("desk", "task", "show", self.did)
        self.assertIn("verified delta", text)
        self.assertNotIn(self.links, text)
        self.assertIn(self.links, self.command("desk", "task", "show", self.did, "--full"))

    def test_notice_for_initial_report_and_same_session_required(self):
        self.begin_review()
        self.material()
        ref = self.finish_review()
        self.confirm(ref)
        self.ev("turn.started", "desk", marker=ref, src="host")
        for field in ("desk", "worker"):
            session = self.st["sessions"][field]
            old = session["session_id"]
            session["session_id"] = "replacement"
            with self.assertRaises(SystemExit):
                self.command("desk", "task", "done", self.did, "--report", ref[1:])
            session["session_id"] = old
        with self.assertRaises(SystemExit):
            self.command("worker", "task", "done", self.did, "--report", ref[1:])
        self.command("desk", "task", "done", self.did, "--report", ref[1:])
        self.assertEqual(self.task()["state"], "done")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_late_carrier_does_not_attest_a_different_report(self):
        self.begin_review()
        self.followup()
        self.material()
        old = self.finish_review()
        mid = self.ev("message.received", to="desk", text="Independent news.", **OWNER)
        self.confirm(mid)
        self.ev("turn.started", "worker", src="host")
        self.command("worker", "task", "note", self.did, "Updated material.")
        new = self.finish_review()
        self.ev("turn.started", "desk", marker=mid, src="host")
        for ref in (old, new):
            with self.assertRaises(SystemExit):
                self.command("desk", "task", "done", self.did, "--report", ref[1:])
        self.assertNotEqual(self.task()["state"], "done")
        self.assertIn(new, self.st["sessions"]["desk"]["passive_notes"])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_another_owner_request_does_not_republish_or_consume_the_review(self):
        self.begin_review()
        self.followup()
        self.material()
        ref = self.finish_review()
        self.ev("owner.seen", "worker", seq=int(ref[1:]), **OWNER)
        for i in range(2):
            mid = self.ev("message.received", to="desk", text=f"Useful request {i}.", **OWNER)
            prompt, = [a["text"] for a in self.actions if a["do"] == "type"]
            self.assertEqual(prompt.count("hub show " + ref + " --full"), 1 - i)
            self.confirm(mid)
            self.ev("turn.started", "desk", marker=mid, src="host")
            if i:
                self.command("desk", "task", "done", self.did, "--report", ref[1:])
                self.assertFalse(self.sent())
            actual = self.ev("turn.result", "desk", text=f"Useful response {i}.", src="host")
            self.assertEqual(self.st["sessions"]["desk"]["owner_out"], int(actual[1:]))
            self.assertFalse(self.sent())
        self.assertEqual(self.task()["replied_seq"], int(ref[1:]))
        self.assertEqual(self.task()["state"], "done")
        self.assertIsNone(delegations.quiet(self.st, self.task()))
        self.assertEqual(self.st, reducer.replay(self.events))
