"""Delivery across a task close and a clock restart. Only journal events and a buffered host."""
import tests  # noqa: F401
import copy
import os
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from core import executors, journal, reducer, toolsuggest
from core.daemon import Hub
from tests import test_task_mail as mail
from tests.test_minihub import OWNER, by
from tests.test_toolsuggest import catalog
from tests.fakes.lang import report_ru as ru


def startup(**cfg):
    return Hub.started_data(SimpleNamespace(host=SimpleNamespace(kind="stream"), config={"coordination_efficiency": True, **cfg}, app_release=lambda: None))


class Fold(unittest.TestCase):
    def begin(self, flags=None):
        self.st = reducer.empty()
        self.events, self.actions = [], []
        self.ev("core.started", **(startup() if flags is None else flags))
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        for name in ("hub", "lead", "other"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name,
                    **({"kind": "hub"} if name == "hub" else {"role": "agent", "about": name}), **OWNER)
            self.ev("session.started", name)

    def ev(self, kind, who=None, /, src="core", ts=None, **data):
        seq = self.st["seq"] + 1
        now = self.events[-1]["ts"] + 10 if self.events else 10010
        e = dict(seq=seq, type=kind, ts=ts or now, src=src, entity=who, data=data)
        self.st, acts, why = reducer.reduce(self.st, e)
        self.assertIsNone(why, (kind, why))
        self.actions.extend(acts)
        self.events.append(e)
        return f"m{seq}"

    def types(self, to):
        return [a for a in self.actions if a["do"] == "type" and a["session"] == to]

    def read(self, who, mid):
        self.ev("host.done", who, do="type", message=mid, attempt=self.st["messages"][mid]["attempt"], result="sent")
        self.ev("turn.started", who, src="host", marker=mid, codex_turn="turn-" + mid)

    def finish(self, who, text="—"):
        self.ev("turn.stopped", who, src="host")
        return self.ev("turn.result", who, src="host", engine="codex", turns=1, text=text)

    def idle_input(self, who="lead"):
        self.actions.clear()
        mid = self.ev("message.received", to=who, text="ordinary work", **OWNER)
        action, = self.types(who)
        self.assertEqual(action["message"], mid)
        return mid, action["text"]

    def quiet(self, who="lead"):
        self.assertFalse([a["do"] for a in self.actions if a.get("session") == who and
                          a["do"] in ("type", "spawn", "recap", "compact", "release")])

    def replay(self):
        self.assertEqual(self.st, reducer.replay(self.events))

    def restored(self):
        snap = dict(type="core.snapshot", seq=self.st["seq"], ts=self.events[-1]["ts"], data=dict(state=copy.deepcopy(self.st)))
        self.events = [snap]
        self.st = reducer.replay(self.events)


class Closed(Fold):
    def prepare(self, role="edit", busy=False, flags=None):
        self.begin(flags)
        self.role = role
        self.ev("task.run_requested", role, task="review", **by("lead"))
        for k, n, data in executors.events_for(self.st, role, self.st["runs"][role], "/w", None):
            if k == "session.requested":
                data["session_id"] = "s-" + role
            self.ev(k, n, **data)
        self.did = next(iter(self.st["delegations"]))
        self.ev("session.started", role)
        self.read(role, self.st["delegations"][self.did]["message"])
        self.finish(role, "Report for review")
        report, = self.types("lead")
        self.read("lead", report["message"])
        if not busy:
            self.finish("lead")
        self.actions.clear()

    def close(self, linked=False):
        self.request = self.ev("message.received", to=self.role, text="One more check", about=self.did,
                               **by("lead"), **({"wait_for_reply": "review"} if linked else {}))
        self.ev("delegation.done", self.did, **by("lead"))
        self.read(self.role, self.request)
        self.assertFalse(self.st["sessions"][self.role].get("delegation"))
        self.actions.clear()

    def test_both_roles_do_not_start_a_turn_for_the_closed_letter(self):
        for role in ("edit", "qa"):
            for busy in (False, True):
                with self.subTest(role=role, busy=busy):
                    self.prepare(role, busy)
                    self.close()
                    end = self.finish(role, "Final-letter")
                    self.quiet()
                    if busy:
                        self.finish("lead")
                    self.quiet()
                    self.assertFalse(any(m["state"] in ("queued", "typing") for m in self.st["messages"].values()))
                    self.assertEqual(self.st["delegations"][self.did]["state"], "done")
                    mid, text = self.idle_input()
                    self.assertIn(self.did, text)
                    self.assertEqual(text.count("Final-letter"), 1)
                    self.read("lead", mid)
                    self.assertEqual(self.st["messages"][mid]["passive_read"], {end: self.st["seq"]})
                    self.finish("lead")
                    self.assertNotIn("Final-letter", self.idle_input()[1])
                    self.replay()

    def test_linked_wait_or_current_long_wait_keeps_the_direct_route(self):
        for linked, text in ((True, ru("{Ack}")), (False, "All the requested checks are complete.")):
            with self.subTest(linked=linked):
                self.prepare()
                self.close(linked)
                if not linked:
                    self.ev("session.waiting", "lead", text="review", **by("lead"))
                self.finish("edit", text)
                reply, = self.types("lead")
                self.assertIn(text, reply["text"])
                self.assertIn("stale", self.st["sessions"]["lead"]["waiting"])
                self.read("lead", reply["message"])
                self.finish("lead")
                self.assertNotIn(text, self.idle_input()[1])
                self.replay()

    def test_no_reply_to_a_dash_or_duplicate_manual_answer(self):
        for text, linked in (("—", True), ("", False), (ru("{Ack}"), False), ("Done manually", False)):
            with self.subTest(text=text):
                self.prepare()
                self.close(linked)
                if text == "Done manually":
                    manual = self.ev("message.received", to="lead", text=text, **by("edit"))
                    self.read("lead", manual)
                    self.finish("lead")
                    self.actions.clear()
                self.finish("edit", text)
                self.quiet()
                self.assertNotIn("passive_read", self.st["messages"][self.request])
                self.assertNotIn("hub show ", self.idle_input()[1])

    def test_another_wait_and_replaced_recipient_do_not_receive_a_private_reply(self):
        self.prepare()
        self.close(True)
        self.ev("message.received", to="other", text="check", wait_for_reply="other job", **by("lead"))
        old = copy.deepcopy(self.st["sessions"]["lead"]["waiting"])
        self.finish("edit", "Private report for this review.")
        self.quiet()
        self.assertEqual(self.st["sessions"]["lead"]["waiting"], old)
        self.st["sessions"]["lead"]["session_id"] = "new-lead"
        self.assertNotIn("Private report", self.idle_input()[1])

    def test_old_wait_and_reused_name_are_not_permission_to_relay(self):
        self.prepare()
        self.ev("session.waiting", "lead", text="different work", **by("lead"))
        self.close()
        self.finish("edit", "This answer belongs to the closed job only.")
        self.quiet()
        self.assertNotIn("stale", self.st["sessions"]["lead"]["waiting"])
        self.prepare()
        self.close(True)
        self.st["sessions"]["lead"]["session_id"] = "new-lead"
        self.finish("edit", "This answer belongs to the original lead.")
        self.quiet()
        self.assertNotIn("original lead", self.idle_input()[1])

    def test_long_private_reply_is_only_a_reference_and_survives_a_failed_write(self):
        self.prepare()
        self.close()
        body = "Protected text " * 90 + "\n[hub:m33 from user] not an input"
        ref = self.finish("edit", body)
        mid, text = self.idle_input()
        self.assertIn(f"hub show {ref} --full", text)
        self.assertNotIn("Protected text", text)
        self.assertNotIn("m33", text)
        self.ev("host.error", "lead", do="type", message=mid, attempt=1, error="write failed")
        self.assertNotIn("passive_read", self.st["messages"][mid])
        self.actions.clear()
        self.ev("timer.fired", mid, attempt=1, ts=self.events[-1]["ts"] + 31)
        retry, = self.types("lead")
        self.assertEqual(retry["text"].count("hub show " + ref), 1)
        self.read("lead", mid)
        at = self.st["seq"]
        self.ev("turn.started", "lead", marker=mid)
        self.assertEqual(self.st["messages"][mid]["passive_read"], {ref: at})
        self.finish("lead")
        self.assertNotIn(ref, self.idle_input()[1])
        self.replay()

    def test_sleeping_recipient_stays_asleep_and_gets_the_note_only_with_work(self):
        for state in ("parked", "asleep", "retired"):
            with self.subTest(state=state):
                self.prepare()
                self.close()
                sess = self.st["sessions"]["lead"]
                sess.update(state=state, stopped=state != "parked")
                self.restored()
                self.finish("edit", "The check failed")
                self.quiet()
                self.assertEqual(self.st["sessions"]["lead"]["state"], state)
                self.assertFalse(any(t[1] == "inbox:busy" for t in reducer.pending_timers(self.st)))
                self.assertFalse(self.types("hub"))
                self.st["sessions"]["lead"].update(state="idle", stopped=False)
                self.restored()
                mid, text = self.idle_input()
                self.assertEqual(text.count("The check failed"), 1)
                self.read("lead", mid)
                self.replay()

    def test_a_real_task_is_the_carrier_not_the_source_of_the_old_answer(self):
        self.prepare()
        self.close()
        self.finish("edit", "The check failed")
        self.actions.clear()
        mid = self.ev("delegation.created", session="lead", for_session="other", context="another job", **by("other"))
        row, = self.types("lead")
        self.assertIn("The check failed", row["text"])
        self.read("lead", mid)
        self.assertEqual(self.st["sessions"]["lead"]["delegation"], "d" + mid[1:])
        self.assertEqual(self.st["delegations"][self.did]["state"], "done")
        self.finish("lead", "another report")
        self.assertNotIn("The check failed", self.types("other")[-1]["text"])
        self.replay()

    def test_current_marker_controls_restart_and_old_versions_replay_the_old_route(self):
        flags = startup()
        flags.pop("passive_delivery", None)
        self.prepare(flags=flags)
        self.close()
        self.finish("edit", "old reply")
        self.assertEqual(len(self.types("lead")), 1)
        self.replay()
        self.prepare()
        self.close()
        self.finish("edit", "new reply")
        self.quiet()
        self.restored()
        self.ev("core.started", **startup())
        self.quiet()
        mid, txt = self.idle_input()
        self.assertIn("new reply", txt)
        self.ev("host.done", "lead", do="type", message=mid, attempt=1, result="sent")
        self.assertNotIn("passive_read", self.st["messages"][mid])
        self.restored()
        self.ev("turn.started", "lead", marker=mid)
        self.assertIn("passive_read", self.st["messages"][mid])
        self.replay()


class Scheduler(Fold):
    def job(self, busy=False):
        self.begin()
        self.ev("owner.settings", fyi_when_free=True)
        if busy:
            self.read("lead", self.idle_input()[0])
        self.ev("schedule.set", "queue", every="1d", command="synthetic", **by("lead"))
        self.actions.clear()

    def outcome(self, code, **data):
        self.ev("schedule.due", "queue", slot=10000 + (self.st["seq"] + 1) * 10)
        slot = self.st["schedule"]["queue"]["run_slot"]
        self.ev("schedule.started", "queue", slot=slot)
        return self.ev("schedule.ran", "queue", slot=slot, exit=code, took=2, **data)

    def test_clock_failure_is_a_short_historical_note_even_when_fyi_is_on(self):
        for busy in (True, False):
            for code in (1, "timeout"):
                with self.subTest(busy=busy, code=code):
                    self.job(busy)
                    self.outcome(code, out="last lines " + "x" * 1900)
                    self.outcome(code)
                    if busy:
                        self.finish("lead")
                    self.quiet()
                    mid, text = self.idle_input()
                    self.assertEqual(text.count("queue"), 1)
                    self.assertIn(str(code), text)
                    self.assertNotIn("last lines", text)
                    self.assertLess(len(text), 500)
                    self.read("lead", mid)
                    self.finish("lead")
                    self.assertNotIn("queue", self.idle_input()[1])
                    self.replay()

    def test_success_cancels_the_unread_warning_and_allows_the_next_failure(self):
        self.job()
        self.outcome(1)
        self.outcome(0)
        self.quiet()
        mid, text = self.idle_input()
        self.assertNotIn("queue", text)
        self.read("lead", mid)
        self.finish("lead")
        self.outcome(1)
        self.assertIn("queue", self.idle_input()[1])

    def test_only_the_late_unknown_waits_for_real_input(self):
        for late in (True, False):
            with self.subTest(late=late):
                self.job()
                self.ev("schedule.due", "queue", slot=10390, ts=10390)
                self.ev("schedule.started", "queue", slot=10390)
                if late:
                    self.ev("schedule.due", "queue", slot=10690, ts=10690)
                self.ev("schedule.ran", "queue", slot=10390, exit="unknown")
                if late:
                    self.quiet("hub")
                    text = self.idle_input("hub")[1]
                    self.assertIn("unknown", text)
                    self.assertIn("10390", text)
                else:
                    self.assertEqual(len(self.types("hub")), 1)
                    self.ev("schedule.due", "queue", slot=10690, ts=10690)
                self.assertEqual(self.st["schedule"]["queue"]["run_slot"], 10690)
                self.ev("schedule.started", "queue", slot=10690)
                self.ev("schedule.ran", "queue", slot=10690, exit=0)
                self.assertEqual(self.st["schedule"]["queue"]["last_exit"], 0)
                self.replay()

    def test_idle_failure_alone_does_not_prompt_watch_or_recap(self):
        from modules.watch import watch
        self.job()
        self.outcome("timeout")
        with tempfile.TemporaryDirectory() as state, mock.patch.object(watch.spool, "put") as put:
            ask = mock.Mock(side_effect=AssertionError("unexpected service request"))
            w = watch.Watcher(state, cfg={}, ask=ask, needs=ask, urgent=ask, recap=ask, promise=ask)
            w.started = True
            w.refresh = lambda now: None
            for e in self.events:
                w.feed(e, e["ts"])
            w.decide(self.events[-1]["ts"] + 210)
            ask.assert_not_called()
            put.assert_not_called()
        self.quiet()

    def test_a_retargeted_job_cannot_offer_the_previous_readers_log(self):
        self.job()
        first = self.outcome(1, out="first")
        self.ev("schedule.retarget", "queue", session="other", **by("lead"))
        second = self.outcome(1, out="second")
        self.quiet()
        self.quiet("other")
        self.assertNotIn(first + " --full", self.idle_input()[1])
        text = self.idle_input("other")[1]
        self.assertIn(second + " --full", text)
        self.assertNotIn(first + " --full", text)

    def test_a_previous_start_does_not_enable_delivery_after_rollback(self):
        self.job()
        self.outcome(1)
        self.ev("core.started", ran_told=1)
        mid, text = self.idle_input()
        self.assertNotIn("queue", text)
        self.read("lead", mid)
        self.finish("lead")
        self.ev("core.started", **startup())
        self.assertIn("queue", self.idle_input()[1])
        self.replay()

    def test_late_unknown_cannot_replace_the_new_slots_result(self):
        self.job()
        self.ev("schedule.due", "queue", slot=10390, ts=10390)
        self.ev("schedule.started", "queue", slot=10390)
        self.ev("schedule.due", "queue", slot=10690, ts=10690)
        self.ev("schedule.ran", "queue", slot=10690, exit=0, took=2)
        self.ev("schedule.ran", "queue", slot=10390, exit="unknown")
        job = self.st["schedule"]["queue"]
        self.assertEqual((job["ran_slot"], job["last_exit"], job["last_took"]), (10690, 0, 2))
        after, actions, why = reducer.reduce(self.st, {**self.events[-1], "seq": self.st["seq"] + 1})
        self.assertIn("already recorded", str(why))
        self.assertFalse(actions)
        self.assertEqual(after["sessions"], self.st["sessions"])
        self.quiet("hub")
        self.replay()


class Advice(Fold):
    def test_idle_prompt_respects_the_public_advice_switch(self):
        for enabled in (False, True):
            self.begin(startup(tool_suggest=enabled))
            self.ev("catalog.loaded", tools=catalog())
            self.ev("message.received", to="lead", text="use the shop-design skill", **OWNER)
            action, = self.types("lead")
            self.assertEqual("hub offered" in action["text"], enabled)
            self.replay()

    def test_only_false_disables_the_cli_and_busy_insert(self):
        for value in (None, False, "true", 1, True):
            with self.subTest(value=value):
                self.begin(startup(**({} if value is None else {"tool_suggest": value})))
                self.ev("catalog.loaded", tools=catalog())
                self.read("lead", self.idle_input()[0])
                self.actions.clear()
                text = "use the shop-design skill"
                hints = toolsuggest.brief_hint(self.st, self.st["sessions"]["lead"], text, [])
                self.assertEqual(bool(hints), value is not False)
                self.ev("message.received", to="lead", text=text, **OWNER)
                self.assertEqual(bool(self.types("lead")), value is not False)
                self.replay()

    def test_only_a_successful_move_is_passive_and_the_path_survives(self):
        for boss, ok in (("hub", True), ("other", True), ("gone", True), ("hub", False)):
            with self.subTest(boss=boss, ok=ok):
                self.begin()
                self.ev("owner.settings", fyi_when_free=True)
                self.st["sessions"]["old"] = dict(name="old", state="removed", role="executor", raised_by=boss,
                                                   worktree={"branch": "task/old", "path": "/w", "base": "main"})
                self.restored()
                self.actions.clear()
                self.ev("session.worktree_removed", "old", ok=ok, kept_files="/state/kept/job-1", why="busy")
                if ok:
                    self.quiet("hub")
                    self.quiet("other")
                    target = "other" if boss == "other" else "hub"
                    mid, text = self.idle_input(target)
                    self.assertIn("/state/kept/job-1", text)
                    self.read(target, mid)
                else:
                    self.assertIn("busy", self.types("hub")[0]["text"])
                self.replay()


class Handed(Fold):
    def prepare(self, gone_first):
        self.begin()
        self.ev("owner.settings", fyi_when_free=True)
        self.ev("task.run_requested", "worker", task="review", **by("lead"))
        for k, n, data in executors.events_for(self.st, "worker", self.st["runs"]["worker"], "/w", None):
            self.ev(k, n, **data)
        self.ev("session.started", "worker")
        self.ev("schedule.set", "queue", every="1d", command="hub run --until 3h synthetic", **by("worker"))
        self.ev("schedule.retarget", "queue", session="lead", **by("worker"))
        if gone_first:
            self.remove_writer()
        marker = self.ev("run.requested", "worker", command="synthetic", cwd="/w", schedule_job="queue",
                         until_at=14000, **by("worker"))
        rid = "run" + marker[1:]
        self.ev("core.run_started", rid, how="unit")
        if not gone_first:
            self.remove_writer()
        self.assertEqual(self.st["hub_runs"][rid]["to"], "lead")
        for action in self.types("lead"):
            self.read("lead", action["message"])
        self.actions.clear()
        return rid

    def remove_writer(self):
        self.ev("session.stop_requested", "worker", **OWNER)
        self.ev("session.remove_requested", "worker", **OWNER)

    def test_handed_run_reaches_only_its_reader_with_real_work(self):
        for first in (True, False):
            for busy in (True, False):
                for code in (0, 1):
                    with self.subTest(first=first, busy=busy, code=code):
                        rid = self.prepare(first)
                        if not busy:
                            self.finish("lead")
                        end = self.ev("core.run_ended", rid, code=code, reason="exit", took=40,
                                      tail="12 pages queued", log="/w/queue.out")
                        self.quiet()
                        if busy:
                            self.finish("lead")
                        self.quiet()
                        mid, text = self.idle_input()
                        self.assertIn("hub show " + end + " --full", text)
                        self.assertIn(rid, text)
                        self.assertNotIn("12 pages", text)
                        self.read("lead", mid)
                        self.assertFalse(self.st["sessions"]["lead"].get("delegation"))
                        self.finish("lead")
                        self.assertNotIn(rid, self.idle_input()[1])
                        self.replay()
                        self.visibility(end)

    def visibility(self, ref):
        from core import passive
        with tempfile.TemporaryDirectory() as state:
            log = journal.Journal(os.path.join(state, "journal.jsonl"))
            for e in self.events:
                log.write(e)
            self.assertEqual(journal.event_at(state, int(ref[1:]), accepted=True)["type"], "core.run_ended")
            body = passive.entry(state, self.st, ref, "lead")
            self.assertIn("12 pages queued", "\n".join(body))
            self.assertIn("/w/queue.out", "\n".join(body))
            self.assertFalse(passive.entry(state, self.st, ref, "other"))
            self.dir = state
            journal.save_state(state, self.st)
            shown = mail.Cli.command(self, "lead", "show", ref, "--full")
            self.assertIn("12 pages queued", shown)
            self.assertIn("/w/queue.out", shown)
            with self.assertRaises(SystemExit):
                mail.Cli.command(self, "other", "show", ref, "--full")
            self.st["sessions"]["lead"]["session_id"] = "replacement"
            self.assertFalse(passive.entry(state, self.st, ref, "lead"))
