"""The main answer carries its own selections. No CLI, browser, API or host process."""
import queue
import threading
import unittest

import tests  # noqa: F401
from core import journal
from hosts import streamjson
from tests.test_codex_items import bare_host
from tests.fakes.lang import report_ru as ru


TITLE = "点検結果をまとめました。公開はまだ保留です。"
CHECK = "A01 は再試行で成功、B02 は失敗、C03 PASS。"
LIMITS = "STOP-17 は継続。公開は禁止、別のコピーは未確認。"
DETAIL = "詳細は記録にあります。" * 12
BODY = f"{TITLE}\n\n- **{CHECK}**\n- {DETAIL}\n- **{LIMITS}**"


def wire(resume=False, **kw):
    """Use the host's developer instructions, request writer and parser, with a buffer instead of an app-server."""
    h, p, _ = bare_host()
    p.model = 'sample'
    h.command = lambda *a, **k: ["--append-system-prompt", k.get("gist", streamjson.GIST)]
    h._remember = lambda *a: None
    h.alive = lambda name: True
    h.lock, h.inbox, h.clock = threading.Lock(), queue.Queue(), lambda: 10
    p.session_id, p.resume, p.effort = "s-desk", resume, "medium"
    p.write = (calls := []).append
    h.procs = {"desk": p}
    text = h.instructions("desk", p.session_id, None, **kw)
    p.start_params = dict(developerInstructions=text, config={"model_reasoning_effort": p.effort})
    opts = dict(threadId="root", excludeTurns=True) if resume else {}
    p.call("thread/resume" if resume else "thread/start", {**p.start_params, **opts})
    p.thread = "root"
    p.backlog.append([{"type": "text", "text": "[hub:m9 from user] Review."}])
    h._flush(p)
    return h, p, calls


def event(host, method, **params):
    params.setdefault("threadId", "root")
    if method.startswith("item/"):
        params.setdefault("turnId", "T")
    return host._line("desk", {"method": method, "params": params})


def opened(**kw):
    h, p, calls = wire(**kw)
    event(h, "turn/started", turn={"id": "T"})
    item = {"type": "userMessage", "id": "u", "content": calls[-1]["params"]["input"]}
    event(h, "item/started", item=item)
    return h, p, calls


def answer(body=BODY, **kw):
    return {"type": "agentMessage", "phase": "final_answer", "text": body, "id": "a", **kw}


def complete(host, items=None, status="completed", **kw):
    facts = event(host, "turn/completed", turn=dict(id="T", status=status, items=items or [], **kw))
    return next(d for k, n, d in facts if k == "turn.result")


class Protocol(unittest.TestCase):
    def test_instruction_and_single_native_final_survive_resume_and_delta(self):
        for resume in (True, False):
            with self.subTest(resume=resume):
                h, p, calls = opened(resume=resume)
                self.assertIn("- **", calls[0]["params"]["developerInstructions"])
                self.assertEqual(len(calls), 2)
                self.assertEqual(calls[-1]["params"], dict(threadId="root", model="sample", effort="medium",
                                 input=[dict(type="text", text="[hub:m9 from user] Review.")]))
                self.assertFalse(event(h, "item/agentMessage/delta", itemId="a", delta=BODY))
                event(h, "item/completed", item=answer("Progress", phase="commentary", id="p"))
                self.assertEqual(event(h, "item/completed", item=answer()), [("session.said", "desk", {"text": BODY})])
                data = complete(h, [answer()] if resume else [])
                self.assertEqual(data["text"], BODY)
                brief = data.get("model_recap", {})
                self.assertEqual(brief.get("rows"), [0, 2, 4])
                self.assertNotIn(TITLE, str(brief))
                self.assertFalse(event(h, "turn/completed", turn={"id": "T", "status": "completed"}))
                self.assertEqual(len(calls), 2)
                p.backlog.append([dict(type="text", text="Next.")])
                h._flush(p)
                self.assertNotIn(TITLE, str(calls[-1]))
                self.assertNotIn("model_recap", str(calls[-1]))

    def test_full_completion_without_stream_keeps_original(self):
        h, _, _ = opened()
        data = complete(h, [answer()])
        self.assertEqual(data["text"], BODY)
        self.assertIn("model_recap", data)

    def test_summary_is_not_a_full_result_or_a_replacement_for_it(self):
        for view in ("summary", "notLoaded", "unknown"):
            with self.subTest(view=view):
                h, _, _ = opened()
                data = complete(h, [answer()], itemsView=view)
                self.assertNotIn("model_recap", data)
                self.assertEqual(data["text"], "")

    def test_summary_can_only_corroborate_a_complete_native_final(self):
        for case in ("match", "no_stream", "id", "different", "extra", "null", "other", "empty", "error"):
            with self.subTest(case=case):
                h, _, _ = opened()
                if case != "no_stream":
                    event(h, "item/completed", item=answer())
                item = answer()
                if case == "different":
                    item["text"] += " "
                if case == "id":
                    item["id"] = "other"
                if case == "null":
                    item["phase"] = None
                if case == "other":
                    item["phase"] = "partial_answer"
                rows = [] if case == "empty" else [item] * (2 if case == "extra" else 1)
                result = complete(h, rows, itemsView="summary", error={"message": "refused"} if case == "error" else None)
                self.assertEqual("model_recap" in result, case == "match")
                self.assertEqual(result["text"], "" if case == "no_stream" else BODY)

    def test_bad_item_id_does_not_break_the_turn_or_identify_a_selection(self):
        for key in (False, 1, [], {}):
            with self.subTest(key=key):
                h, _, _ = opened()
                event(h, "item/completed", item=answer(id=key))
                data = complete(h)
                self.assertEqual(data["text"], BODY)
                self.assertNotIn("model_recap", data)

    def test_example_visible_only_in_the_full_history_is_still_quoted_input(self):
        h, _, _ = opened()
        command = dict(type="commandExecution", id="x", aggregatedOutput=BODY, exitCode=0)
        data = complete(h, [command, answer()])
        self.assertEqual(data["text"], BODY)
        self.assertNotIn("model_recap", data)

    def test_unloaded_history_with_a_complete_root_item_uses_the_item(self):
        h, _, _ = opened()
        event(h, "item/completed", item=answer())
        self.assertIn("model_recap", complete(h, itemsView="notLoaded"))

    def test_examples_from_tools_or_a_steer_are_not_selected_on_echo(self):
        examples = [dict(type="commandExecution", id="x", aggregatedOutput=BODY, exitCode=0),
                    dict(type="userMessage", id="m", content=[dict(type="text", text=BODY)])]
        for item in examples:
            with self.subTest(kind=item["type"]):
                h, _, _ = opened()
                event(h, "item/started" if item["type"] == "userMessage" else "item/completed", item=item)
                event(h, "item/completed", item=answer())
                data = complete(h)
                self.assertEqual(data["text"], BODY)
                self.assertNotIn("model_recap", data)

    def test_repeated_complete_item_is_not_a_second_answer(self):
        h, _, _ = opened()
        self.assertTrue(event(h, "item/completed", item=answer()))
        self.assertFalse(event(h, "item/completed", item=answer()))
        self.assertEqual(complete(h)["text"], BODY)

    def test_partial_unsupported_and_inconsistent_items_cannot_certify_any_selection(self):
        for kind in ("missing", "commentary", "partial_answer", "different", "unknown", "failure",
                     "no_version", "other_turn", "cut", "phase", "questions"):
            with self.subTest(kind=kind):
                h, p, _ = opened()
                if kind == "no_version":
                    p.start_params = {}
                if kind == "partial_answer":
                    event(h, "item/completed", item=answer("Earlier.", phase=kind, id="a0"))
                if kind not in ("missing", "questions"):
                    it = answer(phase=None if kind == "phase" else "final_answer")
                    if kind in ("commentary", "unknown"):
                        it["phase"] = kind
                    if kind == "cut":
                        it["text"] += "x" * journal.TEXT_MAX
                    event(h, "item/completed", item=it, turnId="other" if kind == "other_turn" else "T")
                items = [answer("Other")] if kind == "different" else []
                if kind == "questions":
                    items = [answer(questions=[dict(title="Choose")])]
                data = complete(h, items, "failed" if kind == "failure" else "completed")
                self.assertNotIn("model_recap", data)

    def test_other_protocols_and_examples_are_preserved(self):
        for kw in (dict(liaison=True), dict(bus="desk"), dict(spec={"open": True})):
            self.assertNotIn("- **", wire(**kw)[2][0]["params"]["developerInstructions"])
        for kw in (dict(executor_of="desk"), dict(bus="desk", executor_of="desk")):
            self.assertIn("- **", wire(**kw)[2][0]["params"]["developerInstructions"])
        examples = ("{}", "HANDOFF-DONE", "OK", "1 + 1", f"~~~\n{BODY}\n~~~", f"Example:\n\n{BODY}",
                    f"> {BODY}", f"{TITLE}\n\n```\n{BODY}\n```", BODY + "\n- **Extra**",
                    BODY.replace(LIMITS, ""), BODY.replace(CHECK, "x@domain.invalid"), BODY.replace(LIMITS, "x\u202e"),
                    BODY.replace(CHECK, "y" * 590), BODY.replace("- **", "> - **"), BODY + "\n\nCorrection.",
                    BODY.replace(CHECK + "**", CHECK + "**\n  unless instructed otherwise."),
                    BODY.replace("- **" + CHECK, "Example follows.\n- **" + CHECK))
        for raw in examples:
            with self.subTest(raw=raw[:40]):
                h, _, _ = opened()
                event(h, "item/completed", item=answer(raw))
                data = complete(h)
                self.assertEqual(data["text"], raw)
                self.assertNotIn("model_recap", data)

    def test_long_unsegmented_text_and_mixed_languages_are_independent_of_vocabulary(self):
        for language in ("ไทย", "漢字", "한글", "عربي", "हिन्दी"):
            with self.subTest(language=language):
                h, _, _ = opened()
                text = BODY.replace(CHECK, language * 25)
                event(h, "item/completed", item=answer(text))
                self.assertIn("model_recap", complete(h))

    def test_only_a_complete_native_one_line_answer_can_offer_a_whole_quote(self):
        text = ru("{Merge_denied}.")
        for phase in ("partial_answer", None, "commentary", "final_answer"):
            h, _, _ = opened()
            event(h, "item/completed", item=answer(text, phase=phase))
            result = complete(h)
            self.assertEqual(result["text"], text)
            self.assertEqual("model_recap" in result, phase == "final_answer")
        h, _, _ = opened()
        event(h, "item/completed", item=dict(type="commandExecution", id="tool", aggregatedOutput=text))
        event(h, "item/completed", item=answer(text))
        self.assertNotIn("model_recap", complete(h))

    def test_explicit_handoff_frames_are_not_whole_answer_quotes(self):
        for mark in ("HANDOFF-DONE", "HANDOFF-REQUEST"):
            with self.subTest(mark=mark):
                h, _, _ = opened()
                body = f"{mark}\nReport remains on hold."
                event(h, "item/completed", item=answer(body))
                data = complete(h)
                self.assertEqual(data["text"], body)
                self.assertNotIn("model_recap", data)
