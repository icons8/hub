"""An empty optional summary is a successful ordinary answer, never a request to the author."""
import unittest
from unittest.mock import patch
from types import SimpleNamespace

import tests  # noqa: F401
from core import modelrecap, reducer, views
from core.daemon import Hub
from hosts import codex_pair
from modules.telegram.bot import Bot
from modules.watch import watch
from tests import test_model_pair as original, test_task_mail as mail
from tests.test_core_notices import OWNER
from tests.test_model_pair import FULL, SHORT, start, pair, incoming, event, answer, finish, result
from tests.fakes.lang import report_ru as ru


class Guidance(unittest.TestCase):
    def test_decisions_while_waiting_take_priority_without_growing_the_rule(self):
        for role in ({}, {"executor_of": "desk"}, {"executor_of": "desk", "bus": "desk"}):
            _, proc, calls = start(role=role)
            rule = codex_pair.GIST
            self.assertEqual(proc.start_params["developerInstructions"].count(rule), 1)
            self.assertLessEqual(len(rule), 655)
            for term in ("blockers", "acceptance", "even while waiting", "restrictions", "checks", "numbers"):
                self.assertIn(term, rule)
            self.assertEqual(len(calls), 2)

    def test_priority_and_optional_progress_use_the_same_strict_schema(self):
        for role in ({}, {"executor_of": "desk"}, {"executor_of": "desk", "bus": "desk"}):
            host, proc, calls = start(role=role)
            text = proc.start_params["developerInstructions"]
            self.assertIn(codex_pair.GIST, text)
            self.assertLess(len(codex_pair.GIST), 729)
            for part in ("milestone", "empty", "routine", "bans", "conditions", "caveats", "pending",
                         "changed decisions", "480", "user", "full_*", "summary", "protocol"):
                self.assertIn(part, codex_pair.GIST.lower())
            params = calls[1]["params"]
            self.assertEqual(params["model"], "sample")
            self.assertEqual(params["effort"], "medium")
            schema = params["outputSchema"]
            self.assertFalse(schema["additionalProperties"])
            self.assertEqual(tuple(schema["properties"]), tuple(schema["required"]))
            self.assertEqual(len(schema["required"]), 2)
            incoming(host, calls)
            raw = pair(calls, SHORT, "")
            event(host, "item/completed", item=answer(raw))
            data = result(finish(host))
            self.assertFalse(data["is_error"])
            self.assertNotIn("model_recap", data)
            self.assertEqual(data["text"], SHORT)
            self.assertEqual(len(calls), 2)


class Status(mail.Fixture):
    drive = original.Publishing.drive

    def empty(self, **kw):
        with patch.object(original, "pair", side_effect=lambda calls, full, short: pair(calls, full, "")):
            return self.drive(**kw)

    def snapshot_row(self):
        reader = views.Reader()
        for e in self.events:
            reader.feed(e)
        return next(s for s in reader.snapshot(now=2000)["sessions"] if s["name"] == "desk")

    def test_assignment_overtakes_a_pending_status_without_reasking_the_author(self):
        h, _, calls = start()
        flags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None))
        self.ev("core.started", **flags)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        self.ev("turn.started", "desk", src="host", marker=mid, codex_turn="T", recap_thread="root")
        self.launch()
        for key in ("1", "2"):
            self.ev("turn.tool", "desk", src="host", id=key, name="Read", input={})
        self.ev("turn.stopped", "desk", src="host", codex_turn="T")
        incoming(h, calls)
        body = "Still awaiting assignment."
        event(h, "item/completed", item=answer(pair(calls, body, "")))
        self.ev("turn.result", "desk", src="host", **result(finish(h)))
        action, = [a for a in self.actions if a["do"] == "recap"]
        report = action["recap_of"]
        task = self.assign()
        pending = self.snapshot_row()["gist"]["text"]
        self.assertIn(self.did, pending)
        self.assertNotIn(body, pending)
        self.assertNotIn("hub show", pending)  # this reference has not been published yet
        self.ev("session.recap", "desk", src="host", by="codex", text=action["prepared"], recap_of=report)
        row = self.snapshot_row()
        self.assertIn(self.did, row["gist"]["text"])
        self.assertNotIn(body, row["gist"]["text"])
        self.assertIn(body, row["out_head"])
        self.assertNotIn("working", row["gist"]["text"])
        self.ev("turn.started", "job", marker=task)
        row = self.snapshot_row()
        self.assertIn("working", row["gist"]["text"])
        self.assertIn(f"hub show m{report} --full", row["gist"]["text"])
        self.assertFalse(any(a["do"] in ("type", "spawn") for a in self.actions))

    def test_one_tool_update_does_not_leave_an_old_promise_visible(self):
        self.assertEqual(self.drive(), SHORT)
        mid = self.ev("message.received", to="desk", text="Continue.", **OWNER)
        self.ev("turn.started", "desk", marker=mid, codex_turn="next", recap_thread="root", src="host")
        self.ev("turn.tool", "desk", src="host", id="a", name="Read", input={})
        self.ev("turn.stopped", "desk", src="host", codex_turn="next")
        text = ru("{Clarified}. {Wait_reply}. {Release_still_forbidden}.")
        self.ev("turn.result", "desk", src="host", engine="codex", turns=1, codex_turn="next", text=text)
        self.assertFalse(any(a["do"] in ("type", "spawn", "recap") for a in self.actions))
        row = self.snapshot_row()
        self.assertNotIn(SHORT, str(row.get("away")))
        self.assertEqual(row["gist"]["text"], text)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_important_stage_still_contains_its_standalone_summary(self):
        stage = ru("{Trials_stopped}. B02 {not_passed}. {Ban_until_retest}.")
        self.assertEqual(self.drive(short=stage), stage)
        row = self.snapshot_row()
        self.assertEqual(row["away"]["text"], stage)
        self.assertNotIn(stage, Bot.doing(None, self.st["sessions"]["desk"]))

    def test_empty_owner_summary_keeps_question_and_full_text(self):
        full = ru("{Checking}. {Choice_of_two}. {Which}?")
        with patch("core.codexmodel.ask", side_effect=AssertionError):
            text = self.empty(full=full)
        self.assertIn("hub show m", text)
        calls = []
        w = watch.Watcher(self.dir, cfg={}, needs=lambda q: calls.append(q) or {"needs": True, "ask": "Which?"})
        w.started = True
        w.refresh = lambda now: None
        for e in self.events:
            w.feed(e, e["ts"])
        with patch.object(watch.spool, "put") as put:
            w.owner_needed(self.events[-1]["ts"] + 1)
            self.assertEqual(len(calls), 1)
            self.assertIn(full, calls[0])
            self.assertEqual(put.call_args.args[1:3], ("watch.needs_owner", "desk"))

    def test_an_accidentally_empty_handin_is_not_an_approval_or_a_second_input(self):
        self.empty(worker=True)
        self.assertEqual(self.st["delegations"][self.did]["state"], "replied")
        self.assertIsNone(self.st["delegations"][self.did].get("success_seq"))
        self.assertEqual(self.st["delegations"][self.did]["reply"], FULL)
        self.assertFalse(modelrecap.preview(self.st, "job", ("desk", False)))
        self.assertEqual(len(self.delivery), 1)
        self.assertEqual(self.delivery[0]["text"].count(FULL), 1)
        self.assertEqual(self.delivery[0]["session"], "desk")
        self.snapshot()
        self.assertEqual(reducer.replay(self.events), self.st)
