"""Core notices belong to a request. A replay must not invent delivery to an old process."""
import tests  # noqa: F401
import io
import json
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import reducer, taskrec, views
from core.daemon import Hub
from hooks.hub_hook import translate
from hosts import codex, streamjson
from tests import test_minihub
from tests.fakes.lang import report_ru as ru


OWNER = {"channel": "web", "owner": True}


def by(name):
    return {"channel": "session", "sender": name, "owner": False}


class Notices(unittest.TestCase):
    def setUp(self):
        self.st = reducer.empty()
        self.events, self.actions = [], []

    def ev(self, event_type, entity=None, ts=None, src="core", **data):
        seq = self.st["seq"] + 1
        ts = ts if ts is not None else (self.events[-1]["ts"] if self.events else 1000) + 1
        event = {"seq": seq, "ts": ts, "type": event_type, "entity": entity, "data": data, "src": src}
        self.events.append(event)
        self.st, self.actions, why = reducer.reduce(self.st, event)
        self.assertIsNone(why, (event_type, why))
        return f"m{seq}"

    def start(self, legacy=False, busy=True, version=2):
        self.ev("core.started", **({} if legacy else {"notice_delivery": version}))
        for name in ("desk", "worker"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name,
                    **({"kind": "hub"} if name == "desk" else {}), **OWNER)
            self.ev("session.started", name)
        if busy:
            self.head = self.ev("message.received", to="desk", text="prepare the report", **OWNER)
            self.ev("turn.started", "desk", marker=self.head)

    def sent(self, to="desk"):
        return [a["message"] for a in self.actions if a["do"] == "type" and a["session"] == to]

    def msg(self, mid):
        return self.st["messages"][mid]

    def timer(self, now):
        due = [t for t in reducer.pending_timers(self.st, now) if t[0] <= now and t[1] == "inbox:busy"]
        self.assertEqual(len(due), 1, due)
        deadline, name, attempt = due[0]
        self.ev("timer.fired", name, ts=now, attempt=attempt, n=attempt)
        return deadline, name, attempt

    def confirm(self, mid):
        self.ev("host.done", self.msg(mid)["session"], do="type", message=mid, attempt=1, result="sent")

    def owner_line(self, legacy=False):
        self.start(legacy=legacy)
        self.ev("turn.result", "desk", text="the first answer")
        self.ev("turn.started", "desk", prompt_head="busy")
        self.assertFalse(self.st["sessions"]["desk"].get("turn_owner"))
        mid = self.ev("message.received", to="desk", text="another observation", **OWNER)
        self.ev("message.weighed", mid, p=0.1, **OWNER)
        self.assertEqual(self.msg(mid)["attempt"], 0)
        self.assertFalse(self.msg(mid).get("urgent"))
        if legacy:
            snap = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot", "data": {"state": self.st}}
            self.st, self.events = reducer.replay([snap]), [snap]
            self.assertFalse(reducer.pending_timers(self.st, snap["ts"] + 60))
            self.ev("core.started", notice_delivery=1)
        return mid

    def read_at_host(self, engine, mid):
        # Only the process is a stand-in. Exercise each host's actual input and
        # its translation of the engine's read event back into a core fact.
        pipe = types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None, pid=1)
        if engine == "codex":
            host = codex.CodexHost.__new__(codex.CodexHost)
            proc = codex.CodexProcess(pipe, "s-desk", False)
            proc.thread, proc.turn = "thread", "running"
        else:
            host = streamjson.StreamHost.__new__(streamjson.StreamHost)
            proc = streamjson.StreamProcess(pipe)
        host.procs = {"desk": proc}
        (a,) = [a for a in self.actions if a["do"] == "type"]
        self.assertEqual(a["message"], mid)
        self.assertIn(f"[hub:{mid} from user]", a["text"])
        self.assertEqual(host.type("desk", a["text"], message=mid), "sent")
        self.assertEqual(host.type("desk", a["text"], message=mid), "already sent")
        item = json.loads(pipe.stdin.getvalue())
        self.confirm(mid)
        self.assertIn(mid, self.st["sessions"]["desk"]["inserted_unread"])
        if engine == "codex":
            self.assertEqual(item["method"], "turn/steer")
            self.assertEqual(item["params"]["expectedTurnId"], "running")
            event = {"type": "userMessage", "content": item["params"]["input"]}
            (fact,) = host._line("desk", {"method": "item/started", "params": {"item": event}})
            kind, name, data = fact
        else:
            self.assertEqual(item["message"]["role"], "user")
            name = "desk"
            kind, data = translate({"hook_event_name": "UserPromptSubmit", "prompt": item["message"]["content"]})
        self.assertEqual((kind, name, data["marker"]), ("turn.started", "desk", mid))
        self.ev(kind, name, **data)

    def test_quiet_owner_reaches_the_running_turn_and_keeps_the_reply_on_both_hosts(self):
        for legacy in (False, True):
            for engine in ("codex", "claude"):
                with self.subTest(legacy=legacy, engine=engine):
                    self.setUp()
                    mid = self.owner_line(legacy)
                    turn = self.st["sessions"]["desk"]["turn_seq"]
                    self.timer(self.msg(mid)["created"] + 30)
                    self.read_at_host(engine, mid)
                    sess = self.st["sessions"]["desk"]
                    self.assertEqual((sess["turn_seq"], sess["turn_root"], sess["turn_owner"]), (turn, mid, True))
                    self.assertNotIn(mid, sess.get("inserted_unread", []))
                    self.assertEqual(self.msg(mid)["from"], {"kind": "owner"})
                    self.assertEqual(self.msg(mid)["attempt"], 1)
                    late = {"seq": self.st["seq"] + 1, "ts": self.events[-1]["ts"] + 1, "type": "message.routed",
                            "entity": mid, "data": {"route": "now", **by("desk")}}
                    _, actions, why = reducer.reduce(self.st, late)
                    self.assertTrue(why)
                    self.assertFalse(actions)
                    self.ev("turn.result", "desk", text="Here is the answer to your observation.")
                    self.assertEqual(self.st["sessions"]["desk"]["owner_out"], self.st["seq"])
                    self.assertEqual(self.sent(), [])
                    self.assertEqual(reducer.replay(self.events), self.st)

    def test_manual_route_of_an_owner_letter_first_leaves_nothing_for_the_timer(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="one more thing", **OWNER)
        self.ev("message.weighed", mid, p=0.1, **OWNER)
        self.ev("message.routed", mid, route="now", **by("desk"))
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.ev("timer.fired", "inbox:busy", ts=self.msg(mid)["created"] + 30, attempt=0)
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.msg(mid)["attempt"], 1)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], mid)

    def test_coordinator_can_finish_after_handoff_and_take_each_answer_in_a_new_turn(self):
        # A reply arriving during the last few seconds of independent work is
        # already queued when the coordinator finishes. Neither case needs a poll.
        for version in (0, 1, 2):
            for early in (False, True):
                with self.subTest(version=version, early=early):
                    self.setUp()
                    self.start(legacy=not version, version=version)
                    self.ev("session.requested", "second", cwd="/w", session_id="s-second", **OWNER)
                    self.ev("session.started", "second")
                    second = self.ev("message.received", to="desk", text="check the totals", **OWNER)
                    self.ev("message.inject", second, **OWNER)
                    self.ev("turn.started", "desk", marker=second)
                    requests = {"worker": self.head, "second": second}
                    tasks = {}
                    for who, request in requests.items():
                        job = self.ev("delegation.created", session=who, context=who, **{"for": request}, **by("desk"))
                        tasks[who] = "d" + job[1:]
                        self.ev("turn.started", who, marker=job)
                    self.ev("session.waiting", "desk", text="both checks", **by("desk"))
                    turn = self.st["sessions"]["desk"]["turn_seq"]
                    if not early:
                        self.ev("turn.result", "desk", text="Assigned both checks.")
                        self.assertFalse(self.sent())
                    for who in reversed(requests):
                        did = tasks[who]
                        self.assertEqual(self.st["delegations"][did]["state"], "working")
                        status = self.ev("turn.result", who, text=f"{who} checked")
                        if early and who == "second":
                            self.assertFalse(self.sent())
                            self.ev("turn.result", "desk", text="Assigned both checks.")
                        self.assertEqual(self.sent(), [status])
                        self.assertEqual(self.msg(status)["task"], did)
                        self.confirm(status)
                        self.ev("turn.started", "desk", marker=status)
                        self.assertEqual((self.msg(status)["state"], self.msg(status)["attempt"]), ("delivered", 1))
                        self.assertGreater(self.st["sessions"]["desk"]["turn_seq"], turn)
                        turn = self.st["sessions"]["desk"]["turn_seq"]
                        task = self.st["delegations"][did]
                        self.assertEqual((task["state"], task["for"], task["reply"]),
                                         ("replied", requests[who], f"{who} checked"))
                        self.ev("delegation.done", did, **by("desk"))
                        self.ev("turn.result", "desk", text="—")
                        self.assertFalse(self.sent())
                    self.assertEqual(reducer.replay(self.events), self.st)

    def test_quiet_busy_inbox_drains_more_than_ten_with_one_timer_even_after_upgrade(self):
        for legacy in (False, True):
            with self.subTest(legacy=legacy):
                self.setUp()
                self.start(legacy=legacy)
                mids = []
                for i in range(14):
                    mid = self.ev("message.received", to="desk", text=f"report {i}", **by("worker"))
                    self.ev("message.weighed", mid, p=0.01, **OWNER)
                    mids.append(mid)
                if legacy:
                    old = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot",
                           "data": {"state": self.st}}
                    self.st = reducer.replay([old])
                    self.events = [old]
                    self.ev("core.started", notice_delivery=1)
                now = self.events[-1]["ts"]
                self.assertFalse(any(t[0] <= now for t in reducer.pending_timers(self.st, now)))
                deadline, timer, attempt = self.timer(now + 31)
                self.assertLessEqual(deadline, self.msg(mids[0])["created"] + 30)
                self.assertEqual(self.sent(), mids)
                for mid in mids:
                    self.confirm(mid)
                    self.assertEqual(self.msg(mid)["state"], "delivered")
                    self.assertEqual(self.msg(mid)["urgency"], 0.01)
                self.ev("timer.fired", timer, attempt=attempt)
                self.assertFalse(self.sent())
                self.ev("turn.started", "desk", marker=mids[0], also=mids[1:])
                self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
                self.ev("turn.stopped", "desk")
                self.assertFalse(self.sent())
                self.assertEqual(self.st, reducer.replay(self.events))

    def test_a_manual_push_beats_the_deadline_and_a_stale_timer_cannot_repeat_it(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="report", **by("worker"))
        timers = reducer.pending_timers(self.st, self.events[-1]["ts"])
        self.assertTrue(timers)
        self.ev("message.inject", mid, **OWNER)
        self.assertEqual(self.sent(), [mid])
        due, timer, attempt = timers[0]
        self.ev("timer.fired", timer, ts=due, attempt=attempt)
        self.assertFalse(self.sent())
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_deadline_skips_a_task_a_command_and_an_aside_without_starting_or_finishing_them(self):
        self.start(busy=False)
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.ev("turn.started", "worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        detail = self.ev("message.received", to="worker", text="a detail of that task", **by("desk"))
        command = self.ev("message.received", to="worker", text="/compact", **OWNER)
        aside = self.ev("message.received", to="worker", text="no wake", fyi=True, **by("desk"))
        mid = self.ev("message.received", to="worker", text="a plain letter", **by("other"))
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent("worker"), [mid])
        self.confirm(mid)
        self.assertEqual(self.msg(aside)["state"], "delivered")
        self.assertEqual(self.msg(command)["state"], "queued")
        self.assertEqual(self.msg(job)["state"], "queued")
        self.assertEqual(self.msg(detail)["state"], "queued")
        self.assertFalse(self.st["sessions"]["worker"].get("delegation"))
        self.ev("turn.result", "worker", text="unrelated")
        self.assertEqual(self.sent("worker"), [job])
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "working")

    def test_two_waiting_askers_still_receive_their_reply_when_their_letters_arrive_mid_turn(self):
        self.start(busy=False)
        for name in ("left", "right"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name, **OWNER)
            self.ev("session.started", name)
        first = self.ev("message.received", to="worker", text="first", **by("left"))
        self.ev("session.waiting", "left", text="worker", **by("left"))
        self.ev("turn.started", "worker", marker=first)
        second = self.ev("message.received", to="worker", text="second", **by("right"))
        self.ev("session.waiting", "right", text="worker", **by("right"))
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent("worker"), [second])
        self.confirm(second)   # no separate turn hook
        self.ev("turn.result", "worker", text="Here is the complete report on both questions, everything is ready.")
        relays = [m["session"] for m in self.st["messages"].values() if m.get("relay")]
        self.assertCountEqual(relays, ["left", "right"])

    def test_closed_tasks_report_is_still_delivered_without_changing_the_active_chain(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        reply = self.ev("turn.result", "worker", text="complete") + "x1"
        self.ev("delegation.done", "d" + job[1:], **by("desk"))
        other = self.ev("message.received", to="desk", text="important update", **OWNER)
        self.ev("message.inject", other, **OWNER)
        self.ev("turn.started", "desk", marker=other)
        self.timer(self.events[-1]["ts"] + 31)
        self.assertEqual(self.sent(), [reply])
        self.confirm(reply)
        self.ev("turn.started", "desk", marker=reply)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], other)
        self.assertEqual(self.msg(reply)["task"], "d" + job[1:])
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "done")

    def failed(self, name="job", who="desk"):
        self.ev("task.run_requested", name, task="make report", **by(who))
        return self.ev("task.run_failed", name, reason="copy unavailable")

    def raise_job(self, name="job", who="desk"):
        self.ev("task.run_requested", name, task="try report again", **by(who))
        self.ev("session.requested", name, executor=True, raised_by=who, cwd="/w", session_id="s-" + name)
        return self.ev("delegation.created", session=name, for_session=who, context="report", **by(who))

    def command(self, name="desk"):
        mid = self.ev("run.requested", name, command="check", cwd="/w", until_at=4800, **by(name))
        rid = "run" + mid[1:]
        self.ev("core.run_started", rid, how="unit")
        return rid

    def approve(self, tool):
        self.ev("tools.granted", "worker", tool=tool, **by("desk"))
        return self.ev("tools.approved", "worker", tool=tool, **OWNER)

    def handed_in(self, version=2):
        self.start(version=version)
        job = self.raise_job()
        self.ev("session.started", "job")
        self.ev("turn.started", "job", marker=job)
        self.ev("turn.result", "job", text="first report")
        self.ev("turn.stopped", "job")
        return "d" + job[1:]

    def resume(self, did):
        mid = self.ev("message.received", to="job", text="check again", about=did, wake=True, **by("desk"))
        self.ev("turn.started", "job", marker=mid)
        self.assertEqual(self.st["sessions"]["job"]["delegation"], did)
        self.assertEqual(self.st["delegations"][did]["state"], "replied")
        return mid

    def current_worker(self):
        did = self.handed_in()
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.st["sessions"]["job"]["engine"] = "codex"
        return did

    def test_local_hub_and_claude_keep_safe_results_in_the_requesting_turn(self):
        for name, engine in (("desk", "codex"), ("worker", "claude"), ("desk", "claude")):
            with self.subTest(name=name, engine=engine):
                self.setUp()
                self.start(busy=False)
                self.ev("core.started", notice_delivery=2, run_delivery=1)
                self.st["sessions"][name]["engine"] = engine
                head = self.ev("message.received", to=name, text="first", **OWNER)
                self.ev("turn.started", name, marker=head)
                rid = self.command(name)
                mid = self.ev("core.run_ended", rid, reason="exit", code=0)
                self.assertEqual(self.sent(name), [mid])
                self.confirm(mid)
                self.assertEqual(self.msg(mid)["state"], "delivered")
                if engine == "codex":
                    self.ev("turn.started", name, marker=mid)
                self.assertEqual(self.st["sessions"][name]["turn_marker"], head)
                rid = self.command(name)
                now = self.ev("message.received", to=name, text="second", now=True, **OWNER)
                late = self.ev("core.run_ended", rid, reason="exit", code=0)
                self.assertEqual(self.sent(name), [])
                self.ev("turn.started", name, marker=now)
                self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
                self.assertEqual(self.msg(late)["state"], "queued")
                self.ev("session.exited", name, code=1)
                self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_codex_recovers_only_unread_results_and_never_steals_an_fyi(self):
        did = self.current_worker()
        self.resume(did)
        aside = self.ev("message.received", to="job", text="for later", fyi=True, **by("desk"))
        read, lost = [self.ev("core.run_ended", self.command("job"), reason="exit", code=0) for _ in range(2)]
        for mid in (read, lost):
            self.confirm(mid)
        self.ev("turn.started", "job", marker=read)
        self.assertEqual(self.msg(aside)["state"], "aside")
        self.ev("session.exited", "job", code=1)
        self.assertEqual((self.msg(read)["state"], self.msg(lost)["state"]), ("delivered", "queued"))
        self.assertNotIn("auto_insert", self.msg(lost))

    def test_stopped_results_group_for_the_raiser_and_ride_with_manual_fyi_once(self):
        did = self.current_worker()
        self.resume(did)
        self.ev("session.compacting", "job", on=True)
        ids = [self.command("job") for _ in range(2)]
        ended = [self.ev("core.run_ended", rid, reason="exit", code=0) for rid in ids]
        self.ev("session.stop_requested", "job", **by("desk"))
        self.assertEqual([self.msg(mid)["state"] for mid in ended], ["failed", "failed"])
        notes = [m for m in self.st["messages"].values() if m["session"] == "desk" and m["state"] == "aside"
                 and all(rid in m["text"] for rid in ids)]
        self.assertEqual(len(notes), 1)
        mid = self.ev("message.fyi_now", "desk", **OWNER)
        self.assertEqual(self.sent("desk"), [mid])
        self.assertEqual(self.msg(notes[0]["id"])["state"], "delivered")
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.sent("desk"), [])

    def test_about_selects_a_working_held_task_beside_a_replied_one(self):
        other = self.current_worker()
        job = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        did = "d" + job[1:]
        self.ev("turn.started", "job", marker=job)
        self.ev("session.background", "job", id="wait", kind="bash", title="check")
        self.ev("turn.result", "job", text="waiting")
        self.ev("turn.stopped", "job")
        self.assertIn("bg_held", self.st["delegations"][did])
        msg = self.ev("message.received", to="job", text="continue", about=did, **by("desk"))
        self.ev("turn.started", "job", marker=msg)
        self.assertEqual(self.st["sessions"]["job"].get("delegation"), did)
        self.ev("session.background", "job", tasks=[])
        self.ev("turn.result", "job", text="final")
        self.assertEqual(self.st["delegations"][did]["reply"], "waiting\n\nfinal")
        self.assertEqual(self.st["delegations"][other]["reply"], "first report")

    def test_compaction_blocks_both_a_run_and_its_retry_until_safe(self):
        did = self.current_worker()
        head = self.resume(did)
        run = self.command("job")
        self.ev("session.compacting", "job", on=True)
        mid = self.ev("core.run_ended", run, reason="exit", code=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("session.compacted", "job")
        self.assertEqual(self.sent("job"), [mid])
        self.ev("host.error", "job", do="type", message=mid, attempt=1)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.compacting", "job", on=True)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.ev("session.compacting", "job", on=False)
        self.timer(self.events[-1]["ts"] + 1)
        self.assertEqual(self.sent("job"), [mid])
        self.ev("host.done", "job", do="type", message=mid, attempt=2, result="sent")
        self.ev("turn.started", "job", marker=mid)
        sess = self.st["sessions"]["job"]
        self.assertEqual((sess["turn_marker"], sess["delegation"]), (head, did))
        self.assertFalse(sess.get("run_unread"))
        self.ev("turn.result", "job", text="done")
        self.assertEqual(self.sent("job"), [])
        self.assertEqual(self.st["delegations"][did]["reply"], "done")

    def test_unread_owner_input_and_a_changed_chain_hold_the_outcome(self):
        self.start(busy=False)
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.st["sessions"]["worker"]["engine"] = "codex"
        head = self.ev("message.received", to="worker", text="first", **OWNER)
        self.ev("turn.started", "worker", marker=head)
        run = self.command("worker")
        now = self.ev("message.received", to="worker", text="second", now=True, **OWNER)
        mid = self.ev("core.run_ended", run, reason="exit", code=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.started", "worker", marker=now)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertEqual(self.st["sessions"]["worker"]["turn_root"], now)

    def test_previous_codex_manual_insert_stays_manual_across_a_snapshot(self):
        self.start(legacy=True, busy=False)
        self.st["sessions"]["worker"]["engine"] = "codex"
        self.ev("turn.started", "worker")
        run = self.command("worker")
        self.st = reducer.restore({"seq": self.st["seq"], "data": {"state": self.st}})
        mid = self.ev("core.run_ended", run, reason="exit", code=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("message.inject", mid, **OWNER)
        self.assertEqual(self.sent("worker"), [mid])
        self.ev("turn.started", "worker", marker=mid)
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.assertEqual((self.sent("worker"), self.msg(mid)["attempt"]), ([], 1))

    def test_old_held_line_is_not_retroactively_added_to_a_reply(self):
        self.start()
        job = self.raise_job()
        self.ev("session.started", "job")
        self.ev("turn.started", "job", marker=job)
        self.ev("session.background", "job", id="wait", kind="bash", title="check")
        self.ev("turn.result", "job", text="waiting")
        self.ev("turn.stopped", "job")
        self.ev("session.background", "job", tasks=[])
        self.ev("turn.started", "job", notice={"ended": ["wait"]})
        self.ev("turn.result", "job", text="done")
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["reply"], "done")

    def test_an_older_core_preserving_unknown_snapshot_keys_still_uses_its_own_rules(self):
        self.start(busy=False)
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.st["sessions"]["worker"]["engine"] = "codex"
        # An older binary started, set its own started_seq and wrote its snapshot.
        # That binary does not know the new field to remove it.
        self.st["started_seq"] = self.st["seq"] + 1
        self.st.pop("notice_delivery")
        self.st = reducer.restore({"seq": self.st["started_seq"] + 1, "data": {"state": self.st}})
        self.ev("turn.started", "worker")
        mid = self.ev("core.run_ended", self.command("worker"), reason="exit", code=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("message.inject", mid, **OWNER)
        self.assertEqual(self.sent("worker"), [mid])

    def test_followup_receives_each_command_in_that_turn_and_answers_the_named_task_once(self):
        did = self.handed_in()
        other = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        self.ev("turn.started", "job", marker=other)
        self.ev("turn.result", "job", text="other report")
        self.ev("turn.stopped", "job")
        head = self.resume(did)
        turn = self.st["seq"]
        for i in range(19):
            mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=i % 2, tail="checked")
            self.assertEqual(self.sent("job"), [mid])
            if i % 2:
                self.confirm(mid)
            self.ev("turn.started", "job", marker=mid)
            self.confirm(mid)
            self.assertEqual((self.msg(mid)["state"], self.msg(mid)["attempt"]), ("delivered", 1))
            sess = self.st["sessions"]["job"]
            self.assertEqual((sess["turn_seq"], sess["turn_head"], sess["delegation"]), (turn, head, did))
        self.ev("turn.result", "job", text="updated report")
        self.ev("turn.stopped", "job")
        self.assertEqual(self.sent("job"), [])
        replies = [m for m in self.st["messages"].values() if m.get("task") == did and m["session"] == "desk"]
        self.assertEqual(len(replies), 2)
        self.assertEqual(replies[-1]["text"], "updated report")
        self.assertEqual(self.st["delegations"]["d" + other[1:]]["reply"], "other report")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_followup_retries_only_the_failed_input_and_keeps_a_manual_push(self):
        did = self.handed_in()
        self.resume(did)
        mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=1)
        self.ev("host.error", "job", do="type", message=mid, attempt=1)
        self.assertEqual(self.msg(mid)["attempt"], 1)
        self.timer(self.events[-1]["ts"] + 30)
        self.assertEqual(self.sent("job"), [mid])
        self.confirm(mid)  # late receipt from the failed attempt
        self.assertEqual(self.msg(mid)["state"], "typing")
        self.ev("host.done", "job", do="type", message=mid, attempt=2, result="sent")
        self.ev("dialog.opened", "job")
        next_mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=0)
        self.ev("message.routed", next_mid, route="now", **by("desk"))
        self.ev("dialog.closed", "job")
        self.assertEqual(self.sent("job"), [next_mid])
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 40, attempt=0)
        self.assertEqual(self.sent("job"), [])
        self.assertEqual([self.msg(m)["attempt"] for m in (mid, next_mid)], [2, 1])

    def test_a_prior_turns_command_waits_even_on_the_same_working_task_or_without_a_task(self):
        for tasked in (True, False):
            with self.subTest(tasked=tasked):
                self.setUp()
                self.start()
                head = (self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
                        if tasked else self.ev("message.received", to="worker", text="first", **OWNER))
                self.ev("turn.started", "worker", marker=head)
                run = self.command("worker")
                self.ev("turn.result", "worker", text="")
                self.ev("turn.stopped", "worker")
                self.ev("turn.started", "worker")
                mid = self.ev("core.run_ended", run, reason="exit", code=0)
                self.assertEqual(self.sent("worker"), [])
                self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 60, attempt=0)
                self.assertEqual(self.sent("worker"), [])
                self.assertEqual(self.msg(mid)["state"], "queued")
                self.ev("turn.stopped", "worker")
                self.assertEqual(self.sent("worker"), [mid])

    def test_about_the_active_task_can_arrive_but_a_different_followup_and_its_detail_wait(self):
        did = self.handed_in()
        another = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        self.ev("turn.started", "job", marker=another)
        current = self.ev("message.received", to="job", about="d" + another[1:], text="detail", **by("desk"))
        later = self.ev("message.received", to="job", about=did, text="later", **by("desk"))
        more = self.ev("message.received", to="job", text="more", **by("desk"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("job"), [current])
        self.confirm(current)
        self.ev("turn.started", "job", marker=current)
        self.ev("turn.result", "job", text="another report")
        self.assertEqual(self.st["delegations"][did]["reply"], "first report")
        self.assertEqual(self.msg(more)["state"], "queued")
        self.assertEqual(self.msg(later)["state"], "typing")

    def test_an_explicit_reference_to_a_different_job_cannot_answer_the_latest_handed_in_task(self):
        did = self.handed_in()
        foreign = self.ev("delegation.created", session="worker", for_session="desk", context="other", **by("desk"))
        mid = self.ev("message.received", to="job", about="d" + foreign[1:], text="compare notes", **by("desk"))
        self.ev("turn.started", "job", marker=mid)
        out = self.ev("core.run_ended", self.command("job"), reason="exit", code=0)
        self.assertEqual(self.sent("job"), [out])
        self.ev("turn.started", "job", marker=out)
        self.ev("turn.result", "job", text="unrelated observation")
        self.assertEqual(self.st["delegations"][did]["reply"], "first report")
        self.assertEqual(self.st["delegations"]["d" + foreign[1:]]["state"], "working")

    def test_an_unknown_about_is_not_an_implicit_followup(self):
        did = self.handed_in()
        mid = self.ev("message.received", to="job", about="d9999", text="look this up", **by("desk"))
        self.ev("turn.started", "job", marker=mid)
        self.ev("turn.result", "job", text="unknown reference")
        self.assertEqual(self.st["delegations"][did]["reply"], "first report")

    def test_a_tool_restart_before_the_assignment_was_read_does_not_answer_it_twice(self):
        self.start()
        self.ev("turn.started", "worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": [], "server": {}}})
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        connected = self.ev("turn.stopped", "worker") + "x2"
        self.ev("turn.result", "worker", text="earlier work")
        self.ev("session.started", "worker")
        self.assertEqual(self.sent("worker"), [job])
        self.ev("turn.started", "worker", marker=job)
        self.ev("turn.result", "worker", text="the report")
        self.assertEqual(self.sent("worker"), [connected])
        self.ev("turn.started", "worker", marker=connected)
        self.ev("turn.result", "worker", text="already answered")
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["reply"], "the report")

    def test_a_real_child_reply_waits_for_its_parent_without_stealing_a_waiting_senders_answer(self):
        self.start()
        self.ev("session.requested", "peer", cwd="/w", session_id="s-peer", **OWNER)
        self.ev("session.started", "peer")
        head = self.ev("delegation.created", session="worker", for_session="desk", context="job", **by("desk"))
        self.ev("turn.started", "worker", marker=head)
        child = self.raise_job(who="worker")
        self.ev("session.started", "job")
        self.ev("turn.started", "job", marker=child)
        self.ev("turn.result", "worker", text="first report")
        question = self.ev("message.received", to="worker", text="other question", **by("peer"))
        self.ev("session.waiting", "peer", text="worker", **by("peer"))
        self.ev("turn.started", "worker", marker=question)
        report = self.ev("turn.result", "job", text="the child's report") + "x1"
        detail = self.ev("message.received", to="worker", text="detail", **by("job"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.result", "worker", text="This is the answer to the other question the peer asked.")
        self.assertEqual(self.sent("worker"), [report])
        self.assertEqual(self.msg(detail)["state"], "queued")
        self.ev("turn.started", "worker", marker=report)
        self.ev("turn.result", "worker", text="second report")
        self.assertEqual(self.st["delegations"]["d" + head[1:]]["reply"], "second report")
        self.assertEqual([m["session"] for m in self.st["messages"].values() if m.get("relay")], ["peer"])

    def test_retry_cannot_be_overtaken_by_the_same_sender_but_another_sender_is_independent(self):
        self.start()
        first = self.ev("message.received", to="desk", text="first", **by("worker"))
        second = self.ev("message.received", to="desk", text="second", **by("worker"))
        separate = self.ev("message.received", to="desk", text="separate", **OWNER)
        self.timer(self.msg(first)["created"] + 30)
        self.assertEqual(self.sent(), [first])
        self.ev("host.error", "desk", do="type", message=first, attempt=1)
        retry = self.events[-1]["ts"] + 30
        self.timer(self.msg(separate)["created"] + 30)
        self.assertEqual(self.sent(), [separate])
        self.confirm(separate)
        self.assertEqual(self.timer(retry)[0], retry)
        self.assertEqual(self.sent(), [first, second])

    def close_job(self, version=2):
        did = self.handed_in(version)
        handoff = self.ev("delegation.done", did, **by("desk"))
        self.ev("turn.started", "job", marker=handoff)
        return self.ev("turn.result", "job", text="HANDOFF-DONE\ncompleted")

    def test_a_closed_executors_handoff_stays_in_history_and_only_its_report_is_typed(self):
        mid = self.close_job()
        self.assertEqual(self.msg(mid).get("reason"), "superseded")
        self.assertIn("completed", self.msg(mid)["text"])
        self.assertEqual(self.msg(mid)["attempt"], 0)
        self.ev("turn.stopped", "desk")
        (report,) = self.sent()
        self.assertIn("first report", self.msg(report)["text"])
        self.ev("turn.started", "desk", marker=report)
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())

    def test_the_first_delivery_version_keeps_manual_now_and_only_reconciles_unsent_after_upgrade(self):
        mid = self.close_job(version=1)
        snapshot = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot",
                    "data": {"state": self.st}}
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("message.routed", mid, route="now", **by("desk"))
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.ev("core.started", notice_delivery=2)
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertEqual(reducer.replay(self.events), self.st)
        self.assertEqual(reducer.replay([snapshot, *self.events[-3:]])["messages"], self.st["messages"])
        self.st = reducer.replay([snapshot])
        self.ev("core.started", notice_delivery=2)
        self.assertEqual(self.msg(mid).get("reason"), "superseded")

    def test_version_one_snapshot_does_not_invent_an_insert_before_an_old_manual_route(self):
        did = self.handed_in(version=1)
        self.resume(did)
        rid = self.command("job")
        snap = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot", "data": {"state": self.st}}
        mid = self.ev("core.run_ended", rid, reason="exit", code=0)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("message.routed", mid, route="now", **by("desk"))
        self.ev("turn.started", "job", marker=mid)
        self.ev("core.started", notice_delivery=2)
        self.assertNotIn("auto_insert", self.msg(mid))
        self.assertEqual(self.msg(mid)["attempt"], 1)
        self.assertEqual(reducer.replay([snap, *self.events[-5:]])["messages"], self.st["messages"])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_an_unsent_outcome_from_version_one_cannot_enter_the_pre_restart_turn(self):
        did = self.handed_in(version=1)
        self.resume(did)
        mid = self.ev("core.run_ended", self.command("job"), reason="exit", code=1)
        self.ev("core.started", notice_delivery=2)
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual((self.msg(mid)["state"], self.msg(mid)["attempt"]), ("queued", 0))
        self.ev("turn.stopped", "job")
        self.assertEqual(self.sent("job"), [mid])
        self.assertNotIn("injected", self.msg(mid))

    def test_a_closed_tasks_standalone_reminder_expires_but_the_letter_and_detail_do_not(self):
        self.start(busy=False)
        self.ev("session.requested", "peer", cwd="/w", session_id="s-peer", **OWNER)
        self.ev("session.started", "peer")
        self.ev("turn.started", "peer")
        task = self.ev("delegation.created", session="worker", for_session="peer", context="job", **by("peer"))
        self.ev("turn.started", "worker", marker=task)
        actual = self.ev("message.received", to="peer", text="the final report", **by("worker"))
        reminder = self.ev("turn.result", "worker", text="the final report") + "x1"
        detail = self.ev("message.received", to="peer", text="one more thing", **by("worker"))
        self.ev("delegation.done", "d" + task[1:], **by("peer"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 30, attempt=0)
        self.assertEqual(self.sent("peer"), [actual, detail])
        self.assertEqual(self.msg(reminder).get("reason"), "superseded")
        self.ev("turn.started", "peer", marker=actual, also=[detail])
        self.ev("turn.stopped", "peer")
        self.assertFalse(self.sent("peer"))

    def test_raiser_gets_the_failure_once_in_its_turn(self):
        self.start()
        mid = self.failed()
        self.assertEqual(self.sent(), [mid])
        self.assertTrue(self.msg(mid)["injected"])
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], self.head)
        self.assertFalse(self.st["delegations"])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.raise_job()
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_a_failed_write_waits_for_normal_delivery_instead_of_losing_the_outcome(self):
        self.start()
        mid = self.ev("core.run_ended", self.command(), reason="exit", code=1)
        self.assertEqual(self.sent(), [mid])
        self.ev("host.error", "desk", do="type", message=mid, attempt=1, error="no process")
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertFalse(self.msg(mid).get("injected"))
        self.assertEqual(self.sent(), [])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertEqual(self.st["sessions"]["desk"]["turn_head"], mid)

    def test_the_host_confirmed_the_insert_but_no_separate_prompt_hook_fired(self):
        self.start()
        mid = self.failed()
        self.assertEqual(self.msg(mid)["state"], "typing")
        self.ev("host.done", "desk", do="type", message=mid, attempt=1, result="sent")
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertIn(mid, self.st["sessions"]["desk"]["inserted_unread"])
        self.ev("host.done", "desk", do="type", message=mid, attempt=1, result="sent")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.st["sessions"]["desk"]["inserted_unread"], [mid])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.msg(mid)["attempt"], 1)

    def test_waiting_failure_is_withdrawn_only_after_the_matching_retry(self):
        self.start()
        self.ev("dialog.opened", "desk")
        stale = self.failed()
        current = self.failed("other")
        self.raise_job("independent")
        self.assertEqual(self.msg(stale)["state"], "queued")
        self.raise_job()
        self.assertEqual(self.msg(stale)["state"], "failed")
        self.assertEqual(self.msg(stale)["attempt"], 0)
        self.assertIn("copy unavailable", self.msg(stale)["text"])
        self.ev("dialog.closed", "desk")
        self.assertEqual(self.sent(), [current])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertTrue(all(d["state"] == "working" for d in self.st["delegations"].values()))
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_same_name_with_a_different_raiser_does_not_resolve_the_failure(self):
        self.start()
        self.ev("dialog.opened", "desk")
        mid = self.failed()
        self.raise_job(who="worker")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.assertNotIn("injected", self.msg(mid))

    def test_only_the_latest_failure_of_the_same_request_needs_attention(self):
        self.start()
        self.ev("dialog.opened", "desk")
        previous = self.failed()
        latest = self.failed()
        self.ev("dialog.closed", "desk")
        self.assertEqual(self.sent(), [latest])
        self.assertEqual(self.msg(previous)["state"], "failed")

    def test_a_cancelled_executor_no_longer_awaits_a_queue_decision(self):
        self.start()
        self.ev("task.queue_paused", why="triage", **OWNER)
        mid = self.ev("task.run_requested", "extra", task="collect notes", **by("worker"))
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("task.run_cancelled", "extra", **by("worker"))
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())

    def test_runs_end_once_in_the_callers_turn_and_never_steal_another_task(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        work, helper = self.command("worker"), self.command()
        error = self.ev("core.run_ended", helper, reason="exit", code=127)
        self.assertEqual(self.sent(), [error])
        self.assertEqual(self.sent("worker"), [])
        self.assertNotIn("for_delegation", self.msg(error))
        self.assertEqual(self.st["hub_runs"][work]["state"], "running")
        ok = self.ev("core.run_ended", work, reason="exit", code=0, tail="passed")
        self.assertEqual(self.sent("worker"), [ok])
        self.assertEqual(self.sent(), [])
        self.assertIn("passed", self.msg(ok)["text"])
        self.ev("turn.started", "worker", marker=ok)
        did = "d" + job[1:]
        self.assertEqual(self.st["sessions"]["worker"]["delegation"], did)
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("turn.started", "desk", marker=error)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_an_outcome_for_an_earlier_turn_keeps_normal_delivery(self):
        self.start()
        rid = self.command()
        self.ev("turn.stopped", "desk")
        other = self.ev("message.received", to="desk", text="another matter", **OWNER)
        self.ev("turn.started", "desk", marker=other)
        mid = self.ev("core.run_ended", rid, reason="exit", code=1)
        self.assertEqual(self.sent(), [])
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [mid])
        self.assertEqual(self.msg(mid)["re"], self.head)

    def test_closing_the_task_withdraws_the_hubs_copy_but_keeps_the_owners_reply(self):
        self.start()
        job = self.ev("delegation.created", session="worker", context="report", **{"for": self.head}, **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        status = self.ev("turn.result", "worker", text="the report")
        did = "d" + job[1:]
        self.assertEqual(self.msg(status)["state"], "queued")
        self.ev("delegation.done", did, **by("desk"))
        self.assertEqual(self.msg(status)["state"], "failed")
        self.assertEqual(self.st["delegations"][did]["reply"], "the report")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_a_stopped_task_reaches_its_waiting_setter_in_the_same_chain(self):
        self.start()
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        self.ev("turn.started", "worker", marker=job)
        status = self.ev("turn.result", "worker", text="", is_error=True, subtype="error_during_execution")
        self.assertEqual(self.st["delegations"]["d" + job[1:]]["state"], "stopped")
        self.assertEqual(self.sent(), [status])
        self.ev("turn.started", "desk", marker=status)
        self.assertFalse(self.st["sessions"]["desk"].get("delegation"))
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_an_unrelated_command_cannot_finish_a_task_carried_over_an_empty_result(self):
        self.start()
        rid = self.command("worker")
        job = self.ev("delegation.created", session="worker", for_session="desk", context="report", **by("desk"))
        did = "d" + job[1:]
        self.ev("turn.started", "worker", marker=job)
        old = self.ev("core.run_ended", rid, reason="exit", code=1)
        self.assertEqual(self.sent("worker"), [])
        self.ev("turn.result", "worker", text="")
        self.assertEqual(self.sent("worker"), [old])
        self.ev("turn.started", "worker", marker=old)
        self.ev("turn.result", "worker", text="old command failed")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("turn.stopped", "worker")
        self.ev("turn.started", "worker")
        self.ev("turn.result", "worker", text="the real report")
        self.assertEqual(self.st["delegations"][did]["reply"], "the real report")
        replies = [m for m in self.st["messages"].values() if m.get("task") == did and m["session"] == "desk"]
        self.assertEqual(len(replies), 1)
        self.assertIn("the real report", replies[0]["text"])

    def test_approval_is_history_at_the_recipient_without_a_turn_for_the_hub(self):
        self.start(busy=False)
        self.ev("catalog.loaded", tools={t: {"kind": "mcp", "risk": ["external"]} for t in ("a", "b")})
        for t in ("a", "b"):
            mid = self.approve(t)
            self.assertEqual(self.sent(), [])
            self.assertNotIn(mid, self.st["messages"])
        reader = views.Reader()
        reader.feed_all(self.events)
        rows = reader.timeline("worker")["items"]
        for e in self.events:
            if e["type"] == "tools.approved":
                self.assertEqual(len([r for r in rows if r["seq"] == e["seq"] and r["kind"] == "sys"]), 1)
        self.assertCountEqual(self.st["sessions"]["worker"]["tools"], ["a", "b"])
        self.assertEqual(reader.state, self.st)

    def test_an_approval_for_a_sleeping_session_keeps_the_asleep_note_as_information(self):
        self.start(busy=False)
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        self.ev("session.parked", "worker", channel="core", why="idle")
        self.ev("tools.approved", "worker", tool="docs", **OWNER)
        self.assertFalse(self.sent())
        self.assertEqual(self.st["sessions"]["worker"]["state"], "parked")
        self.assertEqual([m["state"] for m in self.st["messages"].values() if m["session"] == "desk"], ["aside"])

    def test_a_tool_request_is_obsolete_when_the_decision_passes_to_the_owner(self):
        self.start()
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        mid = self.ev("tools.requested", "worker", tool="docs", why="urgent error", **by("worker"))
        self.assertEqual(self.sent(), [])
        self.ev("tools.granted", "worker", tool="docs", **by("desk"))
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.assertEqual(self.st["sessions"]["worker"]["requests"][0]["state"], "needs-owner")
        self.ev("tools.approved", "worker", tool="docs", **OWNER)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_a_login_withdraws_only_the_wait_it_resolved(self):
        self.start()
        mid = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"},
                      addr={"docs": {"fp": "aaa"}}) + "a1"
        self.ev("session.mcp", "desk", servers={"docs": "connected"}, addr={"docs": {"fp": "bbb"}})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "pending"})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])
        again = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.assertEqual(self.sent(), [again])

    def test_a_login_already_in_progress_does_not_prompt_the_coordinator_again(self):
        self.start()
        mid = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("mcp.login_requested", server="docs", session="worker", **by("desk"))
        self.ev("timer.fired", "inbox:busy", ts=self.events[-1]["ts"] + 31, attempt=0)
        self.assertEqual(self.sent(), [])
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")

    def test_a_failed_insert_is_retried_after_a_delay_if_the_turn_is_still_busy(self):
        self.start()
        mid = self.ev("message.received", to="desk", text="report", **by("worker"))
        self.timer(self.events[-1]["ts"] + 31)
        self.ev("host.error", "desk", do="type", message=mid, attempt=1, error="no process")
        failed_at = self.events[-1]["ts"]
        self.assertFalse(any(t[0] <= failed_at for t in reducer.pending_timers(self.st, failed_at)))
        self.timer(failed_at + 31)
        self.assertEqual(self.sent(), [mid])
        self.ev("host.done", "desk", do="type", message=mid, attempt=2, result="sent")
        self.ev("turn.stopped", "desk")
        self.assertFalse(self.sent())
        self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_the_same_login_wait_is_not_repeated_or_lost_after_a_change_of_servers(self):
        self.start()
        first = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("session.mcp", "worker", servers={})
        again = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("session.mcp", "worker", servers={"docs": "needs-auth"})
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [again])
        self.assertEqual(self.msg(first)["state"], "failed")

    def test_a_failed_reconnect_is_obsolete_when_the_server_is_up_again(self):
        self.start()
        self.ev("session.mcp", "worker", servers={"docs": "failed"})
        mid = self.ev("session.mcp_reconnected", "worker", server="docs", ok=False, error="refused")
        self.ev("session.mcp", "desk", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "queued")
        self.ev("session.mcp", "worker", servers={"docs": "connected"})
        self.assertEqual(self.msg(mid)["state"], "failed")
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [])

    def test_legacy_snapshot_reconciles_unsent_only_and_does_not_inject_into_a_dead_process(self):
        self.start(legacy=True)
        old, keep = self.failed(), self.failed("pending")
        self.raise_job()
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": ["external"]}})
        approved = self.approve("docs")
        login = self.ev("session.mcp", "worker", servers={"docs": "needs-auth"}) + "a1"
        self.ev("mcp.logged_in", "worker", server="docs")
        for mid in (old, keep, approved, login):
            self.assertEqual(self.msg(mid)["state"], "queued")
        self.assertEqual(reducer.replay(self.events), self.st)
        snapshot = {"seq": self.st["seq"], "ts": 1010, "type": "core.snapshot", "data": {"state": self.st}}
        self.st = reducer.replay([snapshot])
        self.events = [snapshot]
        self.ev("core.started", notice_delivery=1)
        self.assertEqual(self.sent(), [])
        for mid in (old, approved, login):
            self.assertEqual((self.msg(mid)["state"], self.msg(mid)["attempt"]), ("failed", 0))
        self.assertEqual(self.msg(keep)["state"], "queued")
        self.ev("core.started", notice_delivery=1)
        self.ev("session.exited", "desk", why="reconcile")
        self.ev("session.started", "desk")
        self.assertEqual(self.sent(), [keep])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_session_text_and_fields_cannot_bypass_the_watchdog(self):
        self.start()
        ordinary = self.ev("message.received", to="desk", text="error: could not raise executor",
                           notice={"kind": "task.run_failed"}, **by("worker"))
        self.assertEqual(self.sent(), [])
        self.ev("message.weighed", ordinary, p=0.05, **OWNER)
        urgent = self.ev("message.received", to="desk", text="progress?", **OWNER)
        self.ev("message.inject", urgent, **OWNER)
        self.assertEqual(self.sent(), [urgent])
        self.ev("turn.started", "desk", marker=urgent)
        self.ev("turn.stopped", "desk")
        self.assertEqual(self.sent(), [ordinary])
        self.assertEqual(self.msg(ordinary)["urgency"], 0.05)


class Coordination(unittest.TestCase):
    setUp, ev, timer = Notices.setUp, Notices.ev, Notices.timer
    msg, sent, confirm, raise_job = Notices.msg, Notices.sent, Notices.confirm, Notices.raise_job

    def begin(self, current=True, version=2, goal="verify the report", **features):
        self.ev("core.started", notice_delivery=2, run_delivery=1, fyi_delivery=1,
                **({"coord_delivery": version} if current else {}), **features)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        for name in ("desk", "worker"):
            self.ev("session.requested", name, cwd="/w", session_id="s-" + name,
                    **({"kind": "hub"} if name == "desk" else {}), **OWNER)
            self.ev("session.started", name)
        self.head = self.ev("message.received", to="desk", text=goal, **OWNER)
        self.ev("turn.started", "desk", marker=self.head)

    def job(self, name="job", who="desk"):
        mid = self.raise_job(name=name, who=who)
        self.ev("session.started", name)
        self.ev("turn.started", name, marker=mid)
        return "d" + mid[1:]

    def read(self, mid, to="desk"):
        self.assertEqual(self.sent(to), [mid])
        self.assertEqual(self.msg(mid)["state"], "typing")
        self.confirm(mid)
        self.ev("turn.started", to, marker=mid)
        self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_report_and_correction_reach_the_active_turn_before_the_watch_pass(self):
        from modules.watch.watch import Watcher
        self.begin()
        turn = self.st["sessions"]["desk"]["turn_seq"]
        did = self.job()
        status = self.ev("message.received", to="desk", text="first pass incomplete", **by("job"))
        with mock.patch.object(Watcher, "refresh"):
            w = Watcher(".", {}, urgent=lambda _: self.fail("weighed a reply to the current turn"))
            w.state = self.st
            w.inject(1100)
        self.read(status)
        update = self.ev("message.received", to="job", about=did, text="include missing items", **by("desk"))
        self.read(update, "job")
        line = "first pass failed"
        report = self.ev("turn.result", "job", text=line) + "x1"
        self.read(report)
        self.assertEqual(self.msg(report)["from"], {"kind": "session", "name": "job"})
        self.assertEqual((self.msg(report)["task"], self.msg(report)["text"].split("\n\n")[0]), (did, line))
        desk = self.st["sessions"]["desk"]
        self.assertEqual((desk["turn_seq"], desk["turn_root"], desk["turn_head"]), (turn, self.head, self.head))
        self.ev("timer.fired", "inbox:busy", ts=1200)
        self.ev("turn.result", "desk", text="checked independently")
        self.assertEqual(self.sent(), [])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_only_the_full_same_report_is_already_sent_even_if_the_prefix_matches(self):
        for ending in ("A", "B"):
            with self.subTest(ending=ending):
                self.setUp()
                self.begin()
                did = self.job()
                prefix = "step " * 400
                first = self.ev("message.received", to="desk", text=prefix + "A", **by("job"))
                self.ev("turn.started", "desk", marker=first)
                self.ev("turn.result", "job", text=prefix + ending)
                replies = [m["text"].split("\n\n")[0] for m in self.st["messages"].values()
                           if m.get("task") == did and m.get("from", {}).get("name") == "job"]
                self.assertEqual(replies, [] if ending == "A" else [prefix + "B"])

    def test_two_subtasks_with_the_same_root_and_setter_keep_distinct_results(self):
        self.begin()
        a = self.job("left")
        b = self.job("right")
        for name, did in (("left", a), ("right", b)):
            mid = self.ev("turn.result", name, text="same report") + "x1"
            self.read(mid)
            self.assertEqual((self.msg(mid)["task"], self.st["delegations"][did]["root"]), (did, self.head))

    def test_plain_clarification_follows_read_status_even_mid_turn_and_reports_go_to_their_setters(self):
        self.begin()
        parent = self.ev("delegation.created", session="worker", for_session="desk", context="verify", **by("desk"))
        self.ev("turn.started", "worker", marker=parent)
        did = self.job(who="worker")
        status = self.ev("message.received", to="worker", text="checking", **by("job"))
        self.read(status, "worker")
        detail = self.ev("message.received", to="job", text="also verify the totals", **by("worker"))
        self.read(detail, "job")
        result = self.ev("turn.result", "job", text="totals checked") + "x1"
        self.read(result, "worker")
        self.assertEqual(self.msg(result)["task"], did)
        reply = self.ev("turn.result", "worker", text="verified independently") + "x1"
        self.read(reply)
        self.assertEqual(self.msg(reply)["task"], "d" + parent[1:])

    def test_a_status_from_another_turn_cannot_promote_a_generic_letter_to_a_new_job(self):
        self.begin()
        self.job()
        status = self.ev("message.received", to="desk", text="checking", **by("job"))
        self.read(status)
        self.ev("turn.result", "job", text="first")
        second = self.ev("delegation.created", session="job", for_session="desk", context="verify", **by("desk"))
        self.ev("turn.started", "job", marker=second)
        message = self.ev("message.received", to="job", text="checking", **by("desk"))
        self.assertEqual(self.msg(message)["state"], "queued")

    def test_an_insert_does_not_hide_work_done_before_the_reply_from_recap(self):
        self.begin()
        self.job()
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={"file_path": "/report"})
        first = self.ev("message.received", to="desk", text="found errors", **by("job"))
        self.read(first)
        self.ev("turn.result", "desk", text="checked the source")
        self.assertIn({"do": "recap", "session": "desk"}, self.actions)

    def test_a_late_write_receipt_does_not_repeat_an_input_the_host_already_read(self):
        self.begin()
        self.job()
        mid = self.ev("message.received", to="desk", text="update", **by("job"))
        self.assertEqual(self.sent(), [mid])
        self.ev("turn.started", "desk", marker=mid)
        self.confirm(mid)
        self.ev("timer.fired", mid, ts=1150, attempt=1)
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.ev("session.exited", "desk", code=1)
        self.ev("session.started", "desk")
        self.assertNotIn(mid, self.sent())

    def test_a_changed_task_cannot_consume_the_first_tasks_result_even_with_the_same_root(self):
        self.begin()
        p1 = self.ev("delegation.created", session="worker", for_session="desk", context="first", **by("desk"))
        p2 = self.ev("delegation.created", session="worker", for_session="desk", context="second", **by("desk"))
        self.ev("turn.started", "worker", marker=p1)
        self.job(who="worker")
        self.ev("turn.result", "worker", text="handed off")
        self.ev("turn.started", "worker", marker=p2)
        report = self.ev("turn.result", "job", text="first report") + "x1"
        self.assertEqual(self.sent("worker"), [])
        self.assertEqual(self.msg(report)["state"], "queued")
        self.ev("timer.fired", "inbox:busy", ts=1200)
        self.assertNotIn(report, self.sent("worker"))
        self.ev("turn.result", "worker", text="second report")
        self.assertIn(report, self.sent("worker"))
        self.ev("turn.started", "worker", marker=report)
        self.assertEqual(self.st["sessions"]["worker"]["delegation"], "d" + p1[1:])

    def test_a_receipt_for_the_same_report_keeps_the_task_but_does_not_repeat_the_report(self):
        self.begin()
        did = self.job()
        report = "missing item in the export"
        first = self.ev("message.received", to="desk", text=report, **by("job"))
        self.read(first)
        self.ev("turn.result", "job", text=report)
        messages = [m for m in self.st["messages"].values() if m["session"] == "desk"]
        self.assertEqual([m["id"] for m in messages if report in m["text"]], [first])
        receipt, = [m for m in messages if m.get("task") == did]
        self.assertIn(first, receipt["text"])
        self.assertIn(did, receipt["text"])
        self.assertEqual(self.st["delegations"][did]["reply"], report)

    def test_the_hub_alias_is_the_same_setter_and_does_not_get_an_echo(self):
        self.begin()
        self.job()
        first = self.ev("message.received", to="hub", text="files complete", **by("job"))
        self.read(first)
        self.ev("turn.result", "job", text="files complete")
        self.assertEqual([m["id"] for m in self.st["messages"].values()
                          if m["session"] == "desk" and "files complete" in m["text"]], [first])

    def test_an_identical_line_on_another_task_cannot_consume_a_held_report(self):
        self.begin()
        did = self.job()
        self.ev("session.background", "job", id="wait", kind="bash", title="check")
        self.ev("turn.result", "job", text="one item missing")
        self.ev("turn.stopped", "job")
        another = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        self.ev("turn.started", "job", marker=another)
        self.ev("message.received", to="desk", text="one item missing", **by("job"))
        self.ev("turn.result", "job", text="second report")
        self.ev("turn.stopped", "job")
        self.ev("session.background", "job", tasks=[])
        self.ev("turn.started", "job", notice={"ended": ["wait"]})
        self.ev("turn.result", "job", text="checked")
        self.assertEqual(self.st["delegations"][did]["reply"], "one item missing\n\nchecked")

    def test_urgent_owner_input_changes_the_chain_before_an_earlier_request_returns(self):
        self.begin()
        self.job()
        owner = self.ev("message.received", to="desk", text="new subject", now=True, **OWNER)
        self.assertEqual(self.sent(), [owner])
        self.ev("turn.started", "desk", marker=owner)
        result = self.ev("turn.result", "job", text="old result") + "x1"
        self.assertEqual(self.msg(result)["state"], "queued")
        self.timer(1200)
        self.read(result)
        self.assertEqual(self.st["sessions"]["desk"]["turn_root"], owner)

    def test_shared_root_does_not_authorize_another_assignment_or_its_details(self):
        self.begin()
        first = self.job()
        second = self.ev("delegation.created", session="job", for_session="desk", context="another", **by("desk"))
        other = "d" + second[1:]
        self.assertEqual(self.st["delegations"][first]["root"], self.st["delegations"][other]["root"])
        detail = self.ev("message.received", to="job", about=other, text="same update", **by("desk"))
        self.assertEqual(self.sent("job"), [])
        self.ev("timer.fired", "inbox:busy", ts=1120)
        self.assertEqual([self.msg(m)["state"] for m in (second, detail)], ["queued", "queued"])
        self.ev("turn.result", "job", text="first report")
        self.assertEqual(self.sent("job"), [second])
        self.assertIsNone(self.st["delegations"][other]["reply"])

    def test_an_answer_to_a_letter_from_this_turn_needs_no_poll_but_an_unrelated_letter_waits(self):
        self.begin()
        question = self.ev("message.received", to="worker", text="check the report", **by("desk"))
        self.ev("turn.started", "worker", marker=question)
        answer = self.ev("message.received", to="desk", text="found errors", **by("worker"))
        self.assertEqual(self.msg(answer)["state"], "typing", (self.msg(question), self.msg(answer)))
        self.read(answer)
        self.ev("turn.result", "desk", text="verified")
        self.ev("turn.started", "desk")
        other = self.ev("message.received", to="desk", text="found errors", **by("worker"))
        self.assertEqual(self.msg(other)["state"], "queued")
        self.timer(1200)
        self.assertEqual(self.sent(), [other])

    def test_a_failed_write_waits_for_retry_and_blocks_a_later_result(self):
        self.begin()
        self.job()
        first = self.ev("message.received", to="desk", text="update", **by("job"))
        self.assertEqual(self.sent(), [first])
        self.ev("host.error", "desk", message=first, do="type", attempt=1)
        result = self.ev("turn.result", "job", text="another result") + "x1"
        self.assertEqual(self.sent(), [])
        self.timer(1200)
        self.assertEqual(self.sent(), [first, result])
        self.confirm(first)   # stale confirmation of attempt 1
        self.assertEqual(self.msg(first)["state"], "typing")
        self.ev("turn.started", "desk", marker=first)
        self.ev("turn.started", "desk", marker=result)
        self.ev("turn.result", "desk", text="done")
        self.assertFalse(self.sent())

    def test_only_unread_insertions_return_after_a_crash_even_if_the_write_was_confirmed(self):
        for receipt in ("none", "write", "read"):
            with self.subTest(receipt=receipt):
                self.setUp()
                self.begin()
                self.job()
                mid = self.ev("message.received", to="desk", text="update", **by("job"))
                self.assertEqual(self.sent(), [mid])
                if receipt != "none":
                    self.confirm(mid)
                if receipt == "read":
                    self.ev("turn.started", "desk", marker=mid)
                self.st = reducer.restore({"type": "core.snapshot", "data": {"state": reducer.copy_state(self.st)},
                                           "seq": self.st["seq"], "ts": self.events[-1]["ts"]})
                self.ev("session.exited", "desk", code=1)
                self.assertEqual(self.msg(mid)["state"], "delivered" if receipt == "read" else "queued")
                self.ev("session.started", "desk")
                self.assertEqual(self.sent().count(mid), int(receipt != "read"))

    def test_expired_codex_steer_resubmits_ordinary_mail_as_one_start(self):
        self.begin()
        self.job()
        mid = self.ev("message.received", to="desk", text="update", **by("job"))
        self.assertEqual(self.sent(), [mid])
        text = next(a["text"] for a in self.actions if a["do"] == "type")
        pipe = types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None, pid=1)
        host = codex.CodexHost.__new__(codex.CodexHost)
        proc = codex.CodexProcess(pipe, "s-desk", False)
        proc.thread, proc.turn, proc.model = "thread", "expired", "test"
        host.procs = {"desk": proc}
        self.assertEqual(host.type("desk", text, message=mid), "sent")
        self.confirm(mid)
        self.ev("turn.result", "desk", text="finished")
        host._line("desk", {"id": 1, "error": {"message": "stale turn"}})
        self.assertEqual(host.type("desk", text, message=mid), "already sent")
        steer, start = map(json.loads, pipe.stdin.getvalue().splitlines())
        self.assertEqual((steer["method"], start["method"]), ("turn/steer", "turn/start"))
        self.assertEqual(start["params"]["input"], steer["params"]["input"])
        item = {"type": "userMessage", "content": start["params"]["input"]}
        ((kind, name, data),) = host._line("desk", {"method": "item/started", "params": {"item": item}})
        self.ev(kind, name, **data)
        self.ev("timer.fired", "inbox:busy", ts=1200)
        self.assertFalse(self.sent())
        self.assertNotIn(mid, self.st["sessions"]["desk"].get("run_unread", []))
        self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_older_start_replay_upgrade_and_rollback_even_with_an_unknown_snapshot_key(self):
        self.begin(current=False)
        self.job()
        old = self.ev("message.received", to="desk", text="update", **by("job"))
        self.assertEqual(self.msg(old)["state"], "queued")
        self.assertEqual(reducer.replay(self.events), self.st)
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=1)
        self.assertFalse(self.sent())
        self.ev("turn.result", "desk", text="end")
        self.assertEqual(self.sent(), [old])
        self.ev("turn.started", "desk", marker=old)
        self.job("second")
        line = self.ev("message.received", to="desk", text="update", **by("second"))
        self.read(line)
        previous = self.st["started_seq"]
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.st["coord_delivery_seq"] = previous
        self.ev("turn.result", "desk", text="end")
        self.ev("turn.started", "desk")
        self.job("third")
        undo = self.ev("message.received", to="desk", text="update", **by("third"))
        self.assertEqual(self.msg(undo)["state"], "queued")


class CoordinationScope(unittest.TestCase):
    setUp, ev, timer = Notices.setUp, Notices.ev, Notices.timer
    msg, sent, confirm, raise_job = Notices.msg, Notices.sent, Notices.confirm, Notices.raise_job
    begin, job, read = Coordination.begin, Coordination.job, Coordination.read

    def test_only_the_named_task_takes_the_correction_even_if_watch_would_rush_it(self):
        self.begin(version=2)
        first = self.job()
        second = self.ev("delegation.created", session="job", for_session="desk", context="another", **by("desk"))
        other = "d" + second[1:]
        correction = self.ev("message.received", to="job", about=other, text="include totals", **by("desk"))
        self.assertIsNotNone(reducer.inject_refused(self.st, self.msg(correction)))
        now = self.ev("message.received", to="job", about=first, text="include sources", **by("desk"))
        self.read(now, "job")
        self.assertEqual(self.msg(correction)["state"], "queued")
        self.ev("turn.result", "job", text="first report")
        self.assertEqual(self.sent("job"), [second])
        self.ev("turn.started", "job", marker=second)
        self.read(correction, "job")
        self.ev("turn.result", "job", text="second report with totals")
        self.assertEqual([self.st["delegations"][did]["reply"] for did in (first, other)],
                         ["first report", "second report with totals"])

    def test_short_receipt_links_to_the_exact_original_and_never_to_the_other_assignment(self):
        self.begin(version=2)
        first = self.job()
        next_task = self.ev("delegation.created", session="job", for_session="desk", context="next", **by("desk"))
        other = "d" + next_task[1:]
        report = "The inventory is incomplete"
        line = self.ev("message.received", to="desk", text=report, **by("job"))
        self.read(line)
        receipt = self.ev("turn.result", "job", text=report)
        self.assertEqual(self.msg(receipt)["task"], first)
        self.assertIn(line, self.msg(receipt)["text"])
        self.assertNotIn(report, self.msg(receipt)["text"])
        self.ev("turn.started", "job", marker=next_task)
        result = self.ev("turn.result", "job", text=report) + "x1"
        self.assertEqual(self.msg(result)["task"], other)
        self.assertIn(report, self.msg(result)["text"])

    def test_explicit_priority_follows_its_queued_assignment_never_the_other_one(self):
        self.begin()
        self.job()
        next_task = self.ev("delegation.created", session="job", for_session="desk", context="other", **by("desk"))
        detail = self.ev("message.received", to="job", about="d" + next_task[1:], text="urgent correction",
                         now=True, **by("desk"))
        self.assertEqual(self.sent("job"), [])
        self.ev("turn.result", "job", text="first report")
        self.assertEqual(self.sent("job"), [next_task])
        self.ev("turn.started", "job", marker=next_task)
        self.assertEqual(self.sent("job"), [detail])
        self.assertTrue(self.msg(detail)["urgent"])
        self.ev("turn.started", "job", marker=detail)
        self.ev("timer.fired", "inbox:busy", ts=1200)
        self.assertFalse(self.sent("job"))

    def test_watch_cannot_inject_the_followup_before_a_task_queued_behind_a_plain_letter(self):
        self.begin()
        mid = self.ev("message.received", to="worker", text="other work", **by("desk"))
        self.ev("turn.started", "worker", marker=mid)
        task = self.ev("delegation.created", session="worker", for_session="desk", context="another", **by("desk"))
        note = self.ev("message.received", to="worker", text="urgent", about="d" + task[1:], **by("desk"))
        self.assertIsNotNone(reducer.inject_refused(self.st, self.msg(note)))

    def test_a_rollback_does_not_apply_the_scope_from_an_older_snapshot(self):
        self.begin(version=2)
        self.job()
        last_start = self.st["started_seq"]
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=1)
        self.st["coord_scope_seq"] = last_start
        self.st = reducer.restore({"seq": self.st["seq"], "data": {"state": self.st}})
        task = self.ev("delegation.created", session="job", for_session="desk", context="another", **by("desk"))
        note = self.ev("message.received", to="job", text="correction", about="d" + task[1:], **by("desk"))
        self.assertIsNone(reducer.inject_refused(self.st, self.msg(note)))

class CoordinatorInput(unittest.TestCase):
    ev, timer, sent, msg = Notices.ev, Notices.timer, Notices.sent, Notices.msg
    confirm, raise_job = Notices.confirm, Notices.raise_job
    begin, job, read = Coordination.begin, Coordination.job, Coordination.read

    def setUp(self):
        Notices.setUp(self)
        self.dir = tempfile.mkdtemp(prefix="hub-coordination-")
        self.addCleanup(platforms.current.rmtree, self.dir)

    def ask(self, version=3):
        self.begin(version=version)
        self.ev("session.requested", "peer", cwd="/w", session_id="s-peer", **OWNER)
        self.ev("session.started", "peer")
        self.ev("turn.started", "worker")
        question = self.ev("message.received", to="peer", text="verify the inventory", **by("worker"))
        self.ev("turn.started", "peer", marker=question)
        self.ev("session.waiting", "worker", text="inventory", **by("worker"))
        return question

    def test_waited_for_relay_reaches_the_requesting_turn_with_its_own_receipt(self):
        question = self.ask()
        turn = self.st["sessions"]["worker"]["turn_seq"]
        answer = "Missing indexes block publication"
        mid = self.ev("turn.result", "peer", text=answer) + "x2"
        self.assertIn(question, self.msg(mid)["origin"])
        self.assertEqual(self.msg(mid)["text"], answer)
        self.read(mid, "worker")
        self.assertEqual(self.st["sessions"]["worker"]["turn_seq"], turn)
        self.ev("turn.tool", "worker", id="check", name="Read", input={})
        self.ev("turn.result", "worker", text="verified")
        self.assertFalse(self.sent("worker"))
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_an_idle_waiter_still_wakes_on_a_blocker(self):
        self.ask()
        self.ev("turn.result", "worker", text="waiting for the report")
        report = "The handoff is blocked by an open issue."
        mid = self.ev("turn.result", "peer", text=report) + "x2"
        self.assertEqual(self.sent("worker"), [mid])
        self.assertFalse(self.msg(mid).get("injected"))
        self.assertEqual(self.msg(mid)["text"], report)

    def test_a_mechanical_note_never_wakes_the_coordinator_but_an_explicit_letter_does(self):
        self.begin(version=3)
        did = self.job()
        self.ev("turn.result", "desk", text="waiting")
        for _ in range(2):
            taskrec.note(self.dir, self.st, did, "job", "same observation")
            self.ev("task.noted", did, text="same observation", **by("job"))
            self.assertFalse(self.sent())
        self.assertEqual(self.st["delegations"][did]["notes"], 2)
        first, got = self.send()
        self.assertIn("same observation", got)
        self.assertIn("progress", got)
        self.ev("turn.result", "desk", text="verified")
        _, got = self.send()
        self.assertIn(first, got)
        self.assertIn("progress", got)
        self.assertNotIn("same observation", got)
        self.assertLess(len(got), len(taskrec.read(self.dir, self.st, did)))

    def test_new_note_after_the_status_waits_for_the_next_letter_and_a_changed_card_never_quotes_old_notes(self):
        self.begin(version=3)
        did = self.job()
        taskrec.note(self.dir, self.st, did, "job", "an observation")
        first, _ = self.send()
        taskrec.note(self.dir, self.st, did, "job", "new decision")
        self.ev("task.noted", did, text="new decision", **by("job"))
        self.assertFalse(self.sent())
        _, got = self.send()
        self.assertIn(first, got)
        self.assertIn("new decision", got)
        self.assertNotIn("an observation", got)
        taskrec.set_task(self.dir, self.st, did, "a different goal", taskrec.fingerprint(taskrec.read(self.dir, self.st, did)))
        _, got = self.send()
        self.assertIn("changed", got)
        self.assertNotIn("new decision", got)
        self.assertIn("--full", got)

    def test_card_failure_does_not_hold_or_drop_the_input(self):
        self.begin(version=3)
        self.job()
        with mock.patch.object(taskrec, "delivery", side_effect=OSError("cannot read the card")):
            mid, got = self.send()
        self.assertIn("progress", got)
        self.assertEqual(self.msg(mid)["state"], "delivered")

    def test_only_the_exact_record_excerpt_already_in_a_host_result_is_not_quoted_again(self):
        from core import i18n
        for case in ("match", "new-entry", "missing-row", "failed", "different-source", "restart"):
            with self.subTest(case=case):
                Notices.setUp(self)
                self.begin(version=3)
                did = self.job()
                taskrec.note(self.dir, self.st, did, "job", "first")
                self.send()
                line = taskrec.note(self.dir, self.st, did, "job", "all batches counted")
                sha = taskrec.fingerprint(taskrec.read(self.dir, self.st, did))
                text = ("" if case == "missing-row" else line) + "\n" + i18n.tr("en", "cli.task.show_fingerprint", sha=sha)
                self.ev("turn.tool_result", "desk", id="read", src="core" if case == "different-source" else "host",
                        error=case == "failed", text=text)
                if case == "new-entry":
                    taskrec.note(self.dir, self.st, did, "job", "all batches counted")
                if case == "restart":
                    self.ev("session.compacted", "desk", ok=True, after=50)
                _, got = self.send()
                if case == "match":
                    self.assertIn(sha, got)
                    self.assertNotIn("all batches counted", got)
                    self.assertIn("output #", got)
                else:
                    self.assertIn("all batches counted", got)

    def test_no_shortcut_on_a_new_turn_changed_root_or_old_version(self):
        for case in ("new", "root", "legacy"):
            with self.subTest(case=case):
                Notices.setUp(self)
                self.ask(2 if case == "legacy" else 3)
                if case == "new":
                    self.ev("turn.result", "worker", text="waiting")
                    self.ev("turn.started", "worker")
                if case == "root":
                    mid = self.ev("message.received", to="worker", text="another subject", now=True, **OWNER)
                    self.ev("turn.started", "worker", marker=mid)
                    self.ev("session.waiting", "worker", text="inventory", **by("worker"))
                answer = self.ev("turn.result", "peer", text="The handoff is blocked by an open issue.") + "x2"
                self.assertEqual(self.msg(answer)["state"], "queued")
                self.assertFalse(self.sent("worker"))

    def input(self, mid, read=True, confirm=True):
        """Drive the daemon's actual dispatch. A buffer takes the host's write."""
        action, = [a for a in self.actions if a.get("message") == mid and a["do"] == "type"]
        out, acks = [], []
        h = Hub.__new__(Hub)
        h.state_dir, h.state = self.dir, self.st
        h.host = types.SimpleNamespace(type=lambda name, **kw: out.append(kw["text"]) or "sent")
        h.record = lambda t, n, data: acks.append((t, n, data))
        h.execute(action)
        if confirm:
            (t, n, data), = acks
            self.ev(t, n, **data)
        if read:
            self.ev("turn.started", action["session"], marker=mid)
        return out[0]

    def send(self, sender="job", **opts):
        mid = self.ev("message.received", to="desk", text="progress", **by(sender))
        return mid, self.input(mid, **opts)

    def test_actual_status_card_and_other_workers_arrive_with_the_original_input(self):
        self.begin(version=3)
        first = self.job()
        second = self.job("other")
        taskrec.note(self.dir, self.st, first, "job", "source index checked")
        fingerprint = taskrec.fingerprint(taskrec.read(self.dir, self.st, first))
        mid, text = self.send()
        self.assertIn("progress", text)
        self.assertIn(first + " working", text)
        self.assertIn(second, text)
        self.assertIn("other", text)
        self.assertIn(fingerprint, text)
        self.assertIn("source index checked", text)
        self.assertIn(f"hub task show {first} --full", text)
        self.assertEqual(self.msg(mid)["text"], "progress")
        _, same = self.send()
        self.assertIn("unchanged", same)
        self.assertIn(mid, same)
        self.assertNotIn("source index checked", same)
        taskrec.note(self.dir, self.st, first, "job", "missing inventory blocks shipment")
        _, changed = self.send()
        self.assertIn("missing inventory blocks shipment", changed)
        self.assertNotIn("source index checked", changed)
        self.assertNotIn("unchanged", changed)
        result = "Independent verification is still needed. " * 35
        report = self.ev("turn.result", "job", text=result) + "x1"
        got = self.input(report)
        self.assertIn(result, got)
        self.assertIn(first + " replied", got)
        self.assertIn(second, got)
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_only_a_confirmed_read_establishes_a_baseline(self):
        for case in ("no-host", "no-read", "new-process", "compacted", "other-job"):
            with self.subTest(case=case):
                Notices.setUp(self)
                self.begin(version=3)
                did = self.job()
                taskrec.note(self.dir, self.st, did, "job", "verify the total")
                self.send(confirm=case != "no-host", read=case != "no-read")
                if case == "new-process":
                    self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3)
                    self.ev("turn.result", "desk", text="ended")
                    self.ev("turn.started", "job", marker=self.st["delegations"][did]["message"])
                elif case == "compacted":
                    self.ev("session.compacted", "desk", ok=True, after=50)
                who = "job"
                if case == "other-job":
                    who = "second"
                    did = self.job(who)
                    taskrec.note(self.dir, self.st, did, who, "verify the total")
                _, got = self.send(who)
                self.assertNotIn("unchanged", got)
                self.assertIn("verify the total", got)

    def test_changed_statement_and_a_new_entry_with_the_same_words_are_not_repeats(self):
        self.begin(version=3)
        did = self.job()
        taskrec.note(self.dir, self.st, did, "job", "same")
        self.send()
        taskrec.note(self.dir, self.st, did, "job", "same")
        _, more = self.send()
        self.assertIn("same", more)
        self.assertNotIn("unchanged", more)
        stamp = taskrec.fingerprint(taskrec.read(self.dir, self.st, did))
        taskrec.set_task(self.dir, self.st, did, "different acceptance criteria", stamp)
        _, revised = self.send()
        self.assertIn("changed", revised)
        self.assertNotIn("unchanged", revised)
        self.assertIn("different acceptance criteria", taskrec.read(self.dir, self.st, did))

    def test_other_people_private_notes_and_earlier_versions_get_no_extra_body(self):
        for version in (2, 3):
            Notices.setUp(self)
            self.begin(version=version)
            did = self.job()
            taskrec.note(self.dir, self.st, did, "another", "private review")
            _, got = self.send()
            self.assertNotIn("private review", got)
            if version == 2:
                self.assertNotIn("hub task show", got)
            unrelated = self.ev("message.received", to="worker", text="progress", **by("job"))
            self.assertNotIn("hub task show", self.input(unrelated))


class TaskProgress(unittest.TestCase):
    ev, timer, sent, msg = Notices.ev, Notices.timer, Notices.sent, Notices.msg
    confirm, raise_job = Notices.confirm, Notices.raise_job
    begin, job, read = Coordination.begin, Coordination.job, Coordination.read
    setUp, input, send = CoordinatorInput.setUp, CoordinatorInput.input, CoordinatorInput.send

    def start(self):
        self.begin(version=3, coord_actions=1)
        self.did = self.job()

    def note(self, text, by_whom="job", did=None, attempt=None):
        did = did or self.did
        line = taskrec.note(self.dir, self.st, did, by_whom, text)
        self.ev("task.noted", did, text=text[:300], note_line=taskrec._digest(line.rstrip("\n")),
                note_turn=attempt or self.st["sessions"][by_whom].get("turn_seq"), **by(by_whom))
        self.assertFalse(self.sent())

    def test_real_brief_and_progress_do_not_replace_decisions_or_delivery(self):
        self.start()
        brief = self.msg(self.st["delegations"][self.did]["message"])["text"]
        self.assertIn("Record routine progress", brief)
        self.assertIn("hub task note", brief)
        self.assertIn("explicitly requested updates", brief)
        self.ev("turn.result", "desk", text="waiting")
        self.note("Sample 8, batch K1, decision needed")
        _, initial = self.send()
        self.assertIn("Sample 8, batch K1", initial)
        self.assertIn(self.did + " working", initial)
        self.assertIn("--waiting", initial)
        self.ev("turn.result", "desk", text="confirmed")
        self.note("Sample 8, batch K2, progress")
        self.note("internal note of another reader", "worker")
        self.note("two records checked")
        self.note("Sample 8, batch K3, blocked")
        mid = self.ev("message.received", to="desk", text="need decision immediately", **by("job"))
        self.assertEqual(self.sent(), [mid])
        report = self.input(mid)
        self.assertLess(report.index("batch K2"), report.index("two records checked"))
        self.assertLess(report.index("two records checked"), report.index("batch K3"))
        self.assertIn("job", report)
        self.assertIn(taskrec.fingerprint(taskrec.read(self.dir, self.st, self.did)), report)
        self.assertIn(f"hub task show {self.did} --full", report)
        self.assertNotIn("batch K1", report)
        self.assertNotIn("internal note", report)
        self.assertNotIn("two records checked", self.send()[1])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_final_preserves_progress_and_full_independent_review(self):
        self.start()
        self.note("First finding")
        self.note("Second finding")
        result = "Checked every source row. " * 24
        mid = self.ev("turn.result", "job", text=result) + "x1"
        line = self.input(mid)
        self.assertIn("First finding", line)
        self.assertIn("Second finding", line)
        self.assertEqual(line.count(result.strip()), 1)
        self.assertEqual(self.st["delegations"][self.did]["state"], "replied")

    def test_same_text_and_authorship_do_not_cross_tasks_or_turn_receipts(self):
        self.start()
        other = self.job("second")
        self.note("repeat")
        self.note("repeat")
        self.note("independent", "second", other)
        mid, got = self.send(confirm=True, read=False)
        self.assertNotIn("independent", got)
        self.assertEqual(got.count("> repeat"), 2)
        self.note("after the write")
        self.ev("turn.started", "desk", marker=mid)
        _, more = self.send()
        self.assertIn("after the write", more)
        self.assertNotIn("> repeat", more)
        self.assertIn("independent", self.send("second")[1])

    def test_missing_receipt_and_restart_keep_only_unconfirmed_progress(self):
        self.start()
        self.note("confirmed item")
        self.send()
        self.note("pending item")
        self.send(confirm=False)
        self.st = reducer.restore({"seq": self.st["seq"], "data": {"state": self.st}})
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, coord_actions=1)
        self.ev("turn.result", "desk", text="done")
        self.ev("turn.started", "job", marker=self.st["delegations"][self.did]["message"])
        self.note("new item")
        _, got = self.send()
        self.assertNotIn("confirmed item", got)
        self.assertIn("pending item", got)
        self.assertIn("new item", got)

    def test_fyi_stays_immediate_and_failed_work_still_returns_pending_changes(self):
        self.start()
        self.note("two out of three")
        fyi = self.ev("message.received", to="desk", text="explicit update", fyi=True, **by("job"))
        carrier, = self.sent()
        self.assertIn("explicit update", self.input(carrier))
        self.assertEqual(self.msg(fyi)["state"], "delivered")
        self.ev("turn.result", "desk", text="waiting")
        self.ev("turn.result", "job", text="failed", is_error=True)
        error, = self.sent()
        got = self.input(error)
        self.assertIn("STOPPED", got)
        self.assertIn("two out of three", got)

    def test_unverified_or_overlong_notes_have_a_reference_and_no_quoted_payload(self):
        self.start()
        self.ev("task.noted", self.did, text="this is not in the file", **by("job"))
        self.note("private " * 100)
        self.note("real finding")
        _, text = self.send()
        self.assertIn("real finding", text)
        self.assertNotIn("this is not in the file", text)
        self.assertNotIn("private ", text)
        self.assertIn("more", text)
        self.assertIn("--full", text)

    def test_a_late_note_and_receipt_from_an_earlier_attempt_never_replace_the_new_one(self):
        self.start()
        old = self.st["sessions"]["job"]["turn_seq"]
        self.note("original finding")
        mid, _ = self.send(read=False)
        self.ev("turn.result", "job", text="old result")
        self.ev("turn.stopped", "job")
        nxt = self.ev("message.received", to="job", about=self.did, text="retry", **by("desk"))
        self.ev("turn.started", "job", marker=nxt)
        self.assertEqual(self.st["sessions"]["job"]["delegation"], self.did)
        self.note("updated finding")
        self.note("late detail", attempt=old)
        self.ev("turn.started", "desk", marker=mid)
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        self.ev("turn.result", "desk", text="waiting")
        # A previous result already in flight is still visible under its own attempt.
        original = next(m for m in self.st["messages"].values() if m.get("task") == self.did)
        self.ev("turn.started", "desk", marker=original["id"])
        self.ev("turn.result", "desk", text="waiting")
        _, got = self.send()
        self.assertIn("updated finding", got)
        self.assertNotIn("original finding", got)
        self.assertIn(f"earlier attempt #{old}", got)
        self.assertIn("late detail", got)
        self.assertIn("late detail", taskrec.read(self.dir, self.st, self.did))

    def test_native_late_result_is_not_the_next_assignment_and_a_duplicate_cannot_report_twice(self):
        self.begin(version=3, coord_actions=1)
        old = self.raise_job()
        self.ev("session.started", "job")
        # A buffered stream, no CodexHost initialization or process.
        host = codex.CodexHost.__new__(codex.CodexHost)
        proc = codex.CodexProcess(types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None), "s-job", False)
        proc.thread = "thread"
        host.procs = {"job": proc}

        def line(method, **params):
            facts = host._line("job", {"method": method, "params": {"threadId": "thread", **params}})
            for kind, name, data in facts:
                self.ev(kind, name, src="host", **data)
            return facts

        def start(turn, marker):
            line("turn/started", turn={"id": turn})
            line("item/started", turnId=turn, item={"type": "userMessage",
                 "content": [{"type": "text", "text": f"[hub:{marker} from desk] work"}]})

        start("first", old)
        new = self.ev("delegation.created", session="job", for_session="worker", context="other", **by("worker"))
        start("second", new)
        self.ev("message.received", to="job", text="please confirm the new work", wait_for_reply="new", **by("desk"))
        current = self.st["sessions"]["job"]["turn_seq"]
        line("item/completed", turnId="first", item={"type": "agentMessage", "phase": "final_answer",
                                                    "text": "old report, missing source"})
        late = line("turn/completed", turn={"id": "first", "status": "completed"})
        self.assertFalse(any(t in ("turn.stopped", "turn.result") for t, _, _ in late))
        self.assertEqual(proc.turn, "second")
        self.assertEqual(self.st["sessions"]["job"]["turn_seq"], current)
        self.assertEqual(self.st["sessions"]["job"]["delegation"], "d" + new[1:])
        self.assertNotIn("stale", self.st["sessions"]["desk"]["waiting"])
        self.assertIsNone(self.st["delegations"]["d" + new[1:]]["reply"])
        line("item/completed", turnId="second", item={"type": "agentMessage", "phase": "final_answer",
                                                     "text": "new report"})
        line("turn/completed", turn={"id": "second", "status": "completed"})
        duplicate = line("turn/completed", turn={"id": "second", "status": "completed"})
        self.assertFalse(any(t == "turn.result" for t, _, _ in duplicate))
        delivered = list(self.st["messages"].values())
        self.assertEqual([m["session"] for m in delivered if "old report, missing source" in m["text"]], ["desk"])
        self.assertEqual([m["session"] for m in delivered if "new report" in m["text"]], ["worker"])
        self.assertEqual(self.st["delegations"]["d" + new[1:]]["reply"], "new report")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_old_delivery_receipt_cannot_rewind_an_already_newer_read(self):
        self.start()
        self.note("original")
        earlier, _ = self.send(read=False)
        self.note("newer")
        latest, _ = self.send()
        self.ev("turn.started", "desk", marker=earlier)
        self.assertEqual(self.st["delegations"][self.did]["card_read"]["mid"], latest)
        self.assertIn("unchanged", self.send()[1])

    def test_native_change_of_turn_beats_a_stale_steer_and_a_late_result_on_the_same_task(self):
        self.begin(version=3, coord_actions=1)
        job = self.raise_job()
        self.ev("session.started", "job")
        self.ev("turn.started", "job", src="host", codex_turn="first", marker=job)
        did = "d" + job[1:]
        first = self.st["delegations"][did]["attempt_seq"]
        added = self.ev("message.received", to="job", about=did, text="check again", **by("desk"))
        self.confirm(added)
        # Codex restarted a rejected steer before the old turn's completion reached us.
        self.ev("turn.started", "job", src="host", codex_turn="second", marker=added)
        second = self.st["delegations"][did]["attempt_seq"]
        self.assertGreater(second, first)
        self.ev("turn.stopped", "job", src="host", codex_turn="first")
        self.ev("turn.result", "job", src="host", codex_turn="first", text="late report")
        self.assertEqual(self.st["sessions"]["job"]["state"], "busy")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("turn.result", "job", src="host", codex_turn="second", text="actual report")
        self.assertEqual(self.st["delegations"][did]["reply"], "actual report")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_receipt_from_before_coordinator_compaction_does_not_consume_pending_progress(self):
        self.start()
        self.note("pending item")
        mid, _ = self.send(read=False)
        self.ev("session.compacted", "desk", ok=True, after=50)
        self.ev("turn.started", "desk", marker=mid)
        self.assertIn("pending item", self.send()[1])

    def test_a_new_decision_is_delivered_even_on_an_unchanged_card(self):
        self.start()
        self.note("pending decision")
        self.send()
        mid = self.ev("message.received", to="desk", text="deadline reached, decision needed", **by("job"))
        received = self.input(mid)
        self.assertIn("deadline reached, decision needed", received)
        self.assertIn("unchanged", received)
        self.assertNotIn("> pending decision", received)

    def test_a_duplicate_item_of_the_previous_turn_cannot_enter_the_next_result(self):
        host = codex.CodexHost.__new__(codex.CodexHost)
        proc = codex.CodexProcess(types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None), "s-job", False)
        proc.thread = "thread"
        host.procs = {"job": proc}

        def line(method, **params):
            return host._line("job", {"method": method, "params": {"threadId": "thread", **params}})
        line("turn/started", turn={"id": "one"})
        line("turn/completed", turn={"id": "one", "status": "completed"})
        line("turn/started", turn={"id": "two"})
        line("item/completed", turnId="one", item={"type": "agentMessage", "phase": "final_answer", "text": "old"})
        line("item/completed", turnId="two", item={"type": "agentMessage", "phase": "final_answer", "text": "new"})
        result = line("turn/completed", turn={"id": "two", "status": "completed"})
        self.assertEqual([x["text"] for kind, _, x in result if kind == "turn.result"], ["new"])

    def test_replaced_process_cannot_finish_the_new_turn_before_it_takes_input(self):
        import queue
        import threading
        host = codex.CodexHost.__new__(codex.CodexHost)
        host.lock, host.inbox, host.clock = threading.Lock(), queue.Queue(), lambda: 10
        proc = codex.CodexProcess(types.SimpleNamespace(stdin=io.StringIO(), poll=lambda: None), "s-job", False)
        proc.thread, proc.turn = "thread", "current"
        host.procs = {"job": proc}
        old = types.SimpleNamespace(stdout=io.StringIO(json.dumps({"method": "turn/completed", "params": {
            "threadId": "thread", "turn": {"id": "old", "status": "completed",
                                           "items": [{"type": "agentMessage", "phase": "final_answer",
                                                      "text": "prior review"}]}}}) + "\n"))
        host.reader("job", old)()
        _, packet, _ = host.inbox.get_nowait()
        self.assertEqual(packet.get("method"), "turn/completed")   # a host adapter sees the native packet
        facts = host._line("job", packet)
        self.assertEqual(proc.turn, "current")
        self.assertEqual([(k, v.get("text")) for k, _, v in facts], [("core.late_result", "prior review")])

    def test_old_stream_keeps_the_final_item_when_completion_has_no_embedded_items(self):
        import queue
        import threading
        host = codex.CodexHost.__new__(codex.CodexHost)
        host.lock, host.inbox, host.clock = threading.Lock(), queue.Queue(), lambda: 10
        packets = [
            {"method": "item/completed", "params": {"threadId": "thread", "turnId": "old",
             "item": {"type": "agentMessage", "phase": "final_answer", "text": "source missing"}}},
            {"method": "turn/completed", "params": {"threadId": "thread", "turn": {"id": "old", "status": "completed"}}}]
        old = types.SimpleNamespace(stdout=io.StringIO("\n".join(map(json.dumps, packets))))
        previous = codex.CodexProcess(old, "old-session", False)
        previous.active_input, previous.thread = "old", "thread"
        host.procs = {"job": previous}
        host.reader("job", old)()
        current = codex.CodexProcess(types.SimpleNamespace(stdin=io.StringIO()), "new-session", False)
        current.turn, current.thread = "new", "thread"
        host.procs["job"] = current
        facts = [fact for _ in packets for fact in host._line("job", host.inbox.get_nowait()[1])]
        self.assertEqual([x.get("text") for kind, _, x in facts if kind == "core.late_result"], ["source missing"])
        self.assertEqual((current.turn, current.texts), ("new", []))

    def test_a_note_published_before_its_journal_fact_is_still_shown_once(self):
        self.start()
        text = "the missing document arrived"
        line = taskrec.note(self.dir, self.st, self.did, "job", text)
        self.assertNotIn(text, self.send()[1])
        self.ev("task.noted", self.did, text=text, note_line=taskrec._digest(line.rstrip("\n")),
                note_turn=self.st["sessions"]["job"]["turn_seq"], **by("job"))
        _, got = self.send()
        self.assertIn(text, got)
        self.assertNotIn("unchanged", got)
        self.assertNotIn(text, self.send()[1])

    def test_only_exact_rows_in_a_successful_current_card_view_can_be_referenced(self):
        from core import i18n
        self.start()
        self.note("outside the displayed excerpt")
        self.note("the line already visible")
        card = taskrec.read(self.dir, self.st, self.did)
        footer = i18n.tr("en", "cli.task.show_fingerprint", sha=taskrec.fingerprint(card))
        shown = self.ev("turn.tool_result", "desk", id="read", src="host", error=False,
                        text=card.splitlines()[-1] + "\n\n" + footer)
        _, got = self.send()
        self.assertIn("outside the displayed excerpt", got)
        self.assertNotIn("the line already visible", got)
        self.assertIn(f"output #{shown[1:]}", got)

    def test_an_ordinary_session_without_a_coordinator_view_gets_no_promise_of_one(self):
        self.begin(version=3, coord_actions=1)
        mid = self.ev("delegation.created", session="desk", for_session="worker", context="verify", **by("worker"))
        self.assertNotIn("Record routine progress", self.msg(mid)["text"])

    def test_a_result_also_written_in_the_card_is_only_quoted_once(self):
        self.start()
        text = "The independent check found a blocker."
        self.note(text)
        result = self.ev("turn.result", "job", text=text) + "x1"
        got = self.input(result)
        self.assertEqual(got.count(text), 1)
        self.assertIn("full", got)
        self.assertIn(text, taskrec.read(self.dir, self.st, self.did))

    def test_new_assignment_must_not_consume_the_previous_workers_delayed_note(self):
        self.start()
        old = self.st["sessions"]["job"]["turn_seq"]
        second = self.job("second")
        self.note("sent to the wrong record", by_whom="job", did=second, attempt=old)
        self.note("current status", by_whom="second", did=second)
        _, got = self.send("second")
        self.assertIn("current status", got)
        self.assertNotIn("wrong record", got)
        self.assertIn("sent to the wrong record", taskrec.read(self.dir, self.st, second))

    def test_only_confirmed_versions_advance_when_more_notes_arrive_in_flight_than_fit(self):
        self.start()
        for i in range(8):
            self.note(f"line number {i}")
        mid, _ = self.send(read=False)
        self.note("the next step")
        self.ev("turn.started", "desk", marker=mid)
        _, got = self.send()
        self.assertIn("the next step", got)
        self.assertNotIn("more in full record", got)
        self.assertNotIn("line number", got)


class Dispatch(unittest.TestCase):
    """Direct assignments carry their own return path, independent of manual waits."""
    ev, sent, msg, confirm = Notices.ev, Notices.sent, Notices.msg, Notices.confirm
    begin, read = Coordination.begin, Coordination.read
    setUp, input, send = CoordinatorInput.setUp, CoordinatorInput.input, CoordinatorInput.send
    note = TaskProgress.note

    def start(self, enabled=True):
        self.begin(version=3, coord_actions=1, coord_dispatch=int(enabled))

    def launch(self, name="job", **extra):
        mid = self.ev("task.run_requested", name, task="check the report", **extra, **by("desk"))
        return int(mid[1:])

    def assign(self, name="job"):
        self.ev("session.requested", name, executor=True, raised_by="desk", cwd="/w", session_id="s-" + name)
        mid = self.ev("delegation.created", session=name, for_session="desk", context="check the report", **by("desk"))
        self.did = "d" + mid[1:]
        self.trail()
        self.ev("session.started", name)
        return mid

    def trail(self):
        hub = Hub.__new__(Hub)
        hub.state_dir, hub.state, hub.clock = self.dir, self.st, lambda: 1700000000
        for action in self.actions:
            if action["do"] == "task_note":
                hub.execute(action)

    def receipt(self, seq, who="desk"):
        from core import notices
        return notices.dispatch_receipt(self.st, who, seq)

    def test_launch_is_tracked_before_assignment_and_until_report_independently_of_manual_wait(self):
        self.start()
        self.ev("session.waiting", "desk", text="awaiting a different decision", **by("desk"))
        a, b = self.launch(), self.launch("second")
        self.assertIn("ready", self.receipt(a))
        self.assertIn("no assignment confirmed", self.receipt(a))
        self.assertIn("end this turn", self.receipt(a))
        self.assertFalse(self.receipt(a, "worker"))
        mid = self.assign()
        self.confirm(mid)
        self.assertIn("read unconfirmed", self.receipt(a))
        read = self.ev("turn.started", "job", marker=mid)
        self.assertIn("read at #" + read[1:], self.receipt(a))
        self.assertIn(self.did + " working", self.receipt(a))
        self.ev("turn.result", "job", text="Complete report with an independent check still needed.")
        self.assertIn("replied", self.receipt(a))
        self.assertNotIn("end this turn", self.receipt(a))
        self.assertIn("second launch ready, no assignment confirmed", self.receipt(b))
        self.assertIn("others " + self.did + " job replied", self.receipt(b))
        self.assertEqual(self.st["sessions"]["desk"]["waiting"]["text"], "awaiting a different decision")
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_confirmed_dispatch_supplies_next_step_without_stating_a_manual_wait(self):
        self.start()
        self.launch()
        self.input(self.assign())
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={})
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", engine="codex", turns=1, text="The report is under independent review.")
        recap = next(a for a in self.actions if a["do"] == "recap")
        self.assertIn(self.did, recap["prepared"])
        self.assertIn("job", recap["prepared"])
        self.assertNotIn("waiting", self.st["sessions"]["desk"])

    def test_launch_in_transition_cannot_be_mistaken_for_a_delivery(self):
        self.start()
        seq = self.launch()
        self.ev("session.requested", "job", executor=True, raised_by="desk", cwd="/w", session_id="s-job")
        self.assertIn("no assignment confirmed", self.receipt(seq))
        self.assertNotIn("read at", self.receipt(seq))

    def test_failed_launch_and_reused_name_are_different_requests(self):
        self.start()
        old = self.launch()
        self.ev("task.run_failed", "job", reason="copy unavailable")
        self.assertEqual(len(self.sent()), 1)
        new = self.launch()
        self.assertFalse(self.receipt(old))
        self.assertIn("ready", self.receipt(new))
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, coord_actions=1)
        self.assertFalse(self.receipt(new))

    def test_old_journal_no_new_claims_or_implicit_session_wait(self):
        self.start(False)
        seq = self.launch()
        self.assertFalse(self.receipt(seq))
        self.assertNotIn("waiting", self.st["sessions"]["desk"])
        self.assertNotIn("dispatch_seq", self.st["runs"]["job"])

    def test_arrivals_behind_the_first_write_follow_its_read_in_order_without_a_timer(self):
        self.start()
        self.launch()
        self.input(self.assign())
        self.ev("turn.result", "desk", text="Awaiting the check.")
        first = self.ev("message.received", to="desk", text="first evidence", **by("job"))
        self.confirm(first)
        question = self.ev("message.received", to="desk", text="need decision", wait_for_reply="answer", **by("job"))
        final = self.ev("turn.result", "job", text="full report including the later failure") + "x1"
        self.assertFalse(self.sent())
        self.ev("turn.started", "desk", marker=first)
        self.assertEqual(self.sent(), [question])
        self.assertTrue(self.msg(question).get("injected"))
        self.assertIn("need decision", self.input(question))
        self.assertEqual(self.sent(), [final])
        self.assertIn("later failure", self.input(final))
        self.assertFalse(self.sent())
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_another_assignment_does_not_enter_the_turn_started_for_a_sibling(self):
        self.start()
        for name in ("job", "second"):
            self.launch(name)
            self.input(self.assign(name))
        self.ev("turn.result", "desk", text="Awaiting both checks.")
        first = self.ev("message.received", to="desk", text="identical", **by("job"))
        self.confirm(first)
        other = self.ev("message.received", to="desk", text="identical", **by("second"))
        self.ev("turn.started", "desk", marker=first)
        self.assertFalse(self.sent())
        self.assertEqual(self.msg(other)["state"], "queued")
        self.assertNotIn("coord_turn", self.msg(other))

    def test_past_attempt_and_unconfirmed_read_cannot_release_another_message(self):
        from core import notices
        self.start()
        self.launch()
        self.input(self.assign())
        self.ev("turn.result", "desk", text="Awaiting review.")
        mid = self.ev("message.received", to="desk", text="first observation", **by("job"))
        self.confirm(mid)
        following = self.ev("message.received", to="desk", text="next observation", **by("job"))
        queued = dict(self.msg(following))
        self.ev("turn.started", "desk", marker=mid)
        last = self.events[-1]
        active = self.st["sessions"]["desk"]
        self.assertTrue(notices.follows_read(self.st, active, queued, last))
        stale = dict(queued, sent_in=queued["sent_in"] - 1)
        self.assertFalse(notices.follows_read(self.st, active, stale, last))
        self.assertFalse(notices.follows_read(self.st, active, queued, dict(last, seq=last["seq"] + 1)))
        self.assertFalse(notices.follows_read(self.st, active, dict(queued, attempt=1), last))

    def test_shorter_record_is_not_a_complete_delta_even_when_no_new_note_is_pending(self):
        self.start()
        self.launch()
        self.input(self.assign())
        self.note("preserve this evidence")
        self.assertIn("all changes accounted for", self.send()[1])
        initial = taskrec.head(self.st, self.did)
        with mock.patch.object(taskrec, "_card", return_value=("card " + taskrec.fingerprint(initial), initial)):
            _, text = self.send()
        self.assertNotIn("all changes accounted for", text)
        self.assertIn("--full", text)

    def test_restarting_does_not_advance_the_cursor_or_reuse_an_old_proof(self):
        self.start()
        self.launch()
        self.input(self.assign())
        self.note("confirmed")
        self.send()
        self.note("pending item")
        self.send(confirm=False)
        self.st = reducer.restore({"seq": self.st["seq"], "data": {"state": self.st}})
        self.ev("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3, coord_actions=1, coord_dispatch=1)
        self.ev("turn.result", "desk", text="done")
        self.ev("turn.started", "job", marker=self.st["delegations"][self.did]["message"])
        self.note("current finding")
        _, got = self.send()
        self.assertIn("pending item", got)
        self.assertIn("current finding", got)
        self.assertNotIn("all changes accounted for", got)
        self.assertNotIn("> confirmed", got)

    def test_task_new_and_combined_wait_are_acknowledged_only_to_the_setter(self):
        self.start()
        mid = self.ev("delegation.created", session="worker", for_session="desk", context="review",
                      wait_for_reply="review", **by("desk"))
        seq = int(mid[1:])
        self.assertIn(f"d{seq} working", self.receipt(seq))
        self.assertFalse(self.receipt(seq, "worker"))
        self.assertEqual(self.st["sessions"]["desk"]["waiting"]["via"], seq)
        self.assertIn("read unconfirmed", self.receipt(seq))

    def test_cli_returns_the_assignment_and_record_receipts_without_an_extra_action(self):
        import contextlib
        import os
        import runpy
        import subprocess
        import sys
        from core import journal, perms, spool
        from tests.test_waiting import HUB

        def accepted(box, kind, name, data, **kw):
            self.assertEqual(os.path.realpath(box), os.path.realpath(os.path.join(self.dir, "spool")))
            self.ev(kind, name, **data)

        def command(name, *args):
            out = io.StringIO()
            before = self.st["seq"]
            env = dict(HUB_STATE_DIR=self.dir, HUB_CONFIG_DIR=self.dir, HUB_SESSION=name)
            with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                    mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                    mock.patch.object(subprocess, "Popen", side_effect=AssertionError("unexpected client")), \
                    mock.patch.object(journal, "load_state", side_effect=lambda path: self.st), \
                    mock.patch.object(spool, "put", side_effect=accepted), \
                    mock.patch.object(journal, "decided", side_effect=lambda *a, **k: (self.st["seq"], None)), \
                    contextlib.redirect_stdout(out):
                runpy.run_path(HUB)["main"](list(args))
            self.assertEqual(self.st["seq"], before + 1)
            return out.getvalue()

        self.start()
        text = command("desk", "task", "run", "job", "check the report", "--work", "normal")
        self.assertIn("no assignment confirmed", text)
        self.assertIn("end this turn", text)
        self.input(self.assign())
        text = command("job", "task", "note", self.did, "source checked")
        self.assertIn("row verified", text)
        self.assertIn(taskrec.fingerprint(taskrec.read(self.dir, self.st, self.did)), text)
        self.assertFalse(self.sent())
        text = command("job", "send", "desk", "review this", "--waiting", "decision")
        self.assertEqual(text.count("read unconfirmed"), 1)
        self.assertIn("waiting recorded", text)
        self.assertIn(self.did + " working", text)

    def test_worker_and_setter_get_evidence_on_the_actual_input_then_a_delta(self):
        self.start()
        self.launch()
        mid = self.assign()
        initial = self.input(mid)
        self.assertIn("brief matches", initial)
        self.assertIn("only the assignment", initial)
        self.assertNotIn("others none", initial)
        self.ev("turn.result", "desk", text="assignments in progress")
        self.note("initial finding")
        ask = self.ev("message.received", to="desk", text="need approval", wait_for_reply="approval", **by("job"))
        text = self.input(ask)
        self.assertIn("initial finding", text)
        self.assertIn("all changes accounted for", text)
        self.assertIn("reply requested", text)
        self.assertIn("read at #", text)
        self.assertIn(self.did, self.receipt(int(ask[1:]), "job"))
        answer = self.ev("message.received", to="job", text="hold until reviewed", **by("desk"))
        got = self.input(answer)
        self.assertIn(ask + " read at #", got)
        self.assertIn("hold until reviewed", got)
        self.assertNotIn("others none", got)
        self.ev("turn.result", "desk", text="waiting for the report")
        self.note("second finding")
        self.note("third finding")
        _, got = self.send()
        self.assertIn("all changes accounted for", got)
        self.assertNotIn("initial finding", got)
        self.assertLess(got.index("second finding"), got.index("third finding"))
        self.ev("turn.result", "desk", text="ready for review")
        mid = self.ev("turn.result", "job", text="entire report and reasons") + "x1"
        self.trail()
        result = self.input(mid)
        self.assertIn("entire report and reasons", result)
        self.assertIn("all changes accounted for", result)
        self.assertIn("verify independently", result)
        self.assertEqual(self.st["delegations"][self.did]["state"], "replied")

    def test_unseen_rows_changed_brief_and_lost_receipt_never_prove_coverage(self):
        self.start()
        self.launch()
        self.input(self.assign())
        self.note("first finding")
        mid, got = self.send(read=False, confirm=False)
        self.assertIn("all changes accounted for", got)
        d = self.st["delegations"][self.did]
        self.assertNotIn("card_read", d)
        self.confirm(mid)
        self.ev("turn.started", "desk", marker=mid)
        taskrec.note(self.dir, self.st, self.did, "worker", "private line")
        self.note("more work")
        _, got = self.send()
        self.assertNotIn("all changes accounted for", got)
        self.assertNotIn("private line", got)
        self.assertIn("--full", got)
        sha = taskrec.fingerprint(taskrec.read(self.dir, self.st, self.did))
        taskrec.set_task(self.dir, self.st, self.did, "a new objective", sha)
        _, got = self.send()
        self.assertIn("brief changed", got)
        self.assertNotIn("all changes accounted for", got)


class DispatchRecap(unittest.TestCase):
    setUp, ev = Notices.setUp, Notices.ev
    begin = Coordination.begin

    def finish(self, report, wait="Waiting for the reviewer to check the report.", enabled=True, **extra):
        self.begin(version=3, coord_actions=1, coord_dispatch=int(enabled))
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={"file_path": "/report"})
        if wait:
            self.ev("session.waiting", "desk", text=wait, **by("desk"))
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text=report, engine="codex", turns=1, **extra)
        return next(a for a in self.actions if a["do"] == "recap")

    def test_complete_status_and_next_step_reach_the_recap_without_a_model_or_thread_read(self):
        import queue
        import threading
        from hosts import codex_life
        report = "The shipment is on hold after the failed inspection."
        action = self.finish(report)
        self.assertIn(report, action["prepared"])
        self.assertIn("reviewer", action["prepared"])
        host = codex.CodexHost.__new__(codex.CodexHost)
        proc = types.SimpleNamespace(thread="one")
        host.procs, host.lock, host.inbox, host.clock = {"desk": proc}, threading.Lock(), queue.Queue(), lambda: 10
        host.alive = lambda name: True
        self.assertEqual(host.recap("desk", prepared=action["prepared"]), "sent")
        name, packet, _ = host.inbox.get_nowait()
        self.assertEqual(packet["method"], codex_life.LIFE)
        self.assertEqual(packet["params"]["recap"], action["prepared"])
        self.assertEqual(name, "desk")
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_no_inference_from_report_alone_uncertain_language_or_raw_material(self):
        for args in ({"wait": None}, {"enabled": False}, {"wait": "Copy https://example.invalid/login"},
                     {"wait": ru("{Wait_colleague}.")}):
            self.setUp()
            self.assertNotIn("prepared", self.finish("The report is under review.", **args))
        for report in ("Check?", "Report\nraw output", "Report " * 60, "Needs `tool --arg`.", "The key is " + "x" * 50):
            self.setUp()
            self.assertNotIn("prepared", self.finish(report))

    def test_an_earlier_wait_is_not_the_next_turn(self):
        self.finish("The report is under review.")
        self.ev("turn.started", "desk", prompt_head="another turn")
        for i in range(2):
            self.ev("turn.tool", "desk", id=str(i), name="Read", input={})
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", engine="codex", turns=1, text="A different task now needs attention.")
        self.assertIn({"do": "recap", "session": "desk"}, self.actions)


class SessionFYI(unittest.TestCase):
    setUp, ev, timer = Notices.setUp, Notices.ev, Notices.timer
    msg, sent, confirm = Notices.msg, Notices.sent, Notices.confirm

    def enable(self):
        self.ev("core.started", notice_delivery=2, run_delivery=1, fyi_delivery=1)

    def start(self):
        Notices.start(self, busy=False)
        self.enable()

    def info(self, text="the report is ready", **extra):
        return self.ev("message.received", to="desk", text=text, fyi=True, **by("worker"), **extra)

    def immediate(self, *lines):
        typed = [a for a in self.actions if a["do"] == "type"]
        self.assertEqual(len(typed), 1)
        action = typed[0]
        self.assertEqual(action["session"], "desk")
        for mid in lines:
            self.assertEqual(action["text"].count(f"{mid} from "), 1)
            self.assertIn(self.msg(mid)["text"], action["text"])
            self.assertEqual(self.msg(mid)["with"], action["message"])
        self.assertNotIn("The owner sent", action["text"])
        self.assertFalse(any(t[1] == "inbox:busy" for t in reducer.pending_timers(self.st)))
        return action["message"]

    def quiet(self):
        self.assertFalse([a["do"] for a in self.actions if a["do"] in ("type", "spawn")])
        self.assertFalse([t for t in reducer.pending_timers(self.st) if t[1] == "inbox:busy"])

    def test_free_setting_never_queues_another_carrier_for_a_session_fyi(self):
        self.start()
        self.ev("owner.settings", fyi_when_free=True)
        self.ev("turn.started", "desk")
        self.info("Thanks!")
        self.quiet()
        line = self.info()
        carrier = self.immediate(line)
        self.assertTrue(self.msg(carrier)["fyi_auto"])
        self.confirm(carrier)
        self.ev("turn.started", "desk", marker=carrier)
        self.ev("turn.result", "desk", text="Noted")
        self.quiet()
        self.assertFalse(any(m.get("fyi_free") for m in self.st["messages"].values()))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_idle_coordinator_gets_one_service_input_in_the_receive_event_itself(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.waiting", "desk", text="another check", **by("desk"))
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text="enough for now")
        self.ev("watch.needs_owner", "desk", p=1.0, text="please decide", **OWNER)
        before = self.st["sessions"]["desk"]
        line = self.info(ts=self.events[-1]["ts"] + 63)
        carrier = self.immediate(line)
        self.assertIn(f"{line} from worker", self.actions[0]["text"])
        self.assertIn("1970-01-01", self.actions[0]["text"])
        self.ev("message.fyi_now", "desk", **OWNER)
        self.quiet()
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "aside")   # a free session confirms by its turn
        self.ev("turn.started", "desk", marker=carrier)
        self.assertTrue(self.st["sessions"]["desk"]["turn_service"])
        self.assertFalse(self.st["sessions"]["desk"].get("answer_to"))
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.ev("turn.result", "desk", text="noted, here is an unnecessary long confirmation")
        self.quiet()
        for key in ("waiting", "attention", "owner_out", "last_out"):
            self.assertEqual(self.st["sessions"]["desk"][key], before[key])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_busy_or_just_freed_the_note_cannot_answer_or_replace_the_active_job(self):
        for busy in (True, False):
            with self.subTest(busy=busy):
                self.setUp()
                self.start()
                job = self.ev("delegation.created", session="desk", for_session="worker", context="check", **by("worker"))
                did = "d" + job[1:]
                self.ev("turn.started", "desk", marker=job)
                line = self.info("failed")
                carrier = self.immediate(line)
                self.assertTrue(self.msg(carrier)["injected"])
                if not busy:   # the host can start the next turn on a steer rejected at the end of this one
                    self.ev("turn.result", "desk", text="")
                    self.quiet()
                self.confirm(carrier)
                self.ev("turn.started", "desk", marker=carrier)
                s = self.st["sessions"]["desk"]
                if busy:
                    self.assertEqual((s["turn_marker"], s["turn_head"], s["delegation"]), (job, job, did))
                    self.ev("turn.result", "desk", text="actual answer")
                    self.assertEqual(self.st["delegations"][did]["reply"], "actual answer")
                else:
                    self.ev("turn.result", "desk", text="noted")
                    self.assertEqual(self.st["delegations"][did]["state"], "working")
                    self.assertIn(did, s["service_held"])
                self.assertEqual(self.msg(line)["state"], "delivered")
                self.assertEqual(self.st, reducer.replay(self.events))

    def test_only_bare_acknowledgements_are_withdrawn_and_files_short_results_and_corrections_survive(self):
        self.start()
        for text in ("Thanks!", "ACK", "Noted."):
            m = self.msg(self.info(text))
            self.assertEqual((m["state"], m.get("reason"), m["text"]), ("failed", "superseded", text))
            self.quiet()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        lines = [self.info(t) for t in ("NO", "ok", "1", "?", "ERR", "Done", "Thanks, but it failed")]
        lines.append(self.info("ACK", attachments=[{"path": "/x/img.png"}]))
        lines.append(self.info("ACK", attach_failed=[{"name": "err", "reason": "timeout"}]))
        self.quiet()
        self.ev("session.compacting", "desk", on=False)
        carrier = self.immediate(*lines)
        a = next(a for a in self.actions if a["do"] == "type")
        self.assertEqual(a["attachments"], [{"path": "/x/img.png"}])
        self.assertIn("timeout", a["text"])
        self.ev("turn.started", "desk", marker=carrier)
        self.quiet()

    def test_failed_busy_write_retries_at_once_without_reusing_the_first_receipt(self):
        self.start()
        self.ev("turn.started", "desk")
        line = self.info()
        carrier = self.immediate(line)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.assertEqual(self.immediate(line), carrier)
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "aside")
        self.ev("host.done", "desk", do="type", message=carrier, attempt=2)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.quiet()

    def test_idle_writer_retries_a_failed_attempt_and_ignores_late_errors(self):
        self.start()
        line = self.info()
        carrier = self.immediate(line)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.assertEqual(self.immediate(line), carrier)
        self.assertEqual(self.msg(carrier)["attempt"], 2)
        self.ev("host.error", "desk", do="type", message=carrier, attempt=1)
        self.quiet()
        self.ev("turn.started", "desk", marker=carrier)
        self.assertEqual(self.msg(line)["state"], "delivered")

    def test_compaction_ends_after_a_short_turn_and_the_note_arrives_at_once(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        line = self.info()
        self.quiet()
        self.ev("turn.result", "desk", text="done")
        self.quiet()
        self.ev("session.compacting", "desk", on=False)
        carrier = self.immediate(line)
        self.assertFalse(self.msg(carrier).get("injected"))

    def test_codex_recovers_only_unread_rows_on_restart_and_clears_the_original_badge(self):
        for read in (False, True):
            with self.subTest(read=read):
                self.setUp()
                self.start()
                self.ev("engines.set", channel="core", main="claude", allowed=["claude", "codex"])
                self.st["sessions"]["desk"]["engine"] = "codex"
                self.ev("turn.started", "desk")
                line = self.info()
                carrier = self.immediate(line)
                self.confirm(carrier)
                self.assertIn(line, self.st["sessions"]["desk"]["inserted_unread"])
                if read:
                    self.ev("turn.started", "desk", marker=carrier)
                    self.assertNotIn(line, self.st["sessions"]["desk"].get("inserted_unread", []))
                self.ev("session.exited", "desk", code=1)
                self.assertEqual(self.msg(line)["state"], "delivered" if read else "aside")
                self.ev("session.started", "desk")
                if read:
                    self.assertFalse(any(f"{line} from " in a.get("text", "") for a in self.actions))
                else:
                    resumed = self.immediate(line)
                    self.ev("turn.started", "desk", marker=resumed)
                    self.assertEqual(self.msg(line)["state"], "delivered")

    def test_only_the_same_senders_same_turn_can_repeat_an_already_read_summary_without_another_turn(self):
        self.start()
        self.ev("turn.started", "worker")
        first = self.info()
        carrier = self.immediate(first)
        self.assertEqual(self.msg(self.info()).get("merged_into"), first)
        self.ev("turn.started", "desk", marker=carrier)
        self.ev("turn.result", "desk", text="noted")
        again = self.info(ts=self.events[-1]["ts"] + 4)
        self.assertEqual(self.msg(again).get("merged_into"), first)
        self.quiet()
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        file = self.info(attachments=[{"path": "/test.log"}])
        other = self.ev("message.received", to="desk", text="the report is ready", fyi=True, **by("other"))
        self.ev("turn.result", "worker", text="finished")
        self.ev("turn.started", "worker")
        later = self.info()
        self.ev("session.compacting", "desk", on=False)
        self.immediate(file, other, later)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_equal_pending_text_under_two_owner_messages_keeps_both_contexts(self):
        self.start()
        self.ev("turn.started", "desk")
        self.ev("session.compacting", "desk", on=True)
        lines = []
        for i in range(2):
            root = self.ev("message.received", to="worker", text=f"verify {i}", **OWNER)
            self.ev("turn.started", "worker", marker=root)
            line = self.info("failed")
            self.assertEqual((self.msg(line)["state"], self.msg(line)["root"]), ("aside", root))
            lines.append(line)
            self.ev("turn.result", "worker", text="finished")
        self.ev("session.compacting", "desk", on=False)
        self.immediate(*lines)

    def test_exhausted_attempts_do_not_restart_the_budget(self):
        for busy in (False, True):
            with self.subTest(busy=busy):
                self.setUp()
                self.start()
                if busy:
                    self.ev("turn.started", "desk")
                line = self.info()
                carrier = self.immediate(line)
                for attempt in range(1, 5):
                    if busy:
                        self.ev("host.error", "desk", do="type", message=carrier, attempt=attempt)
                    else:
                        self.ev("timer.fired", carrier, ts=self.msg(carrier)["deadline"], attempt=attempt)
                self.assertEqual(self.msg(carrier)["state"], "failed")
                self.quiet()
                self.ev("message.fyi_now", "desk", **OWNER)
                self.assertIn(f"{line} from worker", self.actions[0]["text"])

    def test_parked_agent_takes_a_letter_sent_during_wake_and_no_empty_note(self):
        self.start()
        self.st["sessions"]["desk"].update(state="parked", role="agent")
        line = self.info()
        self.assertEqual([a["session"] for a in self.actions if a["do"] == "spawn"], ["desk"])
        ordinary = self.ev("message.received", to="desk", text="which version?", **OWNER)
        self.ev("session.started", "desk")
        self.assertEqual(self.immediate(line), ordinary)
        self.ev("turn.started", "desk", marker=ordinary)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.ev("turn.result", "desk", text="today's")
        self.quiet()

    def test_finished_executor_does_not_echo_its_raisers_old_update_or_lose_a_neighbours_note(self):
        Notices.start(self, busy=False)
        self.ev("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.ev("session.started", "other")
        self.st["sessions"]["worker"].update(state="parked", role="executor", raised_by="desk")
        old = self.ev("message.received", to="worker", text="old status", fyi=True, **by("desk"))
        self.st["delegations"]["d9"] = dict(id="d9", session="worker", by="desk", state="done", message="m9",
                                             created=999, since=self.events[-1]["ts"] + 1)
        self.enable()
        self.assertEqual(self.msg(old).get("reason"), "superseded")
        self.quiet()
        line = self.ev("message.received", to="worker", text="see err.log", fyi=True, **by("other"))
        self.assertEqual((self.msg(line)["session"], self.msg(line)["to"]), ("desk", "worker"))
        carrier = self.immediate(line)
        self.assertIn("for worker", next(a["text"] for a in self.actions if a["do"] == "type"))
        self.ev("turn.started", "desk", marker=carrier)
        self.assertEqual(self.st["sessions"]["worker"]["state"], "parked")
        self.quiet()

    def test_receipts_and_owner_notes_do_not_trigger_a_turn_and_ordinary_mail_keeps_its_timer(self):
        self.start()
        owner = self.ev("message.received", to="desk", text="thanks", fyi=True, **OWNER)
        reducer.new_message(self.st, "m777", "desk", "a receipt", 1000, origin=reducer.forms.ORIGIN_CORE, fyi=True)
        self.ev("turn.started", "desk")
        self.quiet()
        line = self.info()
        carrier = self.immediate(line)
        self.confirm(carrier)
        self.assertEqual(self.msg(line)["state"], "delivered")
        self.assertEqual([self.msg(i)["state"] for i in (owner, "m777")], ["aside", "aside"])
        letter = self.ev("message.received", to="desk", text="ordinary detail", **OWNER)
        self.assertFalse(self.sent())
        at = self.events[-1]["ts"]
        self.assertEqual(self.timer(at + 30)[0], at + 30)
        self.assertEqual(self.sent(), [letter])
        self.confirm(letter)
        self.assertEqual([self.msg(i)["state"] for i in (owner, "m777")], ["delivered", "delivered"])

    def test_manual_send_and_a_previous_carrier_survive_upgrade_without_a_second_delivery(self):
        Notices.start(self, busy=False)
        old = self.info()
        self.quiet()
        self.ev("message.fyi_now", "desk", **OWNER)
        (manual,) = self.sent()
        self.enable()
        self.ev("turn.started", "desk", marker=manual)
        self.assertEqual(self.msg(old)["state"], "delivered")
        self.quiet()
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_saved_asides_only_go_on_the_new_start_and_not_on_rollback(self):
        Notices.start(self, busy=False)
        old = self.info()
        ack = self.info("Thanks")
        self.quiet()
        snap = {"seq": self.st["seq"], "ts": self.events[-1]["ts"], "type": "core.snapshot", "data": {"state": self.st}}
        self.st, self.events = reducer.replay([snap]), [snap]
        self.ev("core.started", notice_delivery=2, run_delivery=1)
        self.quiet()
        self.enable()
        self.assertEqual(self.msg(ack).get("reason"), "superseded")
        carrier = self.immediate(old)
        self.ev("turn.started", "desk", marker=carrier)
        self.enable()
        self.quiet()
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_parked_agent_wakes_once_but_manual_sleep_or_stop_does_not(self):
        for state, stopped in (("asleep", False), ("parked", True), ("parked", False)):
            with self.subTest(state=state, stopped=stopped):
                self.setUp()
                self.start()
                self.st["sessions"]["desk"].update(state=state, stopped=stopped, role="agent")
                line = self.info()
                if stopped or state == "asleep":
                    self.quiet()
                    self.assertEqual(self.st["sessions"]["desk"]["state"], state)
                else:
                    self.assertEqual([a["session"] for a in self.actions if a["do"] == "spawn"], ["desk"])
                    self.ev("session.started", "desk")
                    self.ev("turn.started", "desk", marker=self.immediate(line))
                    self.assertEqual(self.msg(line)["state"], "delivered")
                    self.quiet()


class TaskStatus(test_minihub.Delegating):
    def test_a_tool_restart_keeps_the_open_parent_so_its_childs_reply_and_letters_arrive_in_order(self):
        self.ev("core.started", notice_delivery=2)
        self.minihub()
        did, head = self.task()
        self.ev("turn.started", "notes", marker=head)
        self.assertIsNone(self.run_task("job"))
        self.start("job")
        self.ev("catalog.loaded", tools={"docs": {"kind": "mcp", "risk": [], "server": {}}})
        self.assertIsNone(self.ev("tools.granted", "notes", tool="docs", **by("hub")))
        self.ev("turn.stopped", "notes")
        connected = f"m{self.seq}x2"
        self.ev("turn.result", "notes", text="still waiting")
        self.assertEqual(self.st["delegations"][did]["state"], "working")
        self.ev("session.started", "notes")
        self.ev("turn.started", "notes", marker=connected)
        turn = self.seq
        _, report = self.executor_done("job", text="the full report")
        self.ev("message.received", to="notes", text="also checked", **by("job"))
        detail = f"m{self.seq}"
        self.actions.clear()
        self.ev("timer.fired", "inbox:busy", attempt=0, ts=self.events[-1]["ts"] + 30)
        self.assertEqual([a["message"] for a in self.actions if a["do"] == "type" and a["session"] == "notes"],
                         [report, detail])
        self.ev("turn.started", "notes", marker=report, also=[detail])
        sess = self.st["sessions"]["notes"]
        self.assertEqual((sess["turn_seq"], sess["delegation"]), (turn, did))
        self.ev("turn.result", "notes", text="combined report")
        self.assertEqual([m["text"].splitlines()[0] for m in self.to("docs") if m.get("task") == did],
                         ["combined report"])
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_the_interim_status_expires_when_the_reply_arrives_and_closing_keeps_the_actual_reply(self):
        self.ev("core.started", notice_delivery=1)
        self.minihub()
        self.ev("turn.started", "hub")
        self.ev("delegation.created", session="notes", context="report", for_session="hub", **by("hub"))
        did, mid = f"d{self.seq}", f"m{self.seq}"
        self.turn("notes", mid, "passed on", runs=["job"])
        interim = f"m{self.seq - 1}"
        self.assertEqual(self.st["messages"][interim]["state"], "aside")
        self.start("job")
        _, report = self.executor_done("job", text="prepared")
        reply = self.turn("notes", report, "the report")
        self.assertEqual(self.st["messages"][interim]["state"], "failed")
        self.assertIsNone(self.ev("delegation.done", did, **by("hub")))
        self.ev("turn.stopped", "hub")
        self.assertEqual(self.st["messages"][reply]["state"], "typing")
        self.assertEqual([a["message"] for a in self.actions if a["do"] == "type" and a["session"] == "hub"], [reply])
