"""Short turns in pair mode. No process, browser or model."""
import copy
from types import SimpleNamespace
from unittest.mock import patch

import tests  # noqa: F401
from core import modelrecap, reducer, views
from core.daemon import Hub
from modules.telegram.bot import Bot
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by
from tests.test_model_pair import FULL, SHORT, answer, event, finish, incoming, pair, result, start


class Journey(mail.Fixture):
    def setup_turn(self, mode, previous, worker):
        h, p, calls = start(mode=mode, role=dict(executor_of="desk") if worker else {},
                            sid="s-job" if worker else "s-desk")
        self.flags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None))
        if previous:
            self.flags.pop("pair_ready", None)
        self.ev("core.started", **self.flags)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        if worker:
            self.ev("turn.started", "desk", marker=mid)
            self.launch()
            mid = self.assign()
            self.ev("turn.result", "desk", text="Waiting.")
        name = "job" if worker else "desk"
        return h, calls, name, mid

    def begin_pair(self, mode="pair", previous=False, worker=False, full=FULL, short=SHORT, count=1,
                   mutation=None, src="host", commands=False, error=False):
        h, calls, name, mid = self.setup_turn(mode, previous, worker)
        event(h, "turn/started", turn={"id": "T"})
        item = dict(type="userMessage", id="u", content=[dict(type="text", text=f"[hub:{mid} from user] Review.")])
        facts = event(h, "item/started", item=item)
        for i in range(count):
            tool = dict(type="dynamicToolCall", tool="bench_read", arguments={"n": i}, id=str(i), status="completed")
            facts += event(h, "item/started", item=tool)
            facts += event(h, "item/completed", item=tool)
        raw = pair(calls, full, short) if mode == "pair" else full
        msg = answer(raw)
        facts += event(h, "item/completed", item=msg)
        end = dict(id="T", items=[msg], itemsView="summary", status="failed" if error else "completed")
        facts += event(h, "turn/completed", turn=end)
        self.assertFalse(event(h, "turn/completed", turn=end))
        self.assertEqual(len(calls), 2)
        for kind, _, data in facts:
            if kind == "turn.result":
                if mutation:
                    mutation(data)
                if commands:
                    data["turns"] = 0
                data = modelrecap.admitted(self.st, name, data)
                self.received = data
            self.ev(kind, name, src=src if kind == "turn.result" else "host", **data)
        self.assertEqual(self.received["text"], full)
        self.reports = [a for a in self.actions if a["do"] == "recap"]
        self.inputs = [a for a in self.actions if a["do"] == "type"]
        self.host, self.calls, self.actor = h, calls, name
        self.seq = self.st["seq"]

    def publish(self):
        act, = self.reports
        self.assertEqual((act["session"], act["recap_of"]), (self.actor, self.seq))
        with patch("core.codexmodel.ask", side_effect=AssertionError):
            self.host.recap("desk", **{k: v for k, v in act.items() if k not in ("do", "session")})
        self.assertEqual(len(self.calls), 2)
        _, packet, _ = self.host.inbox.get_nowait()
        (_, _, data), = self.host._line("desk", packet)
        self.assertFalse(reducer.current_recap(self.st, self.actor, dict(data, text="Different."), 2000))
        self.assertTrue(reducer.current_recap(self.st, self.actor, data, 2000))
        self.snapshot()
        self.ev("session.recap", self.actor, src="host", **data)
        self.assertFalse(reducer.current_recap(self.st, self.actor, data, 2000))
        self.assertFalse(any(a["do"] in ("type", "spawn", "recap") for a in self.actions))
        self.assertEqual(self.st, reducer.replay(self.events))
        return data["text"]

    def row(self, name):
        reader = views.Reader()
        reader.feed_all(self.events)
        return next(s for s in reader.snapshot(now=2000)["sessions"] if s["name"] == name)


class ShortTurns(Journey):
    def test_owner_gets_a_valid_pair_even_with_no_tools_and_one_tool(self):
        for count, short in ((0, "再審査が必要です。公開禁止。"), (1, SHORT)):
            with self.subTest(count=count):
                self.setUp()
                self.begin_pair(count=count, short=short)
                self.assertEqual(len(self.reports), 1)
                self.assertEqual(self.publish(), short)
                self.assertEqual(self.row("desk")["away"]["text"], short)
                self.assertNotIn(short, Bot.doing(None, self.st["sessions"]["desk"]))
                self.assertFalse(self.inputs)

    def test_existing_paths_and_untrusted_turns_do_not_publish(self):
        for opts in (dict(mode="selection"), dict(previous=True), dict(short=""), dict(error=True),
                     dict(commands=True), dict(src="session"), dict(short=FULL), dict(short="test@example.invalid"),
                     dict(mutation=lambda d: d.update(cut=123456)),
                     dict(mutation=lambda d: d["model_recap"].update(thread="other")),
                     dict(mutation=lambda d: d["model_recap"].update(turn="old")),
                     dict(mutation=lambda d: d["model_recap"].update(sid="old"))):
            with self.subTest(opts=opts):
                self.setUp()
                self.begin_pair(**opts)
                self.assertFalse(self.reports)
        self.assertEqual(reducer.RECAP_TOOLS, 2)

    def test_one_tool_delivery_for_a_worker_remains_private_and_single(self):
        self.begin_pair(worker=True)
        self.assertEqual(len(self.reports), 1)
        self.assertEqual(len(self.inputs), 1)
        self.assertEqual(self.inputs[0]["text"].count(FULL), 1)
        self.assertNotIn(SHORT, self.inputs[0]["text"])
        self.assertNotIn(SHORT, self.publish())
        self.assertIsNone(modelrecap.preview(self.st, "job", ("desk", False)))
        self.ev("turn.started", "desk", marker=f"m{self.seq}x1")
        self.assertTrue(modelrecap.preview(self.st, "job", ("desk", False))[-1].endswith(SHORT))
        self.assertIsNone(modelrecap.preview(self.st, "job", (None, True)))
        self.assertIsNone(modelrecap.preview(self.st, "job", ("other", False)))
        self.assertNotIn(SHORT, str(self.row("job")))
        self.assertNotIn(SHORT, str(modelrecap.status(self.st["sessions"]["job"])))
        self.st["delegations"][self.did]["attempt_seq"] += 1
        self.assertFalse(modelrecap.preview(self.st, "job", ("desk", False)))

    def test_low_tool_recap_does_not_survive_another_context(self):
        for kind in ("session.compacted", "turn.started", "core.started", "session.started"):
            with self.subTest(kind=kind):
                self.setUp()
                self.begin_pair(count=0)
                self.assertEqual(len(self.reports), 1)
                data = dict(by="codex", text=SHORT, recap_of=self.seq)
                if kind == "core.started":
                    self.ev(kind, **self.flags)
                else:
                    self.ev(kind, "desk")
                self.assertFalse(reducer.current_recap(self.st, "desk", data, 2000))

    def test_repeat_before_or_after_publication_never_replaces_the_original(self):
        self.begin_pair()
        self.assertEqual(len(self.reports), 1)
        self.ev("turn.result", "desk", src="host", **self.received)
        self.assertFalse(self.actions)
        self.assertEqual(self.publish(), SHORT)
        self.ev("turn.result", "desk", src="host", **self.received)
        self.assertFalse(self.actions)
        self.assertEqual(self.st["sessions"]["desk"]["owner_out"], self.seq)


class Progress(Journey):
    WAIT = "Still waiting for the assignment."

    def request(self, names=("job",), count=1, summary="", previous=False, thread="root", native="T"):
        h, calls, name, mid = self.setup_turn("pair", previous, False)
        self.ev("turn.started", name, src="host", marker=mid, codex_turn=native, recap_thread=thread)
        for job in names:
            self.launch(job)
        for i in range(count):
            self.ev("turn.tool", name, id=str(i), name="Read", input={}, src="host")
        self.ev("turn.stopped", name, codex_turn="T", src="host")
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls, self.WAIT, summary)))
        self.ev("turn.result", name, src="host", **result(finish(h)))
        if summary:
            act, = [a for a in self.actions if a["do"] == "recap"]
            self.ev("session.recap", name, src="host", by="codex", text=act["prepared"], recap_of=act["recap_of"])
        else:
            self.assertFalse(any(a["do"] in ("recap", "type", "spawn") for a in self.actions))

    def line(self, who="desk"):
        return (self.row(who)["gist"] or {}).get("text", "")

    def test_an_unbound_empty_field_cannot_replace_the_reply_with_a_status(self):
        for kwargs in (dict(thread=None), dict(native=None)):
            with self.subTest(kwargs=kwargs):
                self.setUp()
                self.request(**kwargs)
                self.assertEqual(self.line(), self.WAIT)
                self.assertNotIn("pair_reply", self.st["sessions"]["desk"])

    def test_receipt_assignment_read_submission_review_and_acceptance(self):
        self.request()
        self.assertIn("request", self.line())
        self.assertNotIn("working", self.line())
        mid = self.assign()
        self.assertIn(self.did, self.line())
        self.assertIn("assigned", self.line())
        self.assertNotIn(self.WAIT, self.line())
        self.input(mid)
        self.assertIn("working", self.line())
        report = self.ev("turn.result", "job", src="host", turns=1, text="Private report.")
        self.assertIn("submitted", self.line())
        self.assertNotIn("accepted", self.line())
        self.assertIn("submitted", self.line("job"))
        self.assertNotIn("Private report.", self.line("job"))
        self.input(report + "x1")
        self.assertIn("review", self.line("job"))
        self.assertNotIn("accepted", self.line("job"))
        self.ev("delegation.done", self.did, success=int(report[1:]), **by("desk"))
        self.assertIn("accepted", self.line("job"))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_parallel_requests_are_distinct_and_not_presented_as_read(self):
        self.request(("blue", "green"), count=0)
        self.assertIn("blue", self.line())
        self.assertIn("green", self.line())
        self.input(self.assign("blue"))
        self.assertIn("working", self.line())
        self.assertIn("green", self.line())
        self.assertEqual(self.line().count("working"), 1)
        self.input(self.assign("green"))
        self.assertEqual(self.line().count("working"), 2)

    def test_important_owner_decision_wins_over_the_assignment_status(self):
        self.request(summary=SHORT)
        self.input(self.assign())
        self.assertEqual(self.line(), SHORT)
        self.assertEqual(self.row("desk")["out_head"], self.WAIT)
        self.assertNotIn(SHORT, str(self.st["sessions"]["desk"].get("gist")))

    def test_only_the_same_dispatch_may_replace_an_unread_routine_reply(self):
        for first in ("", SHORT):
            with self.subTest(first=first):
                self.setUp()
                self.request(summary=first)
                reply = self.row("desk")["owner_reply"]
                self.input(self.assign())
                report = self.ev("turn.result", "job", text="Draft submitted.", src="host", turns=1)
                self.input(report + "x1", read=False)
                self.ev("turn.started", "desk", marker=report + "x1", src="host", codex_turn="U", recap_thread="root")
                self.ev("turn.stopped", "desk", src="host", codex_turn="U")
                stamp = modelrecap.pair_stamp(FULL, "s-desk", "root", "U", SHORT)
                mid = self.ev("turn.result", "desk", text=FULL, engine="codex", turns=1, codex_turn="U",
                              src="host", model_recap=stamp)
                self.ev("session.recap", "desk", src="host", by="codex", text=SHORT, recap_of=int(mid[1:]))
                row = self.row("desk")
                self.assertEqual(row["gist"]["text"], SHORT)
                self.assertEqual(row["owner_reply"], reply)
                self.assertEqual(row["reply_head"], self.WAIT)
                self.assertEqual(row["gist"].get("follows"), None if first else reply)
                for key, value in (("root", "m999"), ("attempt_seq", -1), ("setter_sid", "other")):
                    changed = copy.deepcopy(self.st)
                    changed["delegations"][self.did][key] = value
                    line = modelrecap.progress(changed).get("desk", {})
                    self.assertNotIn("follows", line)
                    if key != "root":
                        self.assertNotIn("pair", line)

    def test_previous_start_uses_the_old_display(self):
        self.request(previous=True)
        self.input(self.assign())
        self.assertEqual(self.line(), self.WAIT)

    def test_stale_attempt_or_replaced_conversation_does_not_confirm_a_report(self):
        self.request()
        self.input(self.assign())
        self.ev("turn.result", "job", text="Submitted.", src="host", turns=1)
        self.assertIn("submitted", self.line())
        for name, key, value in (("job", "session_id", "new"), ("desk", "session_id", "replaced"),
                                 (None, "attempt_seq", 999), (None, "report_seq", 111)):
            changed = copy.deepcopy(self.st)
            row = changed["sessions"][name] if name else changed["delegations"][self.did]
            row[key] = value
            self.assertNotIn("submitted", str(modelrecap.progress(changed)))

    def test_a_plain_close_does_not_accept_a_report(self):
        self.request()
        self.input(self.assign())
        report = self.ev("turn.result", "job", text="Submitted.", src="host", turns=1)
        self.input(report + "x1")
        self.ev("delegation.done", self.did, **by("desk"))
        self.assertIn("closed", self.line("job"))
        self.assertNotIn("accepted", self.line("job"))
