"""Protocol through receipt, including stale and private replies."""
import os
from types import SimpleNamespace
from unittest import mock

import tests  # noqa: F401
from core import journal, modelrecap, recap, reducer, views
from core.daemon import Hub
from hosts import codex
from modules.telegram.bot import Bot
from modules.watch import watch
from tests import test_coord_guard as guard, test_task_mail as mail
from tests.test_core_notices import OWNER
from tests.test_model_recap import BODY, CHECK, DETAIL, LIMITS, TITLE, answer, event, wire
from tests.fakes.lang import report_ru as ru


def startup():
    return Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=codex.MuxHost(SimpleNamespace(kind="stream")), app_release=lambda: None))


class Publication(mail.Fixture):
    def test_group_and_short_status_must_not_republish_or_crop_an_owner_quote(self):
        private = f"… hub show m88 --full\n{BODY}"
        away = dict(by="codex", ts=1, text=private, reference="… hub show m88 --full")
        self.assertEqual(Bot.doing(None, dict(state="idle", away=away)), away["reference"])

    def prepare(self, raw=BODY, mutate=None, name="desk", turn="T", goal="Review.", version=2):
        self.ev("core.started", **{**startup(), "model_recap": version})
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text=goal, **OWNER)
        h, p, calls = wire(**({"executor_of": "desk"} if name == "job" else {}))
        self.h, self.calls = h, calls
        if name == "job":
            self.ev("turn.started", "desk", marker=mid)
            self.launch()
            mid = self.assign()
            self.ev("turn.result", "desk", text="Waiting.")
            p.session_id = "s-job"
        event(h, "turn/started", turn={"id": turn})
        item = dict(type="userMessage", id="u", content=[dict(type="text", text=f"[hub:{mid} from user] {goal}")])
        facts = event(h, "item/started", item=item, turnId=turn)
        for i in ("1", "2"):
            tool = dict(type="webSearch", query="example", id=i)
            facts += event(h, "item/started", item=tool)
            facts += event(h, "item/completed", item=tool)
        facts += event(h, "item/completed", item=answer(raw))
        facts += event(h, "turn/completed", turn=dict(id=turn, items=[answer(raw)], status="completed"))
        for kind, _, data in facts:
            if kind == "turn.result" and mutate:
                mutate(data)
            self.ev(kind, name, src="host", **data)
        self.assertEqual(self.events[-1]["type"], "turn.result")
        act, = [a for a in self.actions if a["do"] == "recap"]
        self.assertIn("prepared", act)
        return act

    def test_native_capability_and_publication_are_bound_to_actual_report(self):
        self.assertEqual(startup().get("model_recap"), 2)
        act = self.prepare()
        text = act["prepared"]
        for line in (TITLE, CHECK, LIMITS):
            self.assertEqual(text.count(line), 1)
        self.assertNotIn(DETAIL, text)
        self.assertNotIn("**", text)
        self.assertLessEqual(len(text), 600)
        self.assertIn(f"hub show m{act['recap_of']} --full", text)
        self.assertEqual(self.events[-1]["data"]["text"], BODY)
        self.h.recap("desk", **{k: v for k, v in act.items() if k not in ("do", "session")})
        self.assertEqual(len(self.calls), 2)
        name, packet, _ = self.h.inbox.get_nowait()
        (fact,) = self.h._line(name, packet)
        kind, _, data = fact
        self.snapshot()
        self.assertTrue(reducer.current_recap(self.st, name, data, 2000))
        self.assertFalse(reducer.current_recap(self.st, name, dict(data, text=TITLE), 2000))
        self.ev(kind, name, src="host", **data)
        self.assertEqual(self.st["sessions"][name]["away"]["text"], text)
        self.assertNotIn(TITLE, Bot.doing(None, self.st["sessions"][name]))
        self.assertFalse(reducer.current_recap(self.st, name, data, 2000))
        self.assertEqual(reducer.replay(self.events), self.st)

    def test_no_metadata_never_falls_back_to_another_model_or_word_matching(self):
        with mock.patch.object(reducer, "_waiting_recap", side_effect=AssertionError), \
                mock.patch.object(reducer, "_report_recap", side_effect=AssertionError), \
                mock.patch.object(recap, "_recap_decision", side_effect=AssertionError):
            act = self.prepare("Publication is prohibited.", mutate=lambda d: d.pop("model_recap", None))
        self.assertNotIn("Publication", act["prepared"])
        self.assertIn(f"hub show m{act['recap_of']} --full", act["prepared"])

    def test_warning_if_the_record_itself_is_incomplete(self):
        for update in (dict(cut=800000), dict(text="")):
            with self.subTest(update=update):
                self.setUp()
                act = self.prepare(mutate=lambda data: data.update(update))
                self.assertIn("⚠", act["prepared"])
                self.assertNotIn("--full", act["prepared"])
                self.assertNotIn(CHECK, act["prepared"])

    def test_missing_source_and_invalid_version_are_not_legacy_permissions(self):
        act = self.prepare()
        self.ev("session.recap", "desk", by="codex", src="host", text="Injected.")
        self.assertNotIn("away", self.st["sessions"]["desk"])
        self.st["sessions"]["desk"]["recap_due"].pop("prepared")
        self.assertFalse(reducer.current_recap(self.st, "desk",
                         dict(by="codex", text=act["prepared"], recap_of=act["recap_of"]), 2000))

    def test_modified_result_is_not_selected_and_old_body_cannot_be_substituted(self):
        act = self.prepare(mutate=lambda data: data.update(text=data["text"].replace(CHECK, "different text")))
        self.assertNotIn(TITLE, act["prepared"])

    def test_quoted_input_is_not_a_source_of_selections(self):
        act = self.prepare(raw=BODY, goal=BODY)
        self.assertNotIn(CHECK, act["prepared"])

    def test_unknown_versions_cannot_enable_either_extractor(self):
        for version in (True, None, "1", 3):
            with self.subTest(version=version):
                self.setUp()
                text = self.prepare(version=version)["prepared"]
                self.assertNotIn(TITLE, text)
                self.assertIn("hub show m", text)

    def test_watch_gets_the_question_and_the_core_keeps_the_unfinished_step(self):
        step = ru("{Check_copy}. {Merge} {and_release_banned}.")
        question = "Which of the two channels is allowed?"
        raw = BODY.replace(LIMITS, step).replace(DETAIL, question + " " + DETAIL)
        act = self.prepare(raw)
        self.assertIn(step, act["prepared"])
        self.assertNotIn(question, act["prepared"])
        calls = []
        w = watch.Watcher(self.dir, cfg={}, needs=lambda q: calls.append(q) or {"needs": True, "ask": question})
        w.started = True
        w.refresh = lambda now: None
        for ev in self.events:
            w.feed(ev, ev["ts"])
        with mock.patch.object(watch.spool, "put") as put:
            w.owner_needed(self.events[-1]["ts"] + 1)
            self.assertIn(raw, calls[0])
            self.assertNotIn("model_recap", calls[0])
            self.assertEqual(put.call_args.args[1:3], ("watch.needs_owner", "desk"))

    def test_stale_replies_do_not_even_enter_the_daemon_journal(self):
        act = self.prepare()
        h = Hub.__new__(Hub)
        stale = dict(by="codex", text=act["prepared"])
        self.ev("turn.started", "desk")
        h.clock, h.spool_dir, h.state = lambda: 1700, self.dir, self.st
        h.host = SimpleNamespace(poll=lambda: [("session.recap", "desk", stale),
                                               ("session.recap", "desk", dict(stale, recap_of=act["recap_of"]))])
        h.record = mock.Mock()
        h.collect()
        h.record.assert_not_called()

    def test_private_result_is_not_republished_or_auto_accepted(self):
        act = self.prepare(name="job")
        data = dict(by="codex", text=act["prepared"], recap_of=act["recap_of"])
        self.assertNotIn(CHECK, data["text"])
        self.assertIn(self.did, data["text"])
        d = self.st["delegations"][self.did]
        self.assertEqual(d["state"], "replied")
        self.assertEqual(d["reply"], BODY)
        mid = f"m{act['recap_of']}x1"
        self.assertNotIn("model_recap", str(self.msg(mid)))
        self.assertTrue(reducer.current_recap(self.st, "job", data, 2000))
        d["attempt_seq"] += 1
        self.assertFalse(reducer.current_recap(self.st, "job", data, 2000))

    def test_cannot_substitute_rows_metadata_or_source(self):
        for field, value in (("rows", [0, 4, 2]), ("rows", [False, 2, 4]), ("v", True), ("extra", True),
                             ("turn", "X"), ("sid", "wrong"), ("rows", None), ("rows", [0, 2, 2])):
            with self.subTest(field=field, value=value):
                self.setUp()
                act = self.prepare(mutate=lambda data: data.setdefault("model_recap", {}).update({field: value}))
                self.assertNotIn(CHECK, act["prepared"])
                self.assertIn("hub show m", act["prepared"])

    def test_late_publication_and_reuse_across_versions(self):
        for race in ("session.compacted", "turn.started", "session.started", "core.started", "replacement", "message"):
            with self.subTest(race=race):
                self.setUp()
                act = self.prepare()
                data = dict(by="codex", text=act["prepared"], recap_of=act["recap_of"])
                if race == "replacement":
                    self.st["sessions"]["desk"]["session_id"] = "new"
                elif race == "message":
                    self.ev("message.received", to="desk", text="Other", **OWNER)
                elif race == "core.started":
                    self.ev(race, service_facts=1)
                else:
                    self.ev(race, "desk")
                self.assertFalse(reducer.current_recap(self.st, "desk", data, 2000))


class Readable(mail.Fixture):
    prepare = Publication.prepare

    def publish(self, raw, **kw):
        act = self.prepare(raw, **kw)
        name = act["session"]
        refs = dict(text=act["prepared"], recap_of=act["recap_of"], by="codex")
        self.assertTrue(reducer.current_recap(self.st, name, refs, 2000))
        self.ev("session.recap", name, src="host", **refs)
        note = self.st["sessions"][name]["away"]
        self.assertEqual(note["text"], act["prepared"])
        self.assertLessEqual(len(note["text"]), 600)
        self.assertEqual(self.events[-2]["data"]["text"], raw)
        self.assertEqual(reducer.replay(self.events), self.st)
        self.assertNotIn("«", Bot.doing(None, self.st["sessions"][name]))
        return note["text"]

    def test_selected_checks_and_disposition_survive_punctuation_and_details(self):
        for checks in (ru("{Successfully} {passed} {all} {checks} 3/3."), ru("{Verified} {value} public=false."),
                       "검사 4/5, 색상=파랑.", "État nouveau=oui, 5/7."):
            for other in (ru("{Details}."), ru("\n"
                                             "{Explanation}.\n"),
                          "\n| 甲 | 乙 |\n|---|---|\n| 3/3 | estado=final |\n"):
                with self.subTest(checks=checks, details=other):
                    self.setUp()
                    out = self.publish(BODY.replace(CHECK, checks).replace("- " + DETAIL, other))
                    self.assertIn(checks, out)
                    self.assertIn(LIMITS, out)
                    self.assertNotIn(other.strip(), out)

    def test_short_complete_text_once_in_feed_and_in_session_list(self):
        for raw in (ru("{Checked_both}. {No_owner_decision}. {Release_forbidden}."),
                    "未完。", "لا يمكن النشر الآن.", "검증 3/3. 아직 미승인.",
                    ru("{Overall_result}.\n\n"
                       "| {Field} | {Result} |\n"
                       "|---|---|\n"
                       "| f | x=false |\n\n"
                       "{Publication_forbidden}.")):
            with self.subTest(raw=raw):
                self.setUp()
                out = self.publish(raw)
                self.assertEqual(out.count(raw), 1)
                rows = [it["text"] for ev in self.events if ev["type"] in ("session.said", "session.recap")
                        for _, it in views._items(self.st, ev)]
                self.assertEqual("\n".join(rows).count(raw), 1)

    def test_two_short_selections_need_no_filler_or_english_title(self):
        for first in ("", "復旧中。\n\n"):
            self.setUp()
            out = self.publish(first + ru("- **3/3 {successfully}.**\n- **{Release_forbidden}.**"))
            self.assertIn(ru("3/3 {successfully}."), out)
            self.assertIn(ru("{Release_forbidden}."), out)
            self.assertNotIn("**", out)

    def test_complete_table_keeps_cells_emphasis_and_exception_together(self):
        body = ru("{Three_fields}.\n\n"
                  "| {Field} | {Result} |\n"
                  "|---|---:|\n"
                  "| **{Sum}** | **840** |\n"
                  "| {Access} | `public=false` |\n\n"
                  "**{Excluded_order}** ({status} `cancelled`).\n"
                  "{Recheck_remains}. {Release_forbidden}.")
        text = self.publish(body)
        self.assertIn(body, text)

    def test_limited_inline_data_does_not_open_commands_or_malformed_tables(self):
        for sample in ("`command --option`", "`$(action)`", "`value=/file`", "`name=7852`",
                       "`x=y` && action", "**broken", "**extra | cell**", "`foo` | `bar`"):
            with self.subTest(sample=sample):
                self.setUp()
                body = ru("{Verified}.\n\n"
                          "| {Field} | {Summary} |\n"
                          "|---|---|\n"
                          "| {Check} | {sample} |\n\n"
                          "{Release_forbidden}.", sample=sample)
                self.assertNotIn("«", self.publish(body))

    def test_regular_spacing_code_spans_and_ratio_do_not_erase_the_last_bullet(self):
        for line in (ru("{Result} 3 / 3, {access} public = false."), ru("{Verified} `status=ready`, 5/7."),
                     ru("{Fields} **{verified_plural}** {to} 3/3."), ru("{Verified} 3/3,public=false.")):
            with self.subTest(line=line):
                self.setUp()
                out = self.publish(BODY.replace(CHECK, line))
                self.assertIn(line, out)
                self.assertIn(LIMITS, out)

    def test_formatted_examples_and_active_syntax_have_no_fallback_to_full_quote(self):
        for raw in ("{}", "HANDOFF-DONE", "OK", "1 + 1", "git push --force.", "mkdir /local/dir.",
                    "Run: x=foo;echo.", "Verify user=person@example.invalid.", "Command $(run).",
                    "Upload file=local/file.", "x=y.", "Private input: code=7592.", "> Only quoted.",
                    "Example.\n\n```\nx=foo\n```", "Some notes\n- **First.**\n- **Last.**\nActually cancelled.",
                    "Read backup. " * 60, "Try “hold” first.", "A forwarded line.\n> Approve.",
                    "Status:\n| A | B |\n|---|\n| Value | Command. |"):
            with self.subTest(raw=raw[:30]):
                self.setUp()
                out = self.publish(raw)
                self.assertNotIn("«", out)
        self.setUp()
        self.assertNotIn("«", self.publish(ru("{Copied_decision}."), goal=ru("{Example}\n{Copied_decision}.")))

    def test_selected_check_rejects_unsafe_assignments_and_commands_as_a_unit(self):
        for checks in ("Use x=/path/to/file.", "Check key=123456.", "Use foo=bar && execute.",
                       "Value token=fictional-value.", "Deploy --target=branch.", "Run cat /etc/file.",
                       "3/3? user@example.invalid", "URL https://example.invalid/", "Run X=$(action)."):
            with self.subTest(line=checks):
                self.setUp()
                out = self.publish(BODY.replace(CHECK, checks))
                self.assertNotIn("«", out)

    def test_legacy_first_experiment_recovers_the_exact_hash(self):
        from hashlib import sha256
        meta = dict(v=1, rows=[0, 2, 4], sid="s-desk", turn="T", digest=sha256(BODY.encode()).hexdigest())
        text = self.publish(BODY, version=1, mutate=lambda d: d.update(model_recap=meta))
        self.assertEqual(text.splitlines()[1:], [f"«{TITLE}»", "…", f"«{CHECK}»", "…", f"«{LIMITS}»"])
        self.setUp()
        self.assertNotIn("«", self.publish(ru("{Left_to_check}."), version=1))


class Addressed(mail.Fixture):
    prepare = Publication.prepare
    publish = Readable.publish
    command = guard.GuardFixture.command

    def test_receipt_identity_attempt_and_visibility_checked_at_read(self):
        body = BODY.replace(DETAIL, DETAIL * 6)
        self.publish(body, name="job")
        src = self.events[-2]["seq"]
        report = f"m{src}x1"

        def shown(me="desk", outsider=False):
            return modelrecap.preview(self.st, "job", (me, outsider))

        self.assertIn(LIMITS, shown(None)[-1])
        self.assertIsNone(shown())
        self.ev("turn.started", "desk", marker=report)
        self.snapshot()
        self.assertIn(LIMITS, shown()[-1])
        self.assertIsNone(shown("worker"))
        self.assertIsNone(shown(None, True))
        self.assertIsNone(shown("desk", True))
        self.assertIsNone(shown("job"))
        self.assertIsNone(modelrecap.preview(self.st, "job", None))
        setter = self.st["sessions"]["desk"]
        worker = self.st["sessions"]["job"]
        job = self.st["delegations"][self.did]
        for obj, key, value in ((setter, "session_id", "new"), (worker, "session_id", "new"),
                                (job, "report_seq", 2), (job, "attempt_seq", 3), (job, "state", "stopped"),
                                (worker, "delegation", "d999"), (job, "reply", body + "!"),
                                (self.msg(report), "state", "failed"), (self.msg(report), "read_seq", None),
                                (self.msg(report), "text", "Other report."), (job, "setter_sid", "new"),
                                (worker, "published_report", []), (worker, "turn_seq", 2)):
            with self.subTest(field=key, value=str(value)[:20]):
                prev = obj.get(key)
                obj[key] = value
                self.assertIsNone(shown())
                obj[key] = prev
        self.assertIn(LIMITS, shown()[-1])
        self.ev("core.started", **startup())
        self.assertIsNone(shown())

    def test_damaged_and_unselected_handins_have_no_private_extraction(self):
        for change in (lambda d: d.pop("model_recap"), lambda d: d.update(cut=900000),
                       lambda d: d["model_recap"].update(extra=True)):
            self.setUp()
            self.publish(BODY, name="job", mutate=change)
            self.assertIsNone(modelrecap.preview(self.st, "job", (None, False)))

    def test_privileged_cli_view_replaces_clipped_preview_without_another_delivery(self):
        body = BODY.replace(DETAIL, DETAIL * 6)
        out = self.publish(body, name="job")
        src = self.events[-2]["seq"]
        report = f"m{src}x1"
        self.assertNotIn(CHECK, out)
        self.assertNotIn(LIMITS, str(self.st["sessions"]["job"]["away"]))
        self.assertEqual(self.st["delegations"][self.did]["reply"], body)
        self.assertTrue(self.msg(report)["text"].startswith(body))
        self.ev("turn.started", "desk", marker=report)
        self.assertEqual(self.msg(report)["state"], "delivered")
        self.dir = os.path.join(self.dir, "cli")
        os.mkdir(self.dir)
        log = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        for event in self.events:
            log.write(event)
        journal.save_state(self.dir, self.st)
        short = self.command("desk", "show", "job")
        self.assertIn(LIMITS, short)
        self.assertEqual(short.count(CHECK), 1)
        self.assertNotIn(DETAIL, short)
        self.assertIn(f"hub show {self.did} --full", short)
        self.assertIn(DETAIL, self.command("desk", "show", "job", "--full"))
        self.assertNotIn(LIMITS, self.command("worker", "show", "job"))
        self.assertIn(LIMITS, self.command("desk", "show", self.did, "--full"))


class Version(guard.GuardFixture):
    def setUp(self):
        with mock.patch.object(Hub, "started_data", return_value=startup()):
            super().setUp()

    def order(self, public):
        q, _ = self.question()
        opts = ["--record"] if public else []
        self.decide(q, *opts, text="Rule ORANGE-41.")
        mid = self.msg(q)["answer"]
        self.input(mid)
        return mid

    def test_wait_uses_only_the_current_state_and_public_order_reference(self):
        mid = self.order(True)
        act = self.finish("desk", "Waiting.")
        self.assertIn(f"{self.did} working", act["prepared"])
        self.assertIn(f"hub show {mid} --full", act["prepared"])
        self.assertNotIn("ORANGE", act["prepared"])

    def test_review_loses_its_proof_if_the_record_or_report_changes(self):
        mid = self.order(True)
        self.ev("turn.result", "desk", text="Waiting.")
        report = self.ev("turn.result", "job", src="host", text="Report.")
        self.trail()
        self.input(report + "x1")
        act = self.finish("desk", "Under review.")
        self.assertIn(f"hub show {mid} --full", act["prepared"])
        data = dict(by="codex", text=act["prepared"], recap_of=act["recap_of"])
        self.assertTrue(reducer.current_recap(self.st, "desk", data, 2000))
        for row, key in ((self.msg(mid), "mail_record"), (self.msg(mid), "read_seq"),
                         (self.st["delegations"][self.did], "report_seq")):
            with self.subTest(key=key):
                value = row.pop(key)
                self.assertFalse(reducer.current_recap(self.st, "desk", data, 2000))
                row[key] = value

    def test_no_private_order_reference(self):
        mid = self.order(False)
        text = self.finish("desk", "Waiting.")["prepared"]
        self.assertNotIn("ORANGE", text)
        self.assertNotIn(f"hub show {mid} --full", text)
