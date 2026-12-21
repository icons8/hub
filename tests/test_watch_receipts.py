"""Only an unambiguous receipt tied to this turn can save an owner check."""
import os
from types import SimpleNamespace

from core import spool
from core.daemon import Hub
from modules.watch import watch
from tests import test_task_mail as mail
from tests.test_core_notices import by
from tests.fakes.lang import report_ru as ru


class Receipts(mail.Fixture):
    def setUp(self):
        super().setUp()
        tags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=SimpleNamespace(kind="stream"), app_release=lambda: None))
        self.begin(version=3, **{k: v for k, v in tags.items() if k not in
                                 ("coord_delivery", "notice_delivery", "run_delivery", "fyi_delivery")})
        self.wait = ru("{Await_question} job {about_revision} R7 {and_full_report}.")
        self.calls = []

    def queue(self):
        ref = self.ev("task.flow_requested", "job", task="Review R7.", wait_for_reply=self.wait,
                      hand_in="branch", steps="checks:int", result="count:int", **by("desk"))
        return ru("{Hub_request} №{seq} {to_launch} job {for} R7. {Assignment_pending}. {Wait_revision}.", seq=ref[1:])

    def assigned(self, waiting=True):
        self.launch(**({"wait_for_reply": self.wait} if waiting else {}))
        self.input(self.assign())
        return ru("{Hub_accepted} job {registered_wait}.")

    def monitor(self, text, *, snapshot=False, **fields):
        self.ev("turn.stopped", "desk", src="host")
        if snapshot:
            self.snapshot()
            events = [dict(type="core.snapshot", seq=self.st["seq"], ts=1010, data={"state": self.st})]
        else:
            events = list(self.events)
        self.ev("turn.result", "desk", src="host", engine="codex", turns=1, text=text,
                **dict({"subtype": "success"}, **fields))
        w = watch.Watcher(self.dir, cfg={}, needs=lambda q: self.calls.append(q) or {"needs": True, "ask": "Review"})
        w.started = True
        for e in events + self.events[-1:]:
            w.feed(e, e["ts"])
        return w

    def check(self, w, expected, now=1200):
        w.owner_needed(now)
        w.feed(self.events[-1], now + 1)
        w.owner_needed(now + 1)
        self.assertEqual(len(self.calls), expected)
        self.assertEqual([x["type"] for _, x in spool.take(os.path.join(self.dir, "spool"))],
                         ["watch.needs_owner"] * expected)
        self.assertFalse(w.results)

    def test_queue_receipt_does_not_disable_promise_or_step_tracking(self):
        w = self.monitor(self.queue())
        self.check(w, 0)
        self.assertIn("desk", w.promises)
        self.assertEqual(w.steps["desk"][-1]["type"], "turn.result")

    def test_assignment_after_snapshot_with_repeated_tail(self):
        w = self.monitor(self.assigned(), snapshot=True)
        self.check(w, 0)

    def test_same_prose_without_combined_wait_needs_owner_check(self):
        self.check(self.monitor(self.assigned(waiting=False)), 1)

    def test_wrong_receipt_number_needs_owner_check(self):
        self.check(self.monitor(self.queue().replace("№", "№9")), 1)

    def test_english_numbered_receipt_and_additions(self):
        seq = self.launch(wait_for_reply="Waiting for the worker's question.")
        text = f"Hub accepted request #{seq} for job. Assignment not yet confirmed. Waiting for the worker's question."
        for suffix in ("", " Confirm?", " Need your approval.", " Blocked.", " Timeout.", " Other status."):
            with self.subTest(suffix=suffix):
                self.replay_result(text + suffix, int(bool(suffix)))

    def test_other_target_or_another_wait_cannot_prove_this_receipt(self):
        text = self.assigned()
        self.replay_result(text.replace("job", "worker"), 1)
        self.ev("session.waiting", "desk", text=self.wait, **by("desk"))
        self.replay_result(text, 1)

    def test_assignment_in_flight_at_refresh_is_not_a_read_or_a_new_request(self):
        seq = self.launch(wait_for_reply=self.wait)
        text = ru("{Hub_request} №{seq} {to_assign} job {for} R7. {Launch_pending}. {Wait_worker_question}.", seq=seq)
        w = self.monitor(text)
        start = len(self.events)
        mid = self.assign()
        self.confirm(mid)
        def refresh(now):
            for event in self.events[start:]:
                w.feed(event, now)
        w.refresh = refresh
        self.check(w, 0, self.events[-1]["ts"])
        self.assertFalse(w.state["messages"][mid].get("read_seq"))

    def test_uncertain_result_cannot_suppress_a_check(self):
        self.check(self.monitor(self.assigned(), cut=True), 1)

    def test_assignment_no_longer_current_when_watch_checks(self):
        w = self.monitor(self.assigned())
        self.ev("turn.result", "job", src="host", text="Work blocked.")
        w.feed(self.events[-1], 1199)
        self.check(w, 1)

    def test_mixed_results_and_the_existing_minimum(self):
        receipt = self.assigned()
        for suffix in (ru(" {Decision_required}."), ru(" {Confirm}"), ru(" {Timeout}."), ru(" {Error}."), ru(" {Task_blocked}."),
                       " Proceed?", " Approval required.", " Error.", " Blocked.", " Timed out.",
                       ru(" {Wait_owner}."), " Please confirm.", ru(" {Other}."), ru("\n"
                                             "{Reply}")):
            with self.subTest(suffix=suffix):
                self.replay_result(receipt + suffix, 1)
        for question in ("Confirm the change?", ru("{Authorize}")):
            for n in (79, 80, 81):
                with self.subTest(question=question, length=n):
                    self.replay_result(question.rjust(n, "."), int(n >= 80))

    def replay_result(self, text, expected):
        old = self.st
        self.calls.clear()
        w = self.monitor(text)
        self.check(w, expected)
        for path, _ in spool.take(os.path.join(self.dir, "spool")):
            os.unlink(path)
        self.st = old
        del self.events[-2:]
