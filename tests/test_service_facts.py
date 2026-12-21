"""Replays of the watchdog's decisions and the Codex recap boundary. No model or process."""
import os
import queue
import threading
import types
import unittest
from unittest import mock

import tests  # noqa: F401
from core import reducer, spool
from core.daemon import Hub
from hosts import codex, codex_life
from modules.watch import watch
from tests import test_task_mail as mail
from tests.test_core_notices import by


FEATURES = dict(version=3, coord_actions=1, coord_dispatch=1, coord_mail=1, task_dependencies=1, service_facts=1)
REPORT = ("The inventory is incomplete and publication remains on hold.\n\n"
          "| Part | Result |\n|---|---|\n| Guide | Missing |\n\n"
          "The guide is missing. The editor has the source list.")


def buffered():
    host = codex.CodexHost.__new__(codex.CodexHost)
    calls = []
    proc = types.SimpleNamespace(thread="one", turn=None, active_input=None,
                                 call=lambda *args: calls.append(args) or len(calls))
    host.procs = {"desk": proc}
    host.lock, host.inbox, host.clock = threading.Lock(), queue.Queue(), lambda: 10
    host.alive = lambda name: True
    return host, proc, calls


class Recaps(mail.Fixture):
    def finish(self, name, text, **kw):
        for i in range(2):
            self.ev("turn.tool", name, src="host", id=str(i), name="Read", input={})
        self.ev("turn.stopped", name, src="host")
        self.ev("turn.result", name, src="host", engine="codex", turns=1, text=text, **kw)
        return next(a for a in self.actions if a["do"] == "recap")

    def report(self, text=REPORT, dependencies=1, **kw):
        self.begin(**{**FEATURES, "task_dependencies": dependencies})
        self.launch()
        self.input(self.assign())
        self.ev("turn.result", "desk", text="Awaiting the report.")
        return self.finish("job", text, **kw)

    def test_own_summary_survives_the_handoff_and_the_review_is_independent(self):
        result = self.report()
        self.assertIn("publication remains on hold", result.get("prepared", ""))
        self.assertIn("The guide is missing", result["prepared"])
        self.assertIn("Part | Result", result["prepared"])
        self.assertIn("Guide | Missing", result["prepared"])
        mid, = self.sent()
        self.assertIn("| Guide | Missing |", self.input(mid))
        review = self.finish("desk", REPORT.replace("editor has the source list", "review found a second omission"))
        self.assertIn("second omission", review.get("prepared", ""))
        self.assertNotIn("editor", review["prepared"])
        self.assertEqual(self.st["delegations"][self.did]["state"], "replied")
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_untrusted_or_partial_material_uses_the_model(self):
        self.assertNotIn("prepared", self.report(dependencies=0))
        for body in ("Yes", REPORT + " Approve?", REPORT + "\n> copied words", REPORT + "\n`cat files`",
                     REPORT.replace("|---|---|", "| guidance needed |"), REPORT + "\n| details |\nCurrent.",
                     REPORT + " https://example.invalid", REPORT + " end." * 160, REPORT + "\n~~cancelled~~"):
            with self.subTest(body=body[-20:]):
                self.setUp()
                self.assertNotIn("prepared", self.report(body))
        self.setUp()
        self.assertNotIn("prepared", self.report(cut=9000))

    def test_details_must_fit_without_dropping_an_exception_in_the_table(self):
        body = REPORT.replace("| Guide | Missing |", "| Guide | Missing |\n" * 36 + "| Label | New failure |")
        self.assertNotIn("prepared", self.report(body))

    def ready(self):
        self.begin(**FEATURES)
        self.ev("session.waiting", "desk", text="Waiting for full inventory.", **by("desk"))
        action = self.finish("desk", "The inventory is under review.")
        host, proc, calls = buffered()
        host.recap("desk", **{k: v for k, v in action.items() if k not in ("do", "session")})
        self.assertFalse(calls)
        name, packet, _ = host.inbox.get_nowait()
        (_, _, data), = codex_life.notice(proc, name, packet["method"], packet["params"])
        return data

    def test_pending_summary_cannot_overwrite_a_newer_context(self):
        for event, body in (("turn.started", {}), ("session.compacted", {}), ("session.started", {}),
                            ("session.reload_requested", dict(channel="web", owner=True)),
                            ("session.waiting", dict(text="Different work.", **by("desk"))),
                            ("core.started", {"service_facts": 1})):
            with self.subTest(event=event):
                self.setUp()
                data = self.ready()
                self.ev(event, None if event == "core.started" else "desk", **body)
                self.ev("session.recap", "desk", src="host", **data)
                self.assertNotIn("away", self.st["sessions"]["desk"])

    def test_change_of_role_discards_the_in_flight_model_reply(self):
        self.begin(**FEATURES)
        self.ev("turn.started", "worker")
        self.finish("worker", REPORT)
        seq = self.st["seq"]
        self.ev("session.role_set", "worker", role="agent", about="A new job.", channel="web", owner=True)
        self.ev("session.recap", "worker", src="host", by="codex", text="Obsolete.", recap_of=seq)
        self.assertNotIn("away", self.st["sessions"]["worker"])

    def test_prepared_recap_is_once_even_with_a_snapshot(self):
        data = self.ready()
        self.ev("session.recap", "desk", src="host", **data)
        first = self.st["sessions"]["desk"]["away"]
        self.assertIn("Waiting for full inventory", first["text"])
        self.snapshot()
        self.ev("session.recap", "desk", src="host", **data)
        self.assertEqual(first, self.st["sessions"]["desk"]["away"])

    def test_explicit_legacy_host_recap_without_a_request_is_still_supported(self):
        self.begin(**FEATURES)
        self.ev("session.recap", "worker", src="host", by="codex", text="The user asked for this.")
        self.assertIn("away", self.st["sessions"]["worker"])

    def test_no_obsolete_line_in_the_published_journal_or_timeline(self):
        data = self.ready()
        self.ev("turn.started", "desk")
        # A host poll in memory, with no server or spool files.
        h = Hub.__new__(Hub)
        h.clock, h.spool_dir, h.state = lambda: 1700, self.dir, self.st
        h.host = types.SimpleNamespace(poll=lambda: [("session.recap", "desk", data)])
        published = []
        h.record = lambda t, n, data, **kw: published.append((t, n, data))
        h.collect()
        self.assertFalse(published)

    def test_waiting_summary_expires_when_the_worker_reports_before_publication(self):
        self.begin(**FEATURES)
        self.launch()
        self.input(self.assign())
        status = self.finish("desk", "The reviewer has the full inventory.")
        self.assertIn("prepared", status)
        seq = self.st["seq"]
        self.finish("job", REPORT)
        self.ev("session.recap", "desk", src="host", by="codex", text=status["prepared"], recap_of=seq)
        self.assertNotIn("away", self.st["sessions"]["desk"])

    def test_waiting_summary_is_not_current_after_a_host_failure(self):
        data = self.ready()
        self.ev("host.error", "desk", src="host", do="type", error="transport lost")
        self.ev("session.recap", "desk", src="host", **data)
        self.assertNotIn("away", self.st["sessions"]["desk"])

    def test_no_model_start_for_a_superseded_thread_tail(self):
        host, proc, calls = buffered()
        host.recap("desk", recap_of=15, codex_turn="old")
        self.assertEqual(calls[0][0], "thread/turns/list")
        latest = {"id": "new", "items": [{"type": "agentMessage", "text": "Other work."}]}
        with mock.patch.object(threading, "Thread") as start:
            codex_life.response(proc, "desk", "thread/turns/list", {}, {"id": 1, "result": {"data": [latest]}})
        self.assertFalse(start.called)

    def test_ready_summary_never_waits_behind_an_older_model_call(self):
        host, proc, _ = buffered()
        host.life_recaps = {"desk", "busy"}
        self.assertEqual(host.recap("desk", prepared="The new task is done.", recap_of=17), "sent")
        self.assertEqual(host.inbox.get_nowait()[1]["params"]["recap"], "The new task is done.")

    def test_incoming_tool_json_is_compact_without_rewriting_user_or_agent_messages(self):
        host, proc, _ = buffered()
        host.recap("desk", recap_of=17, codex_turn="abc")
        content = 'Text with  spaces and "k": "v"'
        tool = {"type": "dynamicToolCall", "tool": "read", "arguments": {"title": content}}
        items = [{"type": "userMessage", "content": [{"type": "text", "text": content}]},
                 tool, {"type": "agentMessage", "text": content}]
        msg = {"id": 1, "result": {"data": [{"id": "abc", "items": items}]}}
        with mock.patch.object(threading, "Thread") as start:
            codex_life.response(proc, "desk", "thread/turns/list", {}, msg)
        tail = start.call_args.kwargs["args"][2]
        self.assertIn("User: " + content, tail)
        self.assertIn("Agent: " + content, tail)
        self.assertIn('{"tool":"read","arguments":{"title":"Text with  spaces', tail)

    def test_long_context_keeps_the_same_oldest_visible_text_and_each_user_message(self):
        body = {"type": "userMessage", "content": [{"type": "text", "text": "first." * 220}]}
        tool = {"type": "dynamicToolCall", "tool": "read", "arguments": {"title": "input  text"}}
        result = {"data": [{"items": [body, tool, body, tool]} for _ in range(4)]}
        orig = codex_life.tail(result)
        compact = codex_life.tail(result, compact=True)
        self.assertEqual(compact.split("\n\n")[0], orig.split("\n\n")[0])
        self.assertEqual(compact.count("User: "), orig.count("User: "))
        self.assertLess(len(compact), len(orig))

    def test_provider_retries_do_not_report_a_failure_or_erase_the_last_text(self):
        host, _, _ = buffered()
        proc = host.procs["desk"] = codex.CodexProcess(types.SimpleNamespace(), "sid", False)
        proc.thread, proc.last_text = "one", "Waiting for a response."
        error = {"threadId": "one", "error": {"message": "A transport error."}, "willRetry": True}
        self.assertEqual(host._line("desk", {"method": "error", "params": error}), [])
        self.assertEqual(proc.last_text, "Waiting for a response.")
        host._line("desk", {"method": "error", "params": dict(error, willRetry=False)})
        self.assertEqual(proc.last_text, "A transport error.")

    def test_the_model_fallback_is_bound_to_the_same_source_as_the_local_path(self):
        from core import codexmodel
        host, proc, _ = buffered()
        host.state_dir = self.dir
        host.recap("desk", recap_of=42, codex_turn="abc")
        recent = {"id": "abc", "items": [{"type": "agentMessage", "text": "Ready for review."}]}
        with mock.patch.object(codexmodel, "ask", return_value={"recap": "Review is next."}):
            codex_life.response(proc, "desk", "thread/turns/list", {}, {"id": 1, "result": {"data": [recent]}})
            name, packet, _ = host.inbox.get(timeout=5)
        (_, _, data), = codex_life.notice(proc, name, packet["method"], packet["params"])
        self.assertEqual(data, {"by": "codex", "text": "Review is next.", "recap_of": 42})


class Monitor(mail.Fixture):
    def prepare(self, version=1):
        self.begin(**{**FEATURES, "service_facts": version})
        self.ev("turn.started", "worker", src="host", codex_turn="turn")
        self.ev("turn.tool", "worker", src="host", id="a", name="Bash",
                input={"command": "build", "timeout": 500000})

    def monitor(self, events):
        self.asked, self.needs = [], []
        w = watch.Watcher(self.dir, cfg={}, ask=lambda q: self.asked.append(q) or {"trouble": False},
                          needs=lambda q: self.needs.append(q) or {"needs": False})
        w.started = True
        w.refresh = lambda now: None
        w.recaps = lambda now: None
        for e in events:
            w.feed(e, e["ts"])
        w.fresh.pop("desk", None)
        return w

    def test_running_tool_saves_a_check_without_losing_the_timeout(self):
        self.prepare()
        w = self.monitor(self.events)
        now = self.events[-1]["ts"]
        w.decide(now + 210)
        self.assertEqual(self.asked, [])
        w.decide(now + 560)
        self.assertEqual(len(self.asked), 1)

    def test_old_version_keeps_the_check(self):
        self.prepare(0)
        w = self.monitor(self.events)
        w.decide(self.events[-1]["ts"] + 210)
        self.assertEqual(len(self.asked), 1)

    def test_successful_root_tool_has_just_returned_but_the_next_real_gap_is_still_checked(self):
        self.prepare()
        now = self.events[-1]["ts"] + 210
        self.ev("turn.tool_result", "worker", src="host", id="a", error=False, ts=now)
        w = self.monitor(self.events)
        w.decide(now + 2)
        self.assertFalse(self.asked)
        w.decide(now + watch.HUNG_MIN)
        self.assertEqual(len(self.asked), 1)

    def test_unknown_or_failing_tool_keeps_the_standard_path(self):
        for result in (dict(id="a", error=True), dict(id="b", error=False), dict(id="a", error=False, parent="nested"),
                       dict(id="a", error=False, src="session")):
            with self.subTest(result=result):
                self.setUp()
                self.prepare()
                now = self.events[-1]["ts"] + 210
                self.ev("turn.tool_result", "worker", ts=now, **{"src": "host", **result})
                w = self.monitor(self.events)
                w.decide(now + 1)
                self.assertEqual(len(self.asked), 1)
        self.setUp()
        self.prepare()
        self.ev("turn.tool_result", "worker", src="host", id="a", error=True, text="missing")
        w = self.monitor(self.events)
        w.decide(self.events[-1]["ts"] + 210)
        self.assertEqual(len(self.asked), 1)

    def test_same_number_at_a_rotation_is_not_another_owner_check(self):
        self.prepare()
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", turns=1, engine="codex", text=REPORT)
        w = self.monitor(self.events)
        w.owner_needed(1500)
        w.feed(self.events[-1], 1501)
        w.owner_needed(1501)
        self.assertEqual(len(self.needs), 1)
        self.ev("turn.started", "worker", src="host")
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", turns=1, engine="codex", text=REPORT)
        for e in self.events[-3:]:
            w.feed(e, 1510)
        w.owner_needed(1510)
        self.assertEqual(len(self.needs), 2)

    def test_still_checks_the_full_result_for_an_owner_action(self):
        self.prepare()
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", turns=1, engine="codex", text=REPORT)
        w = self.monitor(self.events)
        w.decide(self.events[-1]["ts"] + 1)
        self.assertEqual(len(self.needs), 1)
        self.assertIn(REPORT, self.needs[0])

    def test_same_exit_after_restart_is_one_fact_and_next_exit_is_new(self):
        self.prepare()
        self.ev("session.exited", "worker", why="reconcile")
        self.ev("session.started", "worker")
        now = self.events[-1]["ts"] + watch.STALL + 1
        self.monitor(self.events).facts(now)
        box = os.path.join(self.dir, "spool")
        def alerts():
            return [e for _, e in spool.take(box) if e["type"] == "watch.alert" and e["data"]["kind"] == "stalled"]
        first, = alerts()
        self.ev("watch.alert", "worker", ts=now, src="watch", **first["data"])
        self.ev("core.started", service_facts=1)
        self.monitor(self.events).facts(now + 7200)
        self.assertEqual(len(alerts()), 1)
        self.ev("turn.started", "worker", ts=now + 7201)
        self.ev("session.exited", "worker", why="reconcile")
        self.ev("session.started", "worker")
        self.monitor(self.events).facts(now + 9000)
        self.assertEqual(len(alerts()), 2)

    def test_two_outstanding_watchers_cannot_commit_the_same_stall_twice(self):
        self.prepare()
        self.ev("session.exited", "worker", why="reconcile")
        stop = self.st["seq"]
        self.ev("session.started", "worker")
        data = dict(kind="stalled", reason="The interrupted turn is still idle.", stop_seq=stop, channel="cli")
        self.ev("watch.alert", "worker", src="watch", ts=20000, **data)
        before = list(self.st["messages"])
        self.snapshot()
        self.ev("watch.alert", "worker", src="watch", ts=30000, **data)
        self.assertEqual(before, list(self.st["messages"]))

    def test_snapshot_recovers_an_unreported_interruption(self):
        self.prepare()
        self.ev("session.exited", "worker", why="reconcile")
        self.ev("session.started", "worker")
        snapshot = dict(type="core.snapshot", seq=self.st["seq"], ts=1013, data={"state": self.st})
        self.monitor([snapshot]).facts(4000)
        self.assertIn("stalled", [e["data"]["kind"] for _, e in spool.take(os.path.join(self.dir, "spool"))])

    def test_hub_crash_receipt_survives_restart_but_a_new_crash_is_new(self):
        self.prepare()
        self.ev("session.exited", "desk", why="lost")
        self.ev("session.exited", "desk", why="lost")
        self.monitor(self.events).facts(3000)
        notice, = [e for _, e in spool.take(os.path.join(self.dir, "spool")) if e["type"] == "owner.notify"]
        self.ev("owner.notify", ts=3001, src="watch", **notice["data"])
        self.snapshot()
        self.ev("core.started", service_facts=1)
        self.ev("owner.notify", ts=6000, src="watch", **notice["data"])
        self.assertEqual(len(self.st["notices"]), 1)
        self.ev("session.exited", "desk", why="lost")
        self.monitor(self.events).facts(9000)
        notices = [e for _, e in spool.take(os.path.join(self.dir, "spool")) if e["type"] == "owner.notify"]
        self.assertEqual(len(notices), 2)

    def test_delayed_response_is_not_recent_after_a_version_change(self):
        self.prepare()
        self.ev("turn.tool", "worker", src="host", id="b", name="Read", input={})
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", engine="codex", turns=1, text=REPORT)
        seq = self.st["seq"]
        self.ev("core.started")
        self.snapshot()
        self.ev("core.started", service_facts=1)
        self.ev("session.recap", "worker", src="host", text="Late.", by="codex", recap_of=seq)
        self.assertNotIn("away", self.st["sessions"]["worker"])

    def test_one_rendering_of_the_same_final_answer_keeps_both_events(self):
        self.prepare()
        self.ev("session.said", "worker", src="host", text=REPORT)
        self.ev("turn.stopped", "worker", src="host", codex_turn="turn")
        self.ev("turn.result", "worker", src="host", engine="codex", turns=1, text=REPORT, codex_turn="turn")
        text = watch.digest("worker", self.st["sessions"]["worker"], self.events[-3:], 0, 1300, self.st)
        self.assertEqual(text.count("publication remains on hold"), 1)
        self.assertIn("turn ended", text)
        self.assertIn("session wrote", text)

    def test_duplicate_elision_never_points_outside_the_visible_window(self):
        self.prepare()
        self.ev("session.said", "worker", src="host", text=REPORT)
        self.ev("turn.stopped", "worker", src="host", codex_turn="turn")
        self.ev("turn.result", "worker", src="host", engine="codex", turns=1, text=REPORT, codex_turn="turn")
        with mock.patch.object(watch, "MAX_CHARS", 180):
            text = watch.digest("worker", self.st["sessions"]["worker"], self.events[-3:], 0, 1300, self.st)
        self.assertIn("publication remains on hold", text)
