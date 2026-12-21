"""A second presentation in the same terminal Codex response. All RPCs stay in memory."""
import json
import queue
import threading
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: F401
from core import daemon, modelrecap, pairguard, reducer
from core.daemon import Hub
from hosts import codex, codex_items, codex_pair, streamjson
from modules.telegram.bot import Bot
from modules.watch import watch
from tests import test_coord_guard as guard, test_task_mail as mail
from tests.test_core_notices import OWNER
from tests.test_codex_items import bare_host
from tests.test_model_recap import BODY, answer, event
from tests.fakes.lang import report_ru as ru


FULL = ru("{Export_done}.\n\n"
          "{Two_checks_of_three}.\n"
          "B02 {ended_with_error}. {Release_forbidden}.")
SHORT = ru("{Release_blocked_by} B02, {passed} 2/3 {checks}.")


def start(mode="pair", resume=False, role=None, text="[hub:m9 from user] Review.", sid="s-desk"):
    h, p, _ = bare_host()
    p.model = "sample"
    h.model_recap = mode
    h.command = lambda *a, **k: ["--append-system-prompt", k.get("gist", streamjson.GIST)]
    h._remember = lambda *a: None
    h.alive = lambda name: True
    h.lock, h.inbox, h.clock = threading.Lock(), queue.Queue(), lambda: 10
    p.host, p.session_id, p.resume, p.effort = h, sid, resume, "medium"
    p.write = (calls := []).append
    h.procs = {"desk": p}
    intro = h.instructions("desk", p.session_id, None, **(role or {}))
    p.start_params = dict(developerInstructions=intro, config={"model_reasoning_effort": p.effort}, ephemeral=True)
    opts = dict(threadId="root", excludeTurns=True) if resume else {}
    p.call("thread/resume" if resume else "thread/start", {**p.start_params, **opts})
    p.thread = "root"
    p.backlog.append([{"type": "text", "text": text}])
    h._flush(p)
    return h, p, calls


def incoming(h, calls, turn="T"):
    event(h, "turn/started", turn={"id": turn})
    item = dict(type="userMessage", id="u", content=calls[-1]["params"]["input"])
    return event(h, "item/started", turnId=turn, item=item)


def first(calls):
    schema = calls[-1]["params"].get("outputSchema") or {}
    return next(iter(schema.get("properties", {})), "full_simulation")


def pair(calls, full=FULL, short=SHORT):
    return json.dumps({first(calls): full, "summary": short}, ensure_ascii=False)


def finish(h, items=None, turn="T", status="completed"):
    return event(h, "turn/completed", turn=dict(id=turn, status=status, items=items or []))


def result(facts):
    return next(d for k, n, d in facts if k == "turn.result")


class Startup(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(mock.patch.object(codex.codex_rules, "prepare_home"))
        self.enterContext(mock.patch.object(codex, "_found_codex", return_value=[]))
        self.enterContext(mock.patch.object(daemon, "claude_command", return_value=["claude"]))
        self.enterContext(mock.patch.object(codex.subprocess, "Popen", side_effect=AssertionError("unexpected process")))

    def test_codex_only_factory_binds_the_pair_to_the_core_and_the_session(self):
        cfg = {"coordination_efficiency": True, "engines": {"default": "codex", "allowed": ["codex"]}, "codex": {"model": "fixture", "effort": "high"}}
        with mock.patch.object(daemon.catalog, "config_or_last", return_value=cfg):
            host = daemon.make_host(self.root)
        self.assertIsInstance(host, codex.CodexHost)
        self.assertEqual((host.default_model, host.default_effort), ("fixture", "high"))
        flags = Hub.started_data(SimpleNamespace(host=host, config=cfg, app_release=lambda: None))
        self.assertEqual(flags["model_recap"], 3)
        for key in ("pair_guard", "pair_literals", "pair_progress", "pair_ready", "coord_once", "service_facts", "task_flow"):
            self.assertEqual(flags[key], 1)
        state = reducer.replay([dict(type="core.started", data=flags, seq=1, ts=1, src="core", entity=None)])
        self.assertTrue(pairguard.active(state))
        host.hub_settings = lambda: cfg
        for resume in (False, True):
            text = host.instructions("desk", "sid", None, resume=resume, lang="ru")
            self.assertEqual(text.count(codex_pair.GIST), 1)
            self.assertNotIn(codex_items.GIST, text)
            self.assertIn("--hand-in branch", text)
            self.assertIn("--use d12.tests,d12.result", text)
            self.assertIn("--success SEQ` only after independent review", text)
            worker = host.instructions("job", "child", None, resume=resume, lang="ru", executor_of="desk")
            self.assertNotIn("--hand-in branch", worker)

    def test_default_factory_keeps_the_public_prompt_on_start_and_resume(self):
        cfg = {"engines": {"default": "codex", "allowed": ["codex"]}}
        with mock.patch.object(daemon.catalog, "config_or_last", return_value=cfg):
            host = daemon.make_host(self.root)
        flags = Hub.started_data(SimpleNamespace(host=host, config=cfg, app_release=lambda: None))
        self.assertNotIn("model_recap", flags)
        host.hub_settings = lambda: cfg
        for resume in (False, True):
            text = host.instructions("desk", "sid", None, resume=resume, lang="ru")
            self.assertIn(streamjson.HELPERS, text)
            self.assertNotIn("--hand-in branch", text)
            self.assertIn(streamjson.GIST, text)
            self.assertNotIn(codex_pair.GIST, text)

    def test_mixed_factory_keeps_both_engines_on_their_existing_protocol(self):
        cfg = {"coordination_efficiency": True, "engines": {"default": "claude", "allowed": ["claude", "codex"]}}
        with mock.patch.object(daemon.catalog, "config_or_last", return_value=cfg), \
                mock.patch.dict("os.environ", {"HUB_HOST": "stream"}):
            host = daemon.make_host(self.root)
            self.assertIsInstance(host, codex.MuxHost)
            self.assertFalse(host.codex_ready())
            self.assertIs(type(host.stream), streamjson.StreamHost)
            self.assertEqual(modelrecap.version(host.codex), {"model_recap": 2})
            self.assertEqual(modelrecap.features(host), {"model_recap": 2})


class Transport(unittest.TestCase):
    def test_explicit_parameter_is_instance_local_and_rejects_misspelled_modes(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(codex.codex_rules, "prepare_home"):
            paired = codex.CodexHost(root, codex=(), model_recap="pair")
            normal = codex.CodexHost(root, codex=())
            self.assertEqual(modelrecap.version(paired), {"model_recap": 3})
            self.assertEqual(modelrecap.version(normal), {"model_recap": 2})
            self.assertNotEqual(paired.model_recap, normal.model_recap)
            with self.assertRaises(ValueError):
                codex.CodexHost(root, codex=(), model_recap="wrong")

    def test_foreign_or_missing_turn_never_authorises_or_displays_the_control_object(self):
        for tid in (None, "other"):
            h, _, calls = start()
            incoming(h, calls)
            raw = pair(calls)
            out = event(h, "item/completed", turnId=tid, item=answer(raw))
            data = result(finish(h))
            self.assertNotIn(first(calls), str(out) + str(data))
            self.assertNotIn("model_recap", data)

    def test_unrelated_tool_mention_of_the_key_cannot_expose_an_actual_envelope(self):
        h, _, calls = start()
        incoming(h, calls)
        event(h, "item/completed", item=dict(id="tool", type="commandExecution", aggregatedOutput=first(calls)))
        event(h, "item/completed", item=answer(pair(calls)))
        data = result(finish(h))
        self.assertEqual(data["text"], FULL)
        self.assertNotIn("model_recap", data)

    def test_actual_key_is_cancelled_on_a_refused_or_unwritten_turn(self):
        h, p, calls = start()
        rid = calls[-1]["id"]
        raw = pair(calls)
        p.held.add("test")
        h._line("desk", {"id": rid, "error": {"message": "refused"}})
        incoming(h, calls)
        event(h, "item/completed", item=answer(raw))
        self.assertNotIn("model_recap", result(finish(h)))
        h, p, calls = start()
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls)))
        finish(h)
        p.write = mock.Mock(side_effect=OSError("closed"))
        with self.assertRaises(OSError):
            p.call("turn/start", {"threadId": "root", "input": [{"type": "text", "text": "Test."}]})
        self.assertIsNone(getattr(p, "pair_next", None))

    def test_conflicting_turn_start_reply_rejects_pair_and_binds_the_right_thread(self):
        h, p, calls = start()
        h._line("desk", {"id": calls[-1]["id"], "result": {"turn": {"id": "T0"}}})
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls)))
        self.assertNotIn("model_recap", result(finish(h)))

    def test_schema_not_used_after_copy_or_compaction_as_a_replacement_for_current_input(self):
        h, p, calls = start()
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls)))
        finish(h)
        event(h, "turn/started", turn={"id": "compact"})
        self.assertNotIn("model_recap", result(finish(h, turn="compact")))
        p.backlog.append([dict(type="text", text="[hub:m22 from user] Review again.")])
        h._flush(p)
        incoming(h, calls, turn="fresh")
        event(h, "item/completed", turnId="fresh", item=answer(pair(calls)))
        self.assertIn("model_recap", result(finish(h, turn="fresh")))

    def test_broken_full_item_does_not_consume_a_prior_complete_answer(self):
        h, _, calls = start()
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls)))
        facts = finish(h, [answer(pair(calls)[:35])])
        self.assertEqual(result(facts)["text"], FULL)
        self.assertNotIn("model_recap", result(facts))

    def test_real_cli_summary_corroborates_only_the_same_complete_root_message(self):
        for phase in ("final_answer", None, "absent", "", "unexpected", "commentary", "partial_answer"):
            for case in ("match", "no_stream", "altered", "other", "extra", "truncated", "refused"):
                with self.subTest(phase=phase, case=case):
                    h, p, calls = start()
                    incoming(h, calls)
                    msg = answer(pair(calls), phase=phase)
                    if phase == "absent":
                        msg.pop("phase")
                    if case != "no_stream":
                        event(h, "item/completed", item=msg)
                    items = [dict(msg)]
                    if case == "altered":
                        items[0]["text"] += " "
                    if case == "other":
                        items[0]["id"] = "other"
                    if case == "extra":
                        items *= 2
                    if case == "truncated":
                        items[0]["text"] = items[0]["text"][:24]
                    turn = dict(id="T", itemsView="summary", status="completed", items=items)
                    if case == "refused":
                        turn["error"] = {"message": "refused"}
                    data = result(event(h, "turn/completed", turn=turn))
                    self.assertEqual("model_recap" in data, case == "match" and phase in ("final_answer", None, "absent"))
                    if case == "no_stream" or phase == "commentary":
                        self.assertTrue(data["is_error"])
                        self.assertEqual(data["text"], pairguard.INCOMPLETE)
                    else:
                        self.assertEqual(data["text"], FULL)
                    if case != "no_stream":
                        self.assertEqual(p.texts[-1], (msg.get("phase"), FULL))

    def test_conflicting_second_full_item_with_same_id_does_not_duplicate_the_answer(self):
        h, _, calls = start()
        incoming(h, calls)
        event(h, "item/completed", item=answer(pair(calls)))
        event(h, "item/completed", item=answer(pair(calls, full="Changed.")))
        data = result(finish(h))
        self.assertNotIn("model_recap", data)
        self.assertEqual(data["text"], FULL)

    def test_order_and_truncation_cannot_leak_the_machine_envelope(self):
        for case in ("order", "incomplete", "broken"):
            with self.subTest(case=case):
                h, _, calls = start()
                incoming(h, calls)
                raw = json.dumps({"summary": SHORT, first(calls): FULL}, ensure_ascii=False)
                if case != "order":
                    raw = pair(calls)[:38] if case == "incomplete" else json.dumps({first(calls): None, "summary": SHORT})
                out = event(h, "item/completed", item=answer(raw))
                data = result(finish(h))
                self.assertNotIn(first(calls), str(out) + str(data))
                self.assertNotIn(SHORT, str(out) + str(data))
                self.assertNotIn("model_recap", data)
                if case == "order":
                    self.assertEqual(data["text"], FULL)
                else:
                    self.assertTrue(data["is_error"])

    def test_next_turn_is_bound_to_its_own_key_and_the_raw_example_stays_data(self):
        h, p, calls = start()
        incoming(h, calls)
        raw = pair(calls)
        event(h, "item/completed", item=answer(raw))
        finish(h)
        p.backlog.append([dict(type="text", text="[hub:m22 from user] Review again.")])
        h._flush(p)
        incoming(h, calls, turn="T2")
        self.assertNotEqual(first(calls), first(calls[:2]))
        event(h, "item/completed", turnId="T2", item=answer(raw))
        data = result(finish(h, turn="T2"))
        self.assertNotIn("model_recap", data)
        self.assertEqual(data["text"], FULL)

    def test_user_echo_with_the_real_key_is_never_an_authorised_pair(self):
        h, _, calls = start()
        incoming(h, calls)
        raw = pair(calls)
        item = dict(type="userMessage", id="u2", content=[dict(type="text", text=raw)])
        event(h, "item/started", item=item)
        event(h, "item/completed", item=answer(raw))
        data = result(finish(h))
        self.assertNotIn("model_recap", data)
        self.assertEqual(data["text"], raw)

    def test_instruction_and_single_schema_apply_on_the_actual_writable_path(self):
        for role in ({}, dict(executor_of="desk"), dict(executor_of="desk", bus="desk")):
            for resume in (False, True):
                with self.subTest(role=role, resume=resume):
                    h, p, calls = start(role=role, resume=resume)
                    self.assertNotIn(codex_items.GIST, calls[0]["params"]["developerInstructions"])
                    self.assertIn("summary", calls[0]["params"]["developerInstructions"])
                    flags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None))
                    self.assertEqual(flags["model_recap"], 3)
                    params = calls[1]["params"]
                    self.assertEqual((params["model"], params["effort"]), ("sample", "medium"))
                    schema = params["outputSchema"]
                    self.assertTrue(first(calls).startswith("must_"))
                    self.assertEqual(schema["required"], [first(calls), "summary"])
                    self.assertFalse(schema["additionalProperties"])
                    self.assertEqual(len(schema["properties"]), 2)
                    incoming(h, calls)
                    p.backlog.append([dict(type="text", text="updated")])
                    h._flush(p)
                    self.assertEqual(calls[-1]["method"], "turn/steer")
                    self.assertNotIn("outputSchema", calls[-1]["params"])

    def test_selection_and_service_protocols_remain_unchanged(self):
        for opts in (dict(mode="selection"), dict(role=dict(liaison=True)),
                     dict(role=dict(spec=dict(open=True))), dict(text="/command"), dict(text="HANDOFF-REQUEST")):
            _, _, calls = start(**opts)
            self.assertNotIn("outputSchema", calls[-1]["params"])
        h, p, calls = start("selection")
        self.assertIn(codex_items.GIST, calls[0]["params"]["developerInstructions"])
        incoming(h, calls)
        event(h, "item/completed", item=answer(BODY))
        self.assertEqual(result(finish(h))["model_recap"]["v"], 2)

    def test_single_complete_result_and_commentary_are_distinct(self):
        for full in (FULL, '{"summary":"literal","full":"user data"}', 'print("x")\n# comment\n', "一行", "  exact  "):
            with self.subTest(full=full):
                h, _, calls = start()
                started, = incoming(h, calls)
                self.assertEqual(started[2].get("recap_thread"), "root")
                raw = pair(calls, full)
                self.assertFalse(event(h, "item/agentMessage/delta", itemId="a", delta=raw[:12]))
                self.assertFalse(event(h, "item/agentMessage/delta", itemId="a", delta=raw[12:]))
                progress, = event(h, "item/completed", item=answer("Progress.", phase="commentary", id="p"))
                self.assertEqual(progress[2]["text"], "Progress.")
                said, = event(h, "item/completed", item=answer(raw))
                self.assertEqual(said, ("session.said", "desk", {"text": full}))
                self.assertFalse(event(h, "item/completed", item=answer(raw)))
                data = result(finish(h, [answer(raw)]))
                self.assertEqual(data["text"], full)
                self.assertEqual(data["model_recap"]["summary"], SHORT)
                self.assertEqual(len(calls), 2)
                self.assertFalse(finish(h))

    def test_full_event_only_and_malformed_summary_preserve_the_complete_answer(self):
        for issue in ("valid", "cut", "over", "not_string", "extra", "duplicate", "unsafe", "empty", "same"):
            with self.subTest(issue=issue):
                h, _, calls = start()
                incoming(h, calls)
                raw = pair(calls)
                if issue == "cut":
                    raw = raw[:-5]
                if issue == "over":
                    raw = pair(calls, short="x" * 481)
                if issue == "not_string":
                    raw = pair(calls, short=["bad"])
                if issue == "extra":
                    raw = raw[:-1] + ', "unexpected":true}'
                if issue == "duplicate":
                    raw = raw[:-1] + ', "summary":"other"}'
                if issue == "unsafe":
                    raw = pair(calls, short="Write to sample@example.invalid.")
                if issue == "empty":
                    raw = pair(calls, short="")
                if issue == "same":
                    raw = pair(calls, short=FULL)
                facts = finish(h, [answer(raw)])
                self.assertEqual(facts[0][2]["text"], FULL)
                self.assertEqual(result(facts)["text"], FULL)
                self.assertEqual("model_recap" in result(facts), issue == "valid")

    def test_examples_are_not_envelopes(self):
        for raw in (BODY, '{"full_example":"hello","summary":"example"}',
                    '{"full":"hello","summary":"example"}', 'Example\n{"full":"x","summary":"y"}'):
            h, _, calls = start()
            incoming(h, calls)
            event(h, "item/completed", item=answer(raw))
            data = result(finish(h))
            self.assertEqual(data["text"], raw)
            self.assertNotIn("model_recap", data)

    def test_stale_interrupted_and_inconsistent_streams_never_supply_a_recap(self):
        for kind in ("different", "failed", "partial", "interrupted", "different_summary"):
            with self.subTest(kind=kind):
                h, _, calls = start()
                incoming(h, calls)
                raw = pair(calls)
                if kind == "partial":
                    event(h, "item/completed", item=answer("Earlier.", phase="partial_answer", id="p"))
                event(h, "item/completed", item=answer(raw))
                items = [answer(pair(calls, "Changed."))] if kind == "different" else []
                if kind == "different_summary":
                    items = [answer(pair(calls, short="Contradiction."))]
                data = result(finish(h, items, status=kind if kind in ("failed", "interrupted") else "completed"))
                self.assertIn(FULL, data["text"])
                self.assertNotIn(SHORT, data["text"])
                self.assertNotIn("model_recap", data)

    def test_late_packet_from_replaced_process_never_prints_the_pair(self):
        h, p, calls = start()
        incoming(h, calls)
        raw = pair(calls)
        h.procs["desk"] = bare_host()[1]
        packet = codex._Packet(p, dict(method="turn/completed", params=dict(threadId="root",
                               turn=dict(id="T", status="completed", items=[answer(raw)]))))
        late, = h._line("desk", packet)
        self.assertEqual(late, ("core.late_result", "desk", dict(codex_turn="T", text=FULL)))


class RequiredReply(unittest.TestCase):
    def test_control_packets_cannot_leak_through_a_foreign_key_or_provider_error(self):
        for case in ("nonce", "prefix", "error", "trailing", "summary", "echo"):
            with self.subTest(case=case):
                h, _, calls = start()
                incoming(h, calls)
                key = first(calls)
                invalid = {"prefix": "info_" + key[5:], "nonce": "must_" + "0"*16}.get(case, key)
                raw = json.dumps({invalid: "", "summary": SHORT}, ensure_ascii=False)
                if case == "summary":
                    raw = json.dumps({"summary": key}, ensure_ascii=False)
                if case == "trailing":
                    raw = json.dumps({"summary": SHORT, key: "\udc80"})
                if case in ("error", "echo"):
                    error = dict(message="Rejected " + raw)
                    if case == "echo":
                        event(h, "error", error=error)
                    turn = dict(id="T", status="failed", error=error if case == "error" else None)
                    facts = event(h, "turn/completed", turn=turn)
                else:
                    msg = answer(raw)
                    facts = event(h, "item/completed", item=msg) + finish(h, [msg])
                self.assertEqual([x[0] for x in facts], ["turn.stopped", "turn.result"])
                self.assertTrue(result(facts)["is_error"])
                self.assertEqual(result(facts)["text"], pairguard.INCOMPLETE)
                self.assertNotIn(invalid, str(facts))
                self.assertNotIn(SHORT, str(facts))

    def test_unphased_reply_not_overwritten_by_progress_or_raw_repeat(self):
        for phase in ("commentary", "final_answer"):
            with self.subTest(phase=phase):
                h, _, calls = start()
                incoming(h, calls)
                msg = answer(pair(calls), phase=None)
                said, = event(h, "item/completed", item=msg)
                self.assertEqual(said[2]["text"], FULL)
                self.assertFalse(event(h, "item/completed", item=answer("Other.", phase=phase, id="b")))
                data = result(finish(h, [msg]))
                self.assertEqual(data["text"], FULL)
                if phase != "commentary":
                    self.assertNotIn("model_recap", data)

    def test_ordinary_wait_after_a_report_requires_a_reply_even_after_tools_and_steer(self):
        for case in ("empty", "summary", "wait", "missing", "no_stream", "unloaded", "space", "summary_alone",
                     "no_key", "reordered", "wrong_type", "wrong_route", "blank_raw", "partial"):
            with self.subTest(case=case):
                h, _, calls = start(resume=True, text="[hub:m50 from session job] Report.")
                incoming(h, calls)
                key = first(calls)
                event(h, "item/completed", item=answer("Progress.", phase="commentary", id="p"))
                event(h, "item/started", item=dict(id="tool", type="dynamicToolCall", tool="read", arguments={}))
                event(h, "item/completed", item=dict(id="tool", type="dynamicToolCall", tool="read", success=True))
                h.type("desk", "[hub:m51 from user] Review.", message="m51")
                self.assertEqual(calls[-1]["method"], "turn/steer")
                self.assertNotIn("outputSchema", calls[-1]["params"])
                event(h, "item/started", item=dict(type="userMessage", id="v", content=calls[-1]["params"]["input"]))
                packet = {key: "", "summary": ""}
                changes = {"summary": {key: "", "summary": SHORT}, "wait": {**packet, "needs_owner": "wait"},
                           "space": {key: " \t", "summary": ""}, "summary_alone": {"summary": SHORT},
                           "no_key": {"summary": "", "needs_owner": "wait"},
                           "wrong_type": {key: None, "summary": SHORT}, "reordered": {"summary": SHORT, key: None},
                           "wrong_route": {"init_" + key[5:]: "", "summary": "", "needs_owner": "wait"}}
                raw = "" if case == "blank_raw" else json.dumps(changes.get(case, packet), ensure_ascii=False)
                msg = answer(raw)
                if case == "partial":
                    event(h, "item/completed", item=answer("Earlier.", phase="partial_answer", id="earlier"))
                items = [] if case in ("missing", "unloaded", "partial") else [msg]
                facts = event(h, "item/completed", item=msg) if items and case != "no_stream" else []
                view = "notLoaded" if case == "unloaded" else "summary"
                end = dict(id="T", status="completed", itemsView=view, items=items)
                facts += event(h, "turn/completed", turn=end)
                self.assertEqual([k for k, _, _ in facts], ["turn.stopped", "turn.result"])
                data = result(facts)
                self.assertTrue(data["is_error"])
                self.assertEqual(data["text"], pairguard.INCOMPLETE)
                self.assertFalse({"model_recap", "receipt_requested", "pair_fyi", "needs_owner", "recap_empty"} & data.keys())
                self.assertNotIn(key, str(facts))
                self.assertFalse(event(h, "turn/completed", turn=end))
                self.assertEqual(len(calls), 3)

    def test_successful_ordinary_result_is_preserved_once_when_an_insert_changes_the_recipient(self):
        for resume, text in ((False, '{"summary":"literal","needs_owner":"wait"}'), (True, "  print('保留')\r\n")):
            with self.subTest(resume=resume):
                h, _, calls = start(resume=resume)
                incoming(h, calls)
                key = first(calls)
                raw = pair(calls, text, "")
                h.type("desk", "[hub:m51 from user] Review.", message="m51")
                event(h, "item/started", item=dict(type="userMessage", id="v", content=calls[-1]["params"]["input"]))
                msg = answer(raw)
                said, = event(h, "item/completed", item=msg)
                self.assertFalse(event(h, "item/completed", item=msg))
                self.assertFalse(event(h, "item/completed", item=answer(json.dumps({key: "", "summary": SHORT}))))
                self.assertFalse(event(h, "item/completed", item=answer(json.dumps({key: "other", "summary": ""}), id="b")))
                data = result(finish(h, [msg]))
                self.assertEqual((said[2]["text"], data["text"]), (text, text))
                self.assertFalse(data["is_error"])
                self.assertFalse({"model_recap", "receipt_requested", "pair_fyi", "needs_owner"} & data.keys())
                self.assertEqual(len(calls), 3)


class Publishing(mail.Fixture):
    command = guard.GuardFixture.command

    def test_private_summary_never_appears_in_general_json_status(self):
        self.drive(worker=True)
        prior = self.st
        for st in (reducer.replay(self.events[:-1]), prior):
            self.st = st
            with self.subTest(seq=st["seq"]):
                out = self.command("desk", "status", "--json")
                self.assertNotIn(SHORT, json.dumps(json.loads(out), ensure_ascii=False))

    def test_stale_private_summary_is_not_reused_for_another_attempt_or_restarted_core(self):
        self.drive(worker=True)
        job = self.st["sessions"]["job"]
        record = job["recap_view"]
        job["recap_view"] = record[:-1] + ["Different details."]
        self.assertIsNone(modelrecap.preview(self.st, "job", (None, False)))
        job["recap_view"] = record
        self.ev("core.started", service_facts=1, model_recap=2)
        self.assertIsNone(modelrecap.preview(self.st, "job", (None, False)))

    def drive(self, worker=False, full=FULL, short=SHORT, mutate=None, mode=3):
        h, p, calls = start(role=dict(executor_of="desk") if worker else {}, sid="s-job" if worker else "s-desk")
        self.ev("core.started", **{**Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None)), "model_recap": mode})
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        if worker:
            self.ev("turn.started", "desk", marker=mid)
            self.launch()
            mid = self.assign()
            self.ev("turn.result", "desk", text="Waiting.")
            p.session_id = "s-job"
        name = "job" if worker else "desk"
        event(h, "turn/started", turn={"id": "T"})
        item = dict(type="userMessage", id="u", content=[dict(type="text", text=f"[hub:{mid} from user] Review.")])
        facts = event(h, "item/started", item=item)
        for i in ("1", "2"):
            tool = dict(type="dynamicToolCall", tool="bench_read", arguments={"n": i}, id=i, status="completed")
            facts += event(h, "item/started", item=tool)
            facts += event(h, "item/completed", item=tool)
        raw = pair(calls, full, short)
        facts += event(h, "item/completed", item=answer(raw))
        facts += finish(h)
        for kind, _, data in facts:
            if kind == "turn.result" and mutate:
                mutate(data)
            self.ev(kind, name, src="host", **data)
        self.assertEqual(self.events[-1]["data"]["text"], full)
        act, = [a for a in self.actions if a["do"] == "recap"]
        self.assertIn("prepared", act)
        self.delivery = [a for a in self.actions if a["do"] == "type"]
        self.assertNotIn(short, str(self.delivery))
        h.recap("desk", **{k: v for k, v in act.items() if k not in ("do", "session")})
        self.assertEqual(len(calls), 2)
        _, packet, _ = h.inbox.get_nowait()
        (fact,) = h._line("desk", packet)
        self.data = fact[2]
        self.assertTrue(reducer.current_recap(self.st, name, self.data, 2000))
        self.assertFalse(reducer.current_recap(self.st, name, dict(self.data, text="Different."), 2000))
        self.snapshot()
        self.ev("session.recap", name, src="host", **self.data)
        self.assertFalse(reducer.current_recap(self.st, name, self.data, 2000))
        self.assertEqual(self.st, reducer.replay(self.events))
        self.assertNotIn(short, Bot.doing(None, self.st["sessions"][name]))
        return self.st["sessions"][name]["away"]["text"]

    def test_owner_gets_the_model_text_without_statement_extraction_or_hidden_input(self):
        for summary in (SHORT, "한도는 18일입니다. 병합 금지.", "未承認。確認が必要です。", "لا يمكن النشر قبل المراجعة."):
            with self.subTest(summary=summary):
                self.setUp()
                with mock.patch("core.recapformat.fragments", side_effect=AssertionError):
                    self.assertEqual(self.drive(short=summary), summary)
                self.assertEqual(self.events[-2]["data"]["model_recap"]["v"], 3)
                self.assertNotIn(summary, str(self.st["sessions"]["desk"].get("gist")))

    def test_watch_gets_the_full_answer_once_and_not_the_summary(self):
        full = FULL + ru("\n"
                         "{Owner_choice_required}.")
        self.drive(full=full)
        calls = []
        watcher = watch.Watcher(self.dir, cfg={}, needs=lambda q: calls.append(q) or {"needs": False})
        watcher.started = True
        watcher.refresh = lambda now: None
        for ev in self.events:
            watcher.feed(ev, ev["ts"])
        watcher.owner_needed(self.events[-1]["ts"] + 2)
        self.assertEqual(len(calls), 1)
        self.assertIn(full, calls[0])
        self.assertNotIn(SHORT, calls[0])

    def test_no_mix_or_inferred_recap_on_bad_proof(self):
        for k, v in (("sid", "other"), ("thread", "other"), ("turn", "X"), ("v", 2),
                     ("extra", True), ("summary", "Changed."), ("digest", "bad")):
            self.setUp()
            text = self.drive(mutate=lambda d: d["model_recap"].update({k: v}))
            self.assertIn("hub show m", text)
        self.setUp()
        self.assertIn("hub show m", self.drive(mode=2))

    def test_only_the_owner_and_proven_setter_receive_the_private_summary(self):
        text = self.drive(worker=True)
        self.assertNotIn(SHORT, text)
        self.assertIn(SHORT, modelrecap.preview(self.st, "job", (None, False))[-1])
        self.assertIsNone(modelrecap.preview(self.st, "job", ("desk", False)))
        seq = self.events[-2]["seq"]
        report = f"m{seq}x1"
        self.assertTrue(self.msg(report)["text"].startswith(FULL))
        self.assertNotIn(SHORT, self.msg(report)["text"])
        self.ev("turn.started", "desk", marker=report)
        self.assertIn(SHORT, modelrecap.preview(self.st, "job", ("desk", False))[-1])
        for bad in (("other", False), ("desk", True), (None, True)):
            self.assertIsNone(modelrecap.preview(self.st, "job", bad))
        self.st["delegations"][self.did]["attempt_seq"] += 1
        self.assertIsNone(modelrecap.preview(self.st, "job", ("desk", False)))
