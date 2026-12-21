"""Exercise dispatch through the daemon and the real host without starting a process."""
import copy
import json
from types import SimpleNamespace
from unittest.mock import patch

import tests  # noqa: F401
from core import modelrecap, pairguard, passive, reducer, views
from core.daemon import Hub
from hosts import codex, codex_pair
from tests import test_task_mail as mail
from modules.watch import watch
from tests.test_core_notices import OWNER, by
from tests.test_model_pair import FULL, SHORT, answer, event, finish, first, incoming, result, start
from tests.fakes.lang import report_ru as ru


class Transport(mail.Fixture):
    def open(self, legacy=False, resume=False, archived_fyi=False):
        h, old, self.calls = start(resume=resume)
        proc = codex.CodexProcess(None, "s-desk", resume)
        proc.host, proc.thread, proc.model, proc.selected = h, "root", old.model, old.model
        proc.start_params, proc.write = old.start_params, self.calls.append
        self.calls.clear()
        h.mod_input = lambda n, text, message: text
        h.procs = {"desk": proc}
        self.h, self.p = h, proc
        self.flags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None))
        if archived_fyi:   # replay a saved automatic FYI, never enabled on a public start
            self.flags["fyi_delivery"] = 1
        if legacy:
            self.flags.pop("pair_guard", None)
        self.ev("core.started", **self.flags)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        self.head = self.ev("message.received", to="desk", text="Review.", **OWNER)

    def send_input(self, suffix=""):
        action, = [a for a in self.actions if a["do"] == "type" and a["session"] == "desk"]
        hub = Hub.__new__(Hub)
        hub.host, hub.state, hub.state_dir = self.h, self.st, self.dir
        hub.record = lambda k, n, data: self.ev(k, n, **data)
        with patch("core.taskrec.delivery", return_value=("", None)):
            hub.execute(action)
        self.assertEqual(self.events[-1]["type"], "host.done")
        self.assertEqual(self.calls[-1]["params"]["input"][0]["text"], action["text"] + suffix)
        return self.calls[-1]["params"].get("outputSchema")

    def read_input(self, ack=True):
        if ack:
            self.h._line("desk", {"id": self.calls[-1]["id"], "result": {"turn": {"id": "T"}}})
        read, = incoming(self.h, self.calls)
        self.ev(*read[:2], src="host", **read[2])

    def internal(self):
        self.ev("turn.started", "desk", marker=self.head)
        self.launch()
        self.input(self.assign())
        self.ev("turn.result", "desk", text="Waiting.")
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.mid = self.post("question", "Is it ready?")

    def packet(self, full=FULL, short=SHORT, need="no"):
        return {first(self.calls): full, "summary": short, "needs_owner": need}

    def close(self, raw, *, damaged=False):
        msg = answer(raw)
        said, = event(self.h, "item/completed", item=msg)
        self.assertFalse(event(self.h, "item/completed", item=msg))
        self.assertEqual(said[0], "session.said")
        end = dict(msg, text=raw + "!") if damaged else msg
        facts = finish(self.h, [end])
        self.assertFalse(finish(self.h, [end]))
        self.assertEqual(said[2]["text"], result(facts)["text"])
        return facts

    def test_owner_schema_and_bound_flag_without_second_call(self):
        for resume in (True, False):
            with self.subTest(resume=resume):
                self.setUp()
                self.open(resume=resume)
                schema = self.send_input()
                self.assertEqual(self.flags.get("pair_guard"), 1)
                self.assertIn("needs_owner", self.p.start_params["developerInstructions"])
                self.assertNotIn("mail_*", codex_pair.GIST)
                self.assertRegex(first(self.calls), r"^init_[0-9a-f]{16}$")
                self.assertEqual(schema["required"], [first(self.calls), "summary", "needs_owner"])
                self.assertEqual(set(schema["properties"]["needs_owner"]["enum"]), {"yes", "no", "wait"})
                self.assertFalse(schema["additionalProperties"])
                self.read_input()
                data = result(self.close(json.dumps(self.packet())))
                self.assertEqual(data["text"], FULL)
                self.assertEqual(data["needs_owner"]["value"], "no")
                self.assertEqual(data["model_recap"]["summary"], SHORT)
                self.assertEqual(len(self.calls), 1)

    def test_only_a_clean_start_can_offer_a_receipt(self):
        self.mixed(self.open)

    def mixed(self, begin):
        for case in ("module", "context", "queued"):
            with self.subTest(case=case):
                self.setUp()
                begin()
                if case == "module":
                    self.h.mod_input = lambda n, text, message: text + " Review."
                if case == "context":
                    self.p.turn_extra["additionalContext"]["more"] = "Review."
                if case == "queued":
                    action, = [a for a in self.actions if a["do"] == "type"]
                    self.p.held.add("test")
                    self.h.type("desk", action["text"], message=action["message"],
                                **pairguard.delivery(self.st, "desk", action))
                    self.h.type("desk", "[hub:m500 from user] Review.", message="m500")
                    self.p.held.clear()
                    self.h._flush(self.p)
                    schema = self.calls[-1]["params"]["outputSchema"]
                else:
                    schema = self.send_input(" Review." if case == "module" else "")
                self.assertRegex(first(self.calls), r"^must_[0-9a-f]{16}$")
                self.assertEqual(schema["required"], [first(self.calls), "summary"])

    def test_legacy_and_conflicting_routes_stay_neutral(self):
        for changed in ("old", "session", "attempt", "batch", "worker", "stale", "owner", "report"):
            with self.subTest(changed=changed):
                self.setUp()
                self.open(legacy=changed == "old")
                self.internal()
                s = self.st["sessions"]["desk"]
                if changed == "session":
                    self.p.session_id = "other"
                if changed == "attempt":
                    self.st["delegations"][self.did]["attempt_seq"] += 1
                if changed == "batch":
                    self.msg(self.mid)["batch"] = ["m99"]
                if changed == "worker":
                    s["delegation"] = "d1"
                if changed == "stale":
                    self.msg(self.mid)["sent_in"] += 1
                if changed == "owner":
                    self.msg(self.mid)["from_owner"] = True
                if changed == "report":
                    self.msg(self.mid)["report_turn"] = self.attempt
                self.assertEqual(self.send_input()["required"], [first(self.calls), "summary"])
                self.assertTrue(first(self.calls).startswith("must_"))

    def test_only_exact_schema_can_label_a_result(self):
        for kind in ("missing", "extra", "type", "duplicate", "wrong", "conflict", "no_ack", "steer", "pending", "error"):
            with self.subTest(kind=kind):
                self.setUp()
                self.open()
                self.send_input()
                self.read_input(ack=kind != "no_ack")
                data = self.packet(full='{"answer":"ok"}', short="", need="wait")
                if kind == "missing":
                    del data["needs_owner"]
                if kind == "extra":
                    data["extra"] = 1
                if kind == "type":
                    data["needs_owner"] = False
                if kind == "wrong":
                    data["needs_owner"] = "WAIT"
                if kind == "steer":
                    event(self.h, "item/started", item=dict(type="userMessage", id="b", content=[]))
                if kind == "pending":
                    self.h.type("desk", "[hub:m502 from user] Review.", message="m502")
                if kind == "error":
                    event(self.h, "item/completed", item=dict(type="commandExecution", id="cmd",
                                                               command="check", status="failed", exitCode=1))
                raw = json.dumps(data)
                if kind == "duplicate":
                    raw = raw[:-1] + ', "needs_owner":"wait"}'
                d = result(self.close(raw, damaged=kind == "conflict"))
                self.assertEqual(d["text"], '{"answer":"ok"}')
                self.assertNotIn("needs_owner", d)

    def test_retry_after_a_steer_cannot_reuse_an_internal_route(self):
        self.open()
        self.internal()
        self.p.turn = "previous"
        self.send_input()
        self.assertEqual(self.calls[-1]["method"], "turn/steer")
        self.h._line("desk", {"id": self.calls[-1]["id"], "error": {"message": "ended"}})
        self.assertEqual(self.calls[-1]["method"], "turn/start")
        self.assertTrue(first(self.calls).startswith("must_"))
        self.assertEqual(self.calls[-1]["params"]["outputSchema"]["required"], [first(self.calls), "summary"])

    def test_exact_formats_even_under_a_false_wait(self):
        for text in ('{"full":"wait","summary":"","needs_owner":"wait"}', "   print('test')\n", "完了"):
            self.setUp()
            self.open(resume=True)
            self.send_input()
            self.read_input()
            data = result(self.close(json.dumps(self.packet(text, "", "wait"))))
            self.assertEqual(data["text"], text)
            self.assertNotIn("receipt_requested", data)

    def test_unintended_empty_and_broken_completion_are_not_receipts(self):
        for full, short, value, damage in (("", "", "no", False), ("", "", "yes", False),
                                            (" ", "", "wait", False), ("", SHORT, "wait", False),
                                            ("", "", "wait", True)):
            self.setUp()
            self.open()
            self.send_input()
            self.read_input()
            msg = answer(json.dumps(self.packet(full, short, value)))
            event(self.h, "item/completed", item=msg)
            data = result(finish(self.h, [dict(msg, id="other")] if damage else [msg]))
            self.assertNotIn("receipt_requested", data)
            self.assertTrue(data["is_error"])
            self.assertTrue(data["text"].strip())
            self.assertNotIn(first(self.calls), data["text"])
            self.assertEqual(len(self.calls), 1)

    def test_steer_cancels_the_choice_but_empty_payload_remains_visible(self):
        self.open(resume=True)
        self.send_input()
        payload = self.packet("", "", "wait")
        self.read_input()
        self.h.type("desk", "[hub:m500 from user] Review.", message="m500")
        event(self.h, "item/started", item=dict(type="userMessage", id="s", content=self.calls[-1]["params"]["input"]))
        data = result(self.close(json.dumps(payload)))
        self.assertNotIn("needs_owner", data)
        d = modelrecap.admitted(self.st, "desk", data)
        self.assertFalse(d["pair_receipt"])
        self.assertTrue(d["text"])
        self.assertFalse(d["is_error"])

    def test_owner_choice_requires_the_complete_successful_host_event(self):
        self.open()
        self.send_input()
        self.read_input()
        self.launch()
        stop, report = self.close(json.dumps(self.packet("", "", "wait")))
        self.ev(*stop[:2], src="host", **stop[2])
        self.assertTrue(modelrecap.admitted(self.st, "desk", report[2])["pair_receipt"])
        for conflict in (dict(turns=True), dict(cut=True), dict(subtype="interrupted"), dict(receipt_requested=1),
                         dict(is_error=True), dict(engine="other"), dict(model_recap={}), dict(codex_turn="stale")):
            data = modelrecap.admitted(self.st, "desk", dict(report[2], **conflict))
            self.assertFalse(data.get("pair_receipt"), conflict)
            self.assertTrue(data["text"])


class Internal(mail.Fixture):
    open, internal = Transport.open, Transport.internal
    send_input, read_input = Transport.send_input, Transport.read_input

    def letter(self, resume=False):
        self.setUp()
        self.open(resume=resume)
        self.internal()
        self.schema = self.send_input()
        self.read_input()
        return first(self.calls)

    def verify(self, facts, expected):
        data = result(facts)
        self.assertEqual(data["is_error"], expected is None)
        self.assertEqual(data["text"], expected if expected is not None else pairguard.INCOMPLETE)
        self.assertFalse({"needs_owner", "model_recap", "receipt_requested", "pair_fyi", "recap_empty"} & data.keys())
        self.assertNotIn(first(self.calls[:1]), str(facts))
        self.assertNotIn(SHORT, str(facts))
        self.assertEqual([d["text"] for k, _, d in facts if k == "session.said"], [] if expected is None else [expected])
        self.assertFalse(finish(self.h))

    def test_only_one_required_string_and_literal_reply_on_new_and_resumed_threads(self):
        for resume, text, view in ((False, '{"full_example":"保留","summary":"dato"}', "summary"),
                                   (True, "  print('ok')\r\n", "notLoaded"), (True, "未完", "full")):
            with self.subTest(resume=resume, view=view):
                key = self.letter(resume)
                self.assertRegex(key, r"^full_[0-9a-f]{16}$")
                self.assertEqual(self.schema, dict(type="object", required=[key], properties={key: {"type": "string"}},
                                                   additionalProperties=False))
                msg = answer(json.dumps({key: text}), phase=None)
                facts = [] if view == "full" else event(self.h, "item/completed", item=msg)
                end = dict(id="T", status="completed", itemsView=view, items=[] if view == "notLoaded" else [msg])
                self.verify(facts + event(self.h, "turn/completed", turn=end), text)
                self.assertEqual(len(self.calls), 1)

    def test_missing_answer_cannot_be_filled_from_a_summary_or_progress(self):
        for case in ("none", "summary_only", "notLoaded", "no_key", "space", "empty", "wrong_type", "broken", "duplicate"):
            with self.subTest(case=case):
                key = self.letter()
                event(self.h, "item/completed", item=answer("Progress.", phase="commentary", id="p"))
                payload = {key: {"space": " \n", "empty": "", "wrong_type": None}.get(case, FULL), "summary": SHORT}
                if case == "no_key":
                    del payload[key]
                raw = json.dumps(payload)
                if case == "broken":
                    raw = raw[:30]
                if case == "duplicate":
                    raw = raw[:-1] + ', "' + key + '":"other"}'
                msg = answer(raw)
                view = {"summary_only": "summary", "notLoaded": "notLoaded"}.get(case, "full")
                items = [] if case in ("none", "notLoaded") else [msg]
                facts = event(self.h, "item/completed", item=msg) if items and view == "full" else []
                end = dict(id="T", status="completed", itemsView=view, items=items)
                self.verify(facts + event(self.h, "turn/completed", turn=end), None)
                self.assertEqual(len(self.calls), 1)

    def test_no_second_final_or_private_metadata_from_a_conflicting_packet(self):
        for other in ("a", "b"):
            with self.subTest(other=other):
                key = self.letter()
                msg = answer(json.dumps({key: FULL, "summary": SHORT}))
                later = answer(json.dumps({key: "Other.", "summary": ""}), id=other)
                facts = event(self.h, "item/completed", item=msg)
                for repeated in (msg, later):
                    self.assertFalse(event(self.h, "item/completed", item=repeated))
                self.verify(facts + finish(self.h, [later]), FULL)

    def test_foreign_final_and_failed_turn_cannot_supply_a_success(self):
        for case in ("thread", "turn", "failed", "interrupted", "error"):
            with self.subTest(case=case):
                key = self.letter()
                msg = answer(json.dumps({key: FULL}))
                if case in ("thread", "turn"):
                    bad = {"threadId": "child"} if case == "thread" else {"turnId": "earlier"}
                    self.assertFalse(event(self.h, "item/completed", item=msg, **bad))
                    self.verify(finish(self.h), None)
                else:
                    turn = dict(id="T", status="completed" if case == "error" else case, items=[msg],
                                error={"message": "failed"})
                    data = result(event(self.h, "turn/completed", turn=turn))
                    self.assertTrue(data["is_error"])
                    self.assertNotIn(key, str(data))
                    self.assertNotIn("model_recap", data)

    def test_only_the_final_field_can_be_the_reply_even_after_a_comment_or_on_error(self):
        for case in ("comment", "error", "rejected", "unread", "conflict"):
            with self.subTest(case=case):
                self.setUp()
                self.open()
                self.internal()
                self.send_input()
                key = first(self.calls)
                self.h._line("desk", {"id": self.calls[-1]["id"], "result": {"turn": {
                    "id": "stale" if case == "conflict" else "T"}}})
                if case == "unread":
                    event(self.h, "turn/started", turn={"id": "T"})
                else:
                    incoming(self.h, self.calls)
                raw = json.dumps({key: "Private.", "summary": SHORT}, ensure_ascii=False)
                if case == "comment":
                    self.assertFalse(event(self.h, "item/completed", item=answer(raw, phase="commentary", id="p")))
                if case in ("error", "rejected"):
                    error = dict(message="Rejected " + raw)
                    if case == "error":
                        event(self.h, "error", error=error)
                    turn = dict(id="T", status="failed", error=error if case == "rejected" else None)
                    self.verify(event(self.h, "turn/completed", turn=turn), None)
                else:
                    msg = answer(json.dumps({key: FULL}))
                    facts = event(self.h, "item/completed", item=msg)
                    self.verify(facts + finish(self.h, [msg]), FULL if case == "comment" else None)

    def test_next_turn_uses_its_own_pair_after_a_single_field_reply(self):
        key = self.letter(resume=True)
        msg = answer(json.dumps({key: FULL}))
        self.verify(event(self.h, "item/completed", item=msg) + finish(self.h, [msg]), FULL)
        self.h.type("desk", "[hub:m500 from user] Review.", message="m500")
        self.assertNotEqual(first(self.calls), key)
        self.assertEqual(self.calls[-1]["params"]["outputSchema"]["required"], [first(self.calls), "summary"])
        incoming(self.h, self.calls, turn="next")
        raw = json.dumps({first(self.calls): FULL, "summary": SHORT})
        event(self.h, "item/completed", turnId="next", item=answer(raw))
        data = result(finish(self.h, turn="next"))
        self.assertEqual(data["model_recap"]["summary"], SHORT)
        self.assertEqual(len(self.calls), 2)

    def test_a_tool_mention_or_late_comment_cannot_replace_the_answer_without_phase(self):
        for case in ("mention", "comment", "echo"):
            with self.subTest(case=case):
                key = self.letter()
                raw = json.dumps({key: FULL})
                msg = answer(raw, phase=None)
                if case != "comment":
                    tool = dict(id="tool", type="commandExecution", aggregatedOutput=key if case == "mention" else raw)
                    event(self.h, "item/completed", item=tool)
                facts = event(self.h, "item/completed", item=msg)
                if case == "comment":
                    event(self.h, "item/completed", item=answer("Progress.", phase="commentary", id="p"))
                self.verify(facts + finish(self.h, [msg]), None if case == "echo" else FULL)

    def test_late_owner_input_gets_the_complete_answer_under_the_original_schema(self):
        key = self.letter(resume=True)
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        self.ev("message.inject", mid, **OWNER)
        self.assertIsNone(self.send_input())
        self.assertEqual(self.calls[-1]["method"], "turn/steer")
        read = dict(type="userMessage", id="s", content=self.calls[-1]["params"]["input"])
        for k, n, data in event(self.h, "item/started", item=read):
            self.ev(k, n, src="host", **data)
        self.assertEqual(self.msg(mid)["state"], "delivered")
        self.assertTrue(self.st["sessions"]["desk"]["turn_owner"])
        for i in ("1", "2"):
            self.ev("turn.tool", "desk", src="host", id=i, name="Read", input={})
        msg = answer(json.dumps({key: FULL, "summary": SHORT}))
        facts = event(self.h, "item/completed", item=msg) + finish(self.h, [msg])
        self.verify(facts, FULL)
        for k, n, data in facts:
            self.ev(k, n, src="host", **modelrecap.admitted(self.st, n, data))
        ref = self.st["seq"]
        self.assertEqual(self.st["sessions"]["desk"]["owner_reply"], ref)
        action, = [a for a in self.actions if a["do"] == "recap"]
        self.assertNotIn(SHORT, action["prepared"])
        self.ev("session.recap", "desk", src="host", by="codex", text=action["prepared"], recap_of=ref)
        with patch("core.journal.event_at", return_value=self.events[ref-1]):
            self.assertEqual(passive.entry(self.dir, self.st, f"m{ref}", None)[-1], FULL)
            self.assertFalse(passive.entry(self.dir, self.st, f"m{ref}", "job"))
        self.assertEqual(self.st, reducer.replay(self.events))
        self.assertEqual(len(self.calls), 2)

    def test_mixed_or_unconfirmed_input_gets_the_regular_pair(self):
        for case in ("rider", "attachment", "context", "module", "sender", "queued"):
            with self.subTest(case=case):
                self.setUp()
                self.open()
                self.internal()
                action, = [a for a in self.actions if a["do"] == "type"]
                if case == "rider":
                    action["text"] += "\n[hub:m500 from user] Review."
                if case == "attachment":
                    action["attachments"] = [dict(mime="image/png", path="test.png")]
                if case == "context":
                    self.p.turn_extra["additionalContext"]["more"] = "Review."
                if case == "module":
                    self.h.mod_input = lambda n, text, message: text + " Review."
                if case == "sender":
                    self.msg(self.mid)["from"] = {"kind": "session", "name": "another"}
                if case == "queued":
                    actions = self.actions
                    self.ev("message.received", to="desk", text="Review.", **OWNER)
                    self.actions = actions
                schema = self.send_input(" Review." if case == "module" else "")
                self.assertEqual(schema["required"], [first(self.calls), "summary"])
                self.assertTrue(first(self.calls).startswith("must_"))

    def test_queued_input_cannot_take_the_next_turn_or_steer_schema(self):
        self.setUp()
        self.open()
        self.internal()
        action, = [a for a in self.actions if a["do"] == "type"]
        self.p.held.add("test")
        self.h.type("desk", action["text"], message=self.mid, **pairguard.delivery(self.st, "desk", action))
        self.h.type("desk", "[hub:m500 from user] Review.", message="m500")
        self.p.held.clear()
        self.h._flush(self.p)
        self.assertEqual(self.calls[0]["params"]["outputSchema"]["required"], [first(self.calls), "summary"])
        self.assertTrue(first(self.calls).startswith("must_"))
        event(self.h, "turn/started", turn={"id": "T"})
        self.assertEqual([c["method"] for c in self.calls], ["turn/start", "turn/steer"])
        self.assertNotIn("outputSchema", self.calls[1]["params"])


JA = ("ハブは担当者への作業依頼を受け付けました。現在、担当者からの確認事項または最終的な作業報告が、この依頼の自動通知として"
      "こちらへ正式に届くのを待っているところです。")
ES = "El centro registró la solicitud para el equipo de revisión. Espero su consulta o el informe completo."
AR = "تم تسجيل طلب المراجعة وإرساله إلى المنفذ. أنتظر الآن استفسار المنفذ أو وصول التقرير النهائي."
RU = ru("{Hub_accepted} job {registered_wait}.")


class Information(mail.Fixture):
    open, send_input, read_input = Transport.open, Transport.send_input, Transport.read_input

    def test_only_a_clean_start_can_offer_silence(self):
        Transport.mixed(self, self.info)

    def info(self, *, legacy=False, resume=False):
        self.open(legacy=legacy, resume=resume, archived_fyi=True)
        self.ev("turn.started", "desk", marker=self.head)
        self.launch()
        self.input(self.assign())
        self.ev("turn.stopped", "desk")
        self.ev("turn.result", "desk", text="Previous reply.")
        self.note_id = self.ev("message.received", to="desk", text="確認中。", fyi=True, **by("job"))
        self.mid, = self.sent()
        self.assertTrue(self.msg(self.mid)["fyi_auto"])

    def read(self, **kw):
        schema = self.send_input()
        self.assertRegex(first(self.calls), r"^info_[0-9a-f]{16}$")
        self.assertEqual(schema["required"], [first(self.calls), "summary"])
        self.read_input(**kw)
        self.assertTrue(self.st["sessions"]["desk"]["turn_service"])
        return answer(json.dumps({first(self.calls): "", "summary": ""}))

    def end(self, items, *, view="summary", **extra):
        turn = dict(id="T", status="completed", itemsView=view, items=items)
        turn.update(extra)
        facts = event(self.h, "turn/completed", turn=turn)
        self.assertEqual([x[0] for x in facts], ["turn.stopped", "turn.result"])
        self.assertFalse(event(self.h, "turn/completed", turn=turn))
        self.ev("turn.stopped", "desk", src="host", **facts[0][2])
        return result(facts)

    def test_only_the_automatic_info_turn_can_finish_without_an_answer(self):
        for view, phase in (("summary", None), ("full", "final_answer"), ("notLoaded", None)):
            with self.subTest(view=view):
                self.setUp()
                self.info(resume=view == "summary")
                before = self.st["sessions"]["desk"]
                msg = dict(self.read(), phase=phase)
                self.assertFalse(event(self.h, "item/completed", item=msg))
                self.assertFalse(event(self.h, "item/completed", item=msg))
                data = self.end([] if view == "notLoaded" else [msg], view=view)
                self.assertFalse(data["is_error"], data)
                accepted = modelrecap.admitted(self.st, "desk", data)
                self.assertEqual((accepted["text"], accepted["subtype"]), ("", "success"))
                for key in ("needs_owner", "model_recap", "receipt_requested", "pair_receipt"):
                    self.assertNotIn(key, accepted)
                self.ev("turn.result", "desk", src="host", **accepted)
                for key in ("last_out", "owner_out", "waiting", "attention", "gist"):
                    self.assertEqual(before.get(key), self.st["sessions"]["desk"].get(key))
                self.assertEqual(self.msg(self.note_id)["state"], "delivered")
                self.assertEqual(len(self.calls), 1)
                self.assertFalse([a for a in self.actions if a["do"] in ("type", "spawn", "recap")])
                self.assertNotIn("pair_fyi", accepted)
                self.assertTrue(modelrecap.duplicate(self.st, self.st["sessions"]["desk"], accepted))
                self.ev("turn.result", "desk", src="host", **accepted)
                self.assertFalse(self.actions)

    def read_fault(self, fault):
        self.send_input()
        if fault != "no_ack":
            reply = {"turn": {"id": "stale" if fault == "wrong_turn" else "T"}}
            self.h._line("desk", {"id": self.calls[-1]["id"], "result": reply})
        block = dict(self.calls[-1]["params"]["input"][0])
        if fault == "different_input":
            block["text"] += " Act now."
        event(self.h, "turn/started", turn={"id": "T"})
        if fault != "no_input":
            event(self.h, "item/started", item=dict(type="userMessage", id="u", content=[block]))

    def test_silence_needs_a_complete_matching_stream(self):
        for fault in ("no_ack", "wrong_turn", "wrong_thread", "missing_item", "wrong_id", "error", "interrupted",
                      "other_phase", "two", "conflict", "tool", "comment", "missing_all", "no_input", "different_input"):
            with self.subTest(fault=fault):
                self.setUp()
                self.info()
                self.read_fault(fault)
                msg = answer(json.dumps({first(self.calls): "", "summary": ""}))
                if fault == "tool":
                    event(self.h, "item/completed", item=dict(type="commandExecution", id="c", exitCode=0))
                if fault == "comment":
                    event(self.h, "item/completed", item=answer("Details.", phase="commentary", id="c"))
                if fault == "other_phase":
                    msg["phase"] = "partial_answer"
                if fault not in ("missing_item", "missing_all"):
                    event(self.h, "item/completed", item=msg, threadId="other" if fault == "wrong_thread" else "root")
                if fault == "two":
                    event(self.h, "item/completed", item=dict(msg, id="b"))
                end = [dict(msg)]
                if fault == "wrong_id":
                    end[0]["id"] = "b"
                if fault == "conflict":
                    end[0]["text"] += " "
                extras = {"error": {"message": "failed"}} if fault == "error" else {}
                if fault == "interrupted":
                    extras["status"] = "interrupted"
                data = self.end([] if fault == "missing_all" else end, **extras)
                self.assertTrue(data["is_error"])
                self.assertNotIn("pair_fyi", data)

    def test_blank_stream_or_just_a_full_view_never_confirms_silence(self):
        for raw in (None, "", " ", "{}", "[]"):
            with self.subTest(raw=raw):
                self.setUp()
                self.info()
                msg = self.read()
                if raw is not None:
                    event(self.h, "item/completed", item=dict(msg, text=raw))
                self.assertTrue(self.end([msg], view="full")["is_error"])

    def test_conflicting_repeat_or_out_of_order_input_is_not_a_quiet_finish(self):
        for fault in ("empty_repeat", "before_read", "wrong_start_id", "missing_status", "extra_start"):
            with self.subTest(fault=fault):
                self.setUp()
                self.info()
                self.send_input()
                self.h._line("desk", {"id": self.calls[-1]["id"], "result": {"turn": {"id": "T"}}})
                msg = answer(json.dumps({first(self.calls): "", "summary": ""}))
                event(self.h, "turn/started", turn={"id": "T"})
                if fault == "before_read":
                    event(self.h, "item/completed", item=msg)
                user = dict(type="userMessage", id="u", content=self.calls[-1]["params"]["input"])
                event(self.h, "item/started", item=user)
                if fault == "wrong_start_id":
                    event(self.h, "item/started", item=dict(msg, text="", id="old"))
                event(self.h, "item/completed", item=msg)
                if fault == "empty_repeat":
                    event(self.h, "item/completed", item=dict(msg, text=""))
                if fault == "extra_start":
                    event(self.h, "item/started", item=dict(type="dynamicToolCall", id="tool", tool="status"))
                status = None if fault == "missing_status" else "completed"
                self.assertTrue(self.end([msg], status=status)["is_error"])

    def test_only_the_service_marker_matters_even_for_an_ordinary_idle_recipient(self):
        self.info()
        self.st["sessions"]["desk"].update(kind="work", role="work")
        msg = self.read()
        event(self.h, "item/completed", item=msg)
        accepted = modelrecap.admitted(self.st, "desk", self.end([msg]))
        self.assertFalse(accepted["is_error"])

    def test_a_real_question_with_an_info_rider_or_a_report_still_needs_an_answer(self):
        for kind in ("question", "owner", "report"):
            with self.subTest(kind=kind):
                self.setUp()
                self.open()
                self.ev("turn.started", "desk", marker=self.head)
                self.launch()
                self.input(self.assign())
                self.attempt = self.st["delegations"][self.did]["attempt_seq"]
                self.ev("message.received", to="desk", text="For information only.", fyi=True, **OWNER)
                self.ev("turn.result", "desk", text="Previous.")
                if kind == "question":
                    self.post("question", "¿Autorizas el cambio?")
                elif kind == "owner":
                    self.ev("message.received", to="desk", text="For information only. No reply or action requested.", **OWNER)
                else:
                    self.ev("turn.result", "job", text=FULL)
                self.send_input()
                self.read_input()
                payload = {first(self.calls): "", "summary": ""}
                if kind == "owner":
                    payload["needs_owner"] = "no"
                msg = answer(json.dumps(payload))
                event(self.h, "item/completed", item=msg)
                self.assertTrue(self.end([msg])["is_error"])

    def test_a_plain_answer_in_a_full_view_is_still_the_answer(self):
        self.info()
        self.read()
        said, _, report = finish(self.h, [answer("Plain text.")])
        self.assertEqual((said[0], said[2]["text"]), ("session.said", "Plain text."))
        self.assertEqual(report[2]["text"], "Plain text.")
        self.assertFalse(report[2]["is_error"])

    def change_carrier(self, change):
        marker, row = self.msg(self.mid), self.msg(self.note_id)
        if change == "wrong_sid":
            self.p.session_id = "other"
        if change == "wrong_route":
            marker["from"] = {"kind": "session", "name": "job"}
        if change == "batch":
            marker["batch"] = ["m99"]
        if change == "owner":
            row["from_owner"] = True
        if change == "report":
            row["report_turn"] = 1
        if change == "request":
            row["mail_kind"] = "question"
        if change == "other_reader":
            row["session"] = "job"
        if change == "attempt":
            marker["attempt"] += 1
        if change == "aside":
            marker.pop("fyi_auto")
        if change == "no_notice":
            self.st.pop("fyi_delivery_seq")
        if change == "injected":
            marker["injected"] = True
        if change == "added_context":
            self.actions[0]["text"] += " Respond."
        if change == "module":
            self.h.mod_input = lambda n, text, message: text + " Respond."

    def test_steer_and_changed_read_cannot_silence_a_real_request(self):
        for change in ("steer", "second_read", "wrong_sid", "old_guard", "wrong_route", "batch", "owner", "report",
                       "request", "other_reader", "attempt", "aside", "no_notice", "injected", "added_context", "module"):
            with self.subTest(change=change):
                self.setUp()
                self.info(legacy=change == "old_guard")
                self.change_carrier(change)
                self.send_input(" Respond." if change == "module" else "")
                self.read_input()
                msg = answer(json.dumps({first(self.calls): "", "summary": ""}))
                if change in ("steer", "second_read"):
                    block = dict(type="text", text="[hub:m500 from user] 続けてください。")
                    if change == "steer":
                        self.h.type("desk", block["text"], message="m500")
                    else:
                        event(self.h, "item/started", item=dict(type="userMessage", id="v", content=[block]))
                event(self.h, "item/completed", item=msg)
                data = self.end([msg])
                self.assertTrue(modelrecap.admitted(self.st, "desk", data)["is_error"])

    def test_fyi_proof_is_checked_again_before_journalling(self):
        self.info()
        msg = self.read()
        event(self.h, "item/completed", item=msg)
        data = self.end([msg])
        self.assertIn("pair_fyi", data)
        for change in ("session_id", "turn_marker", "turn_seq", "input_turn", "recap_thread", "turn_service",
                       "turn_owner", "delegation", "read_seq", "restart", "missing_origin", "retyped",
                       "unrelated_task", "wrong_mid"):
            with self.subTest(change=change):
                st = copy.deepcopy(self.st)
                if change == "read_seq":
                    st["messages"][self.note_id]["read_seq"] -= 1
                elif change == "missing_origin":
                    st["messages"][self.mid].pop("origin")
                elif change == "wrong_mid":
                    st["messages"][self.mid]["id"] = "m500"
                elif change == "retyped":
                    st["messages"][self.mid]["attempt"] += 1
                elif change == "unrelated_task":
                    st["messages"][self.mid]["task"] = "d500"
                elif change == "restart":
                    st["started_seq"] = st["seq"]
                else:
                    st["sessions"]["desk"][change] = {"turn_service": False, "turn_seq": 1}.get(change, "other")
                rejected = modelrecap.admitted(st, "desk", data)
                self.assertTrue(rejected["is_error"])
                self.assertNotIn("pair_fyi", rejected)

    def test_partial_or_mixed_proof_and_ambiguous_sources_are_not_silent(self):
        self.info()
        msg = self.read()
        event(self.h, "item/completed", item=msg)
        data = self.end([msg])
        for field in ("text", "is_error", "recap_empty", "turns", "codex_turn"):
            with self.subTest(field=field):
                broken = dict(data)
                del broken[field]
                self.assertTrue(modelrecap.admitted(self.st, "desk", broken)["is_error"])
        for wrong in ("duplicate", "sender", "empty", "wrong_id"):
            with self.subTest(source=wrong):
                st = copy.deepcopy(self.st)
                row = st["messages"][self.note_id]
                if wrong == "duplicate":
                    st["messages"][self.mid]["fyi_rows"].append(self.note_id)
                if wrong == "sender":
                    row["sender"] = "stranger"
                if wrong == "empty":
                    st["messages"][self.mid]["fyi_rows"] = []
                if wrong == "wrong_id":
                    row["id"] = "m400"
                self.assertTrue(modelrecap.admitted(st, "desk", data)["is_error"])
        contaminated = dict(data, text=FULL, model_recap={"summary": SHORT})
        actual = modelrecap.admitted(self.st, "desk", contaminated)
        self.assertEqual(actual["text"], FULL)
        self.assertNotIn("model_recap", actual)

    def test_steered_reply_is_preserved_once_even_after_an_automatic_fyi(self):
        self.info()
        self.read()
        self.h.type("desk", "[hub:m500 from user] Responda en JSON.", message="m500")
        self.assertEqual(self.calls[-1]["method"], "turn/steer")
        event(self.h, "item/started", item=dict(type="userMessage", id="v", content=self.calls[-1]["params"]["input"]))
        text = '{"result": "一行", "summary": ""}'
        msg = answer(json.dumps({first(self.calls[:1]): text, "summary": ""}))
        said, = event(self.h, "item/completed", item=msg)
        self.assertFalse(event(self.h, "item/completed", item=msg))
        data = self.end([msg])
        self.assertEqual((said[2]["text"], data["text"]), (text, text))
        self.assertFalse(data["is_error"])
        self.assertNotIn("pair_fyi", data)
        self.assertEqual(len(self.calls), 2)

    def test_empty_is_literal_and_authored_words_are_preserved(self):
        for payload in ({"summary": " "}, {"summary": SHORT}, {"summary": "", "extra": 0}, {"summary": None},
                        {}, {"summary": "", "needs_owner": "wait"}, " ", None, "{}", FULL):
            with self.subTest(case=payload):
                self.setUp()
                self.info()
                msg = self.read()
                body = ({first(self.calls): "", **payload} if isinstance(payload, dict)
                        else {first(self.calls): payload, "summary": ""})
                msg["text"] = json.dumps(body)
                said = event(self.h, "item/completed", item=msg)
                data = self.end([msg])
                self.assertNotIn("pair_fyi", data)
                if payload in (FULL, "{}"):
                    self.assertFalse(data["is_error"])
                    self.assertEqual((len(said), said[0][2]["text"], data["text"]), (1, payload, payload))
                else:
                    self.assertTrue(data["is_error"])


class Check(mail.Fixture):
    open, send_input, read_input, packet, close = (Transport.open, Transport.send_input, Transport.read_input,
                                                   Transport.packet, Transport.close)

    def simulate(self, text="", value="wait", short="", *, count=1, legacy=False, queued=False,
                 explicit=True, mutate=None, snapshot=False, launch=True, change=None):
        self.setUp()
        self.open(legacy=legacy)
        self.send_input()
        self.read_input()
        for i in range(count):
            tool = dict(type="dynamicToolCall", tool="bench_read", arguments={"n": i}, id=str(i), status="completed")
            for kind in ("item/started", "item/completed"):
                for k, n, data in event(self.h, kind, item=tool):
                    self.ev(k, n, src="host", **data)
        if launch:
            self.dispatch = self.launch(**({"wait_for_reply": "受信待ち"} if explicit else {}))
        if launch and not queued:
            self.input(self.assign())
        payload = self.packet(text, short, value)
        if legacy:
            del payload["needs_owner"]
        for k, n, data in self.close(json.dumps(payload)):
            if k == "turn.result":
                self.assertEqual(data["text"], text)
                if change:
                    change(self.st)
                data = modelrecap.admitted(self.st, n, data)
                if text:
                    self.assertEqual(data["text"], text)
                    self.assertNotIn("pair_receipt", data)
                else:
                    self.assertFalse(data["is_error"])
                    self.assertTrue(data["text"])
                    self.assertIn("pair_receipt", data)
                if mutate:
                    mutate(data)
            self.ev(k, n, src="host", **data)
        return self.observe(snapshot)

    def observe(self, snapshot):
        self.checks = []
        w = watch.Watcher(self.dir, cfg={}, needs=lambda q: self.checks.append(q) or {"needs": False})
        w.started = True
        for e in self.events:
            if snapshot and e["type"] == "turn.result":
                w.feed(dict(type="core.snapshot", seq=w.state["seq"], ts=e["ts"],
                            data={"state": copy.deepcopy(w.state)}), e["ts"])
            w.feed(e, e["ts"])
        return w

    def verify(self, w, n, change=None):
        now = self.events[-1]["ts"] + 1
        refresh = iter([change])
        def update(t):
            if apply := next(refresh, None):
                apply(w.state)
        w.refresh = update
        w.owner_needed(now)
        w.feed(self.events[-1], now)
        w.owner_needed(now + 1)
        self.assertEqual(len(self.checks), n)
        self.assertFalse(w.results)

    def test_explicit_and_automatic_dispatch_are_bound_across_the_refresh(self):
        for count, text in enumerate((JA, AR, ES)):
            for queued in (False, True):
                for explicit in (True, False):
                    with self.subTest(count=count, queued=queued, explicit=explicit):
                        self.assertGreaterEqual(len(text), 80)
                        self.verify(self.simulate(text, count=count, queued=queued, explicit=explicit), 1)
                        w = self.simulate(count=count, queued=queued, explicit=explicit, snapshot=True)
                        data = self.events[-1]["data"]
                        self.assertTrue(data["pair_receipt"])
                        self.assertIn(str(self.dispatch), data["text"])
                        self.verify(w, 0)
                        self.assertIn("desk", w.promises)

    def test_receipt_is_displayed_once_by_the_core_without_an_author_reply(self):
        w = self.simulate()
        self.verify(w, 0)
        reader = views.Reader()
        reader.feed_all(self.events)
        text = self.events[-1]["data"]["text"]
        rows = [r for r in reader.timeline("desk", since=0)["items"] if r.get("text") == text]
        self.assertEqual([r["kind"] for r in rows], ["sys"])
        self.assertEqual(self.st.get("badge_links", {}).get(self.head), {"session": "desk", "seq": rows[0]["seq"]})
        self.assertNotIn("needs_owner", str(rows))
        self.assertFalse(any(e["type"] == "session.said" and e["data"]["text"] for e in self.events))
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")
        self.assertFalse(self.sent("job") or self.sent())

    def test_unconfirmed_wait_has_a_visible_warning_and_normal_control(self):
        for opts in (dict(launch=False), dict(change=lambda st: st["sessions"]["desk"].pop("waiting")),
                     dict(change=lambda st: st["sessions"]["desk"].update(recap_thread="other"))):
            w = self.simulate(**opts)
            data = self.events[-1]["data"]
            self.assertFalse(data["pair_receipt"])
            self.assertGreaterEqual(len(data["text"]), 80)
            self.verify(w, 1)

    def test_no_language_fallback_and_no_blanket_false(self):
        self.verify(self.simulate(RU, legacy=True), 0)
        for value in (None, False, "no", "yes", "not-known"):
            with self.subTest(value=value):
                self.verify(self.simulate(RU, value), 1)
        for length in (79, 80, 81):
            self.verify(self.simulate(ES[:length], "no"), int(length >= 80))

    def test_mixed_requests_and_invalid_or_stale_proof_stay_on_watch(self):
        for text, value, short in [(AR + " هل توافق؟", "wait", ""), (JA + " 確認しますか？", "wait", ""),
                                   (ES + " ¿Confirma?", "wait", ""), (ES + " Indique la fecha.", "yes", ""),
                                   (ES + " Falta su permiso.", "no", ""), (ES, "wait", "Entrega prohibida."),
                                   (JA + "\n承認をお願いします。", "wait", "")]:
            with self.subTest(text=text):
                self.verify(self.simulate(text, value, short), 1)
        for edit in (lambda d: d.update(text=AR), lambda d: d.pop("needs_owner", None),
                     lambda d: d.update(needs_owner=True), lambda d: d.update(cut=True),
                     lambda d: d.update(needs_owner={"value": "wait", "digest": "bad"}),
                     lambda d: d.update(turns=2), lambda d: d.pop("recap_empty", None),
                     lambda d: d.pop("is_error", None), lambda d: d.update(turns=True)):
            self.verify(self.simulate(mutate=edit), 1)

    def test_receipt_must_be_confirmed_and_current_at_the_query_boundary(self):
        w = self.simulate()
        w.hold.event = dict(type="session.waiting")
        self.verify(w, 1)
        w = self.simulate()
        self.ev("core.started", **self.flags)
        self.verify(w, 1, lambda _: w.feed(self.events[-1], self.events[-1]["ts"]))

    def test_false_wait_for_a_polite_request_without_punctuation(self):
        for text in (ru("{Wait_worker}. {Owner_decision_needed}, {incomplete_sum}."),
                     ru("{Assigned_review}, {wait_calculation}. {Please}, {confirm_due}."),
                     "El revisor está comprobando las filas. Necesito que elijas la revisión correcta para el informe final."):
            with self.subTest(text=text):
                self.verify(self.simulate(text, "wait", ""), 1)

    def test_new_journal_number_cannot_repeat_a_consumed_native_result(self):
        w = self.simulate()
        self.verify(w, 0)
        ev = self.events[-1]
        w.feed(dict(ev, seq=ev["seq"]+1), ev["ts"])
        w.owner_needed(ev["ts"] + 2)
        self.assertEqual(self.checks, [])

    def test_state_changes_at_check_time_keep_owner_check(self):
        for change in (lambda s: s.pop("waiting"), lambda s: s["waiting"].update(stale=True),
                       lambda s: s.update(background=["run"]), lambda s: s.update(recap_thread="late"),
                       lambda s: s.update(session_id="other"), lambda s: s.update(input_turn="other"),
                       lambda s: s.update(turn_seq=11), lambda s: s.update(turn_marker="m404"),
                       lambda s: s["waiting"].update(via=909)):
            self.verify(self.simulate(), 1, lambda st: change(st["sessions"]["desk"]))
        for change in (lambda st: st["delegations"][self.did].update(attempt_seq=300),
                       lambda st: st["sessions"]["job"].update(session_id="other"),
                       lambda st: st["delegations"][self.did].update(state="replied"),
                       lambda st: st["delegations"][self.did].update(timed_out=True),
                       lambda st: st.update(pair_guard_seq=st["seq"]),
                       lambda st: st["runs"].update(second={"by": "desk", "state": "ready"})):
            self.verify(self.simulate(), 1, change)

    def test_wait_removed_during_refresh_and_no_second_result_afterwards(self):
        w = self.simulate(queued=True)
        self.ev("session.waiting", "desk", clear=True, **by("desk"))
        self.verify(w, 1, lambda _: w.feed(self.events[-1], self.events[-1]["ts"]))

    def test_first_assignment_in_transit_is_not_a_read(self):
        w = self.simulate(queued=True)
        start_at = len(self.events)
        mid = self.assign()
        self.confirm(mid)
        self.verify(w, 0, lambda _: [w.feed(e, e["ts"]) for e in self.events[start_at:]])
        self.assertFalse(w.state["messages"][mid].get("read_seq"))

    def test_incoming_mail_and_replaced_owner_cannot_validate_a_receipt(self):
        for change in (lambda s: s["messages"][self.head].update(from_owner=False),
                       lambda s: s["messages"][self.head].update(state="failed"),
                       lambda s: s["messages"].update(m909=dict(session="desk", state="queued", id="m909")),
                       lambda s: s["messages"].update(m909=dict(session="desk", state="typing", id="m909")),
                       lambda s: s["delegations"][self.did].update(message="m500")):
            with self.subTest(change=change):
                self.verify(self.simulate(), 1, change)

    def test_still_the_first_assignment_if_read_between_receipt_and_refresh(self):
        self.open()
        self.send_input()
        self.read_input()
        self.launch()
        mid = self.assign()
        self.confirm(mid)
        for k, n, data in self.close(json.dumps(self.packet("", "", "wait"))):
            if k == "turn.result":
                data = modelrecap.admitted(self.st, n, data)
                self.assertTrue(data["pair_receipt"])
            self.ev(k, n, src="host", **data)
        w = self.observe(False)
        self.ev("turn.started", "job", marker=mid)
        self.verify(w, 0, lambda _: w.feed(self.events[-1], self.events[-1]["ts"]))

    def test_changed_recipient_cannot_receive_a_receipt_as_an_answer(self):
        def redirect(st):
            st["sessions"]["desk"].update(also_tasks=[self.did], turn_marker="m500")
        w = self.simulate(change=redirect)
        self.assertFalse(self.events[-1]["data"]["pair_receipt"])
        self.assertEqual(self.st["delegations"][self.did]["state"], "working")
        self.assertFalse(self.sent("job") or self.sent())
        self.verify(w, 1)
