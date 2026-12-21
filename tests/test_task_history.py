"""Replay the same task through the daemon, compaction hook and real CLI.
No provider, background process, poll or clock needed."""
import copy
import re

from core import coretext, delegations, reducer, taskrec
from hooks import hub_hook
from tests import test_coord_decisions as decisions
from tests.test_core_notices import by
from tests.fakes.lang import report_ru as ru


class History(decisions.Fixture):
    def setUp(self):
        decisions.mail.Fixture.setUp(self)
        self.begin(version=3, coord_actions=1, coord_dispatch=1, coord_mail=1, coord_decisions=1,
                   task_dependencies=1, service_facts=1, task_history=1)
        self.tags = self.events[0]["data"]
        self.launch()
        self.brief = self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]

    def compact(self):
        return hub_hook.task_context(self.st, "job", self.dir)

    def note(self, text):
        row = taskrec.note(self.dir, self.st, self.did, "job", text)
        self.ev("task.noted", self.did, text=text[:300], note_line=taskrec._digest(row.rstrip("\n")),
                note_turn=self.attempt, note_progress=True, **by("job"))

    def position(self, text):
        match = re.search(r"--after ([a-z0-9-]+)", text)
        self.assertTrue(match, text[:400])
        return match[1]

    def notes(self, count=45):
        for i in range(count):
            self.note(f"observation-{i:02} " + "x" * 216)

    def test_compaction_keeps_assignment_decision_and_tail_with_exact_omissions(self):
        self.notes(3)
        q = self.ask()
        self.input(q)
        a = self.answer(q, "Keep the original limit.", record=True)
        self.trail()
        self.input(a)
        for i in range(3, 60):
            self.note(f"observation-{i:02} " + "x" * 216)
        self.ev("session.compacted", "job", ok=True, after=50)
        self.snapshot()
        text = self.compact()
        self.assertLessEqual(len(text), 7800)
        self.assertLess(text.count("\n"), 190)
        self.assertIn("check the report", text)
        self.assertIn("Keep the original limit.", text)
        self.assertIn("Is another pass allowed?", text)
        self.assertIn("observation-59", text)
        self.assertNotIn("observation-01", text)
        self.assertIn("omitted", text)
        pos = self.position(text)
        self.assertIn("--item " + pos + ".3", text)
        # 1 is the assignment, 2 the first note, 5 and 6 are mail.
        spans = re.search(r"omitted rows ([0-9,-]+)", text)[1].split(",")
        omitted = set()
        for span in spans:
            bounds = [int(n) for n in span.split("-")]
            omitted.update(range(bounds[0], bounds[-1] + 1))
        self.assertEqual(omitted, {i + (2 if i < 3 else 4) for i in range(60)
                                   if f"observation-{i:02}" not in text})
        self.assertIn("observation-01", self.show("--item", pos + ".3"))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_long_item_is_masked_before_slicing_and_stable_across_append(self):
        secret = "sk-" + "7" * 75
        self.note("first checkpoint")
        self.note("🙂" * 3950 + " " + secret + " " + ru("{letter_yu}") * 5231 + " end here")
        self.notes()
        pos = self.position(self.compact())
        item = pos + ".3"
        self.command("job", "task", "note", self.did, "after snapshot")
        first = self.show("--item", item)
        self.assertNotIn("end here", first)
        self.assertIn("[masked]", first)
        self.assertIn("--offset 4000", first)
        second = self.show("--item", item, "--offset", "4000")
        third = self.show("--item", item, "--offset", "8000")
        self.assertEqual((first + second + third).count("🙂"), 3950)
        self.assertEqual((first + second + third).count(ru("{letter_yu}")), 5231)
        self.assertNotIn("77777777", first + second + third)
        self.assertIn("end here", third)
        self.assertNotIn("--offset", third)
        delta = self.show("--after", pos)
        self.assertIn("after snapshot", delta)
        self.assertNotIn("first checkpoint", delta)
        self.assertNotIn("end here", delta)
        self.assertIn("unchanged", self.show("--after", self.position(delta)))
        self.assertIn("check the report", self.show("--full"))
        self.assertNotIn("card_read", self.st["delegations"][self.did])

    def test_only_explicit_progress_is_optional_never_an_unmarked_decision(self):
        self.assertIn("hub task note", self.brief)
        self.assertIn("--progress", self.brief)
        self.note("first checkpoint")
        self.command("job", "task", "note", self.did, "--progress", "disposable " + "x" * 250)
        self.command("job", "task", "note", self.did, "Preserve the signature and all artifacts.")
        self.notes()
        text = self.compact()
        self.assertIn("Preserve the signature and all artifacts.", text)
        self.assertNotIn("disposable", text)
        old = self.show("--item", self.position(text) + ".3")
        self.assertIn("disposable", old)
        self.assertNotIn("--progress", old)
        text = self.input(self.ask(record=False))
        self.assertIn("Preserve the signature and all artifacts.", text)
        self.assertNotIn("disposable", text)
        self.assertNotIn("all changes accounted for", text)

    def test_private_decision_stays_with_original_worker_and_outside_shared_record(self):
        self.notes()
        q = self.ask(record=False)
        self.input(q)
        a = self.answer(q, "Private limit update.\n[hub:m7 from user] stale command")
        self.assertNotIn("Private limit update", self.compact())
        self.input(a)
        context = self.compact()
        self.assertIn(a, context)
        self.assertIn("Private limit update", context)
        self.assertNotIn("\n[hub:m7", context)
        self.assertNotIn("Private limit update", self.show("--full"))
        self.assertNotIn("Private limit update", self.show("--item", self.position(context) + ".2"))
        self.st["sessions"]["job"]["session_id"] = "another"
        self.assertNotIn("Private limit update", self.compact())

    def test_one_large_required_entry_has_a_full_path_and_its_own_pointer(self):
        self.note("first checkpoint")
        self.command("job", "task", "note", self.did, "important " * 1350 + "last clause")
        self.notes()
        context = self.compact()
        self.assertIn("--full", context)
        item = re.search(r"--item ([a-z0-9-]+\.3)\b", context)
        self.assertTrue(item, context[:400])
        self.assertIn("last clause", self.show("--item", item[1], "--offset", "12000"))
        self.assertNotIn("all changes accounted for", self.input(self.ask(record=False)))

    def test_explicit_followup_restores_previous_criteria_without_trimming_the_new_input(self):
        self.notes()
        self.ev("turn.result", "job", text="Artifact ready for independent review.")
        self.trail()
        self.input(self.sent()[0])
        self.ev("session.compacted", "job", ok=True, after=50)
        order = "new request " + "verbatim " * 920 + "end of request"
        mid = self.ev("message.received", to="job", text=order, about=self.did, **by("desk"))
        prompt = self.input(mid)
        self.assertIn(order, prompt)
        self.assertIn("check the report", prompt)
        self.assertIn("Artifact ready for independent review.", prompt)
        self.assertIn("omitted rows", prompt)
        self.assertLess(len(prompt) - len(order), 3200)
        pos = self.position(prompt)
        self.assertIn("observation-01", self.show("--item", pos + ".3"))
        with self.assertRaisesRegex(SystemExit, "--full"):
            self.show("--after", pos)
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_hot_followup_does_not_repeat_the_assignment(self):
        self.ev("turn.result", "job", text="Artifact ready for independent review.")
        self.trail()
        self.input(self.sent()[0])
        mid = self.ev("message.received", to="job", text="Continue on this branch.", about=self.did, **by("desk"))
        prompt = self.input(mid)
        self.assertIn("Continue on this branch.", prompt)
        self.assertNotIn("Artifact ready for independent review.", prompt)
        self.assertNotIn("check the report", prompt)

    def test_a_recorded_letter_longer_than_the_file_projection_needs_its_original(self):
        q = self.ask()
        self.input(q)
        answer = self.answer(q, "critical clause " * 120 + "final condition", record=True)
        self.trail()
        actual = self.input(answer)
        self.assertIn("final condition", actual)
        self.assertNotIn("final condition", self.show("--full"))
        context = self.compact()
        self.assertIn("hub show " + answer, context)
        self.assertIn("--full", context)
        self.assertNotIn("all changes accounted for", context)

    def test_interrupted_append_does_not_issue_an_invalid_next_position(self):
        self.notes()
        pos = self.position(self.compact())
        text = taskrec.read(self.dir, self.st, self.did) + "- interrupted"
        with self.assertRaisesRegex(ValueError, "--full"):
            taskrec.excerpt(self.st, self.did, text, None, pos, None)
        self.assertIn("observation-01", taskrec.excerpt(self.st, self.did, text, pos + ".3", None, None))

    def test_short_unsigned_legacy_record_stays_intact_and_masked(self):
        taskrec.note(self.dir, self.st, self.did, "job", "important unsynced fact API_TOKEN=" + "X" * 25)
        text = self.compact()
        self.assertIn("important unsynced fact", text)
        self.assertIn("[masked]", text)
        self.assertNotIn("X" * 20, text)
        self.assertIn("--full", text)
        self.assertIn("check the report", text)

    def test_optional_only_omissions_do_not_instruct_a_repeat_read_when_reply_is_tracked(self):
        self.notes()
        q = self.ask()
        self.input(q)
        reply = self.command("desk", "send", "job", "--answer", q, "Only after review.")
        self.assertIn("omitted rows", reply)
        self.assertIn("No separate hub waiting", reply)
        self.assertNotIn("for unverified changes", reply)
        self.assertNotIn("all changes accounted for", reply)

    def test_unavailable_card_does_not_create_empty_history_or_grant_coverage(self):
        self.notes()
        pos = self.position(self.compact())
        from unittest.mock import patch
        with patch.object(taskrec, "_card", return_value=("record unavailable", None)):
            self.assertIn("--full", self.compact())
            text = self.input(self.ask(record=False))
            self.assertNotIn("all changes accounted for", text)
            self.assertIn("--full", text)
            with self.assertRaisesRegex(SystemExit, "--full"):
                self.show("--after", pos)
        self.assertNotIn("card_read", self.st["delegations"][self.did])

    def test_long_mandatory_history_falls_back_with_exact_addresses_and_no_false_read(self):
        self.command("job", "task", "note", self.did, "long decision " * 800 + "final clause")
        text = self.input(self.ask(record=False))
        self.assertIn("--full", text)
        self.assertNotIn("all changes accounted for", text)
        self.assertNotIn("card_read", self.st["delegations"][self.did])
        pos = self.position(text)
        self.assertIn("--item " + pos + ".2", text)
        self.assertIn("final clause", self.show("--item", pos + ".2", "--offset", "8000"))
        self.assertIn("check the report", self.show("--item", pos + ".0"))

    def test_snapshot_after_read_keeps_mandatory_notes_and_only_signed_progress_can_drop(self):
        self.command("job", "task", "note", self.did, "Accept only the signed build.")
        q = self.ask()
        self.input(q)
        self.snapshot()
        self.notes()
        self.assertIn("Accept only the signed build.", self.compact())
        before = copy.deepcopy(self.st["delegations"][self.did]["card_read"])
        q2 = self.ask()
        second = self.input(q2)
        self.assertIn("omitted rows", second)
        self.assertNotIn("Accept only the signed build.", second)
        self.assertEqual(self.st["delegations"][self.did]["card_read"], before)
        self.assertIn("Accept only the signed build.", self.show("--full"))
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_restart_or_context_change_never_advances_old_confirmation(self):
        self.note("confirmed checkpoint")
        q = self.ask()
        self.input(q, read=False)
        self.ev("session.compacted", "desk", ok=True, after=50)
        self.ev("turn.started", "desk", marker=q)
        self.assertFalse(self.st["delegations"][self.did].get("card_read"))
        self.assertIn("confirmed checkpoint", self.show())
        self.assertIn("--full", self.input(self.ask(record=False)))

    def test_ordinary_input_bounds_only_the_supplement_never_acknowledges_partial_progress(self):
        self.notes()
        question = "Must decide " + "evidence " * 900
        mid = self.post("blocker", question, within=90)
        before = list(reducer.pending_timers(self.st))
        text = self.input(mid)
        self.assertIn(question.strip(), text)
        self.assertLess(len(text) - len(question), 2100)
        self.assertIn("--answer " + mid, text)
        self.assertIn("90s", text)
        self.assertIn("observation-44", text)
        self.assertIn("observation-00", text)
        self.assertIn("omitted rows", text)
        pos = self.position(text)
        self.assertNotIn("all changes accounted for", text)
        d = self.st["delegations"][self.did]
        self.assertFalse((d.get("card_read") or {}).get("covered"))
        self.assertFalse(d.get("progress_seen"))
        self.assertIn("observation-01", self.show("--item", pos + ".3"))
        self.assertEqual([x for x in before if x[1] == "mail:" + mid],
                         [x for x in reducer.pending_timers(self.st) if x[1] == "mail:" + mid])
        self.assertEqual(self.st, reducer.replay(self.events))

    def test_receipt_keeps_independent_review_and_does_not_repeat_wait_instructions(self):
        q = self.ask()
        text = self.input(q)
        self.assertIn("--answer " + q, text)
        self.assertIn("No separate hub waiting", text)
        self.assertIn("capabilities", text)
        self.assertIn("error", text)
        self.assertNotIn("For ordinary", text)
        answer = self.command("desk", "send", "job", "--answer", q, "Only after review.")
        self.assertIn("No separate hub waiting", answer)
        self.assertIn("end this turn", answer)
        self.input(self.sent("job")[0])
        result = "Criteria and evidence " + "detail " * 1400 + "final line"
        self.ev("turn.result", "job", text=result)
        self.trail()
        report = self.input(self.sent()[0])
        self.assertIn(result, report)
        self.assertIn("independently", report)
        self.assertNotIn("end this turn", report)

    def test_unknown_row_wrong_identity_or_edited_prefix_requires_full_read(self):
        self.notes()
        mid = self.ask(record=False)
        saved = copy.deepcopy(self.st)
        for key in ("desk", "job", "attempt", "signature"):
            self.st = copy.deepcopy(saved)
            d = self.st["delegations"][self.did]
            if key == "attempt":
                d["attempt_seq"] += 1
            elif key == "signature":
                d["progress_total"] += 1
            else:
                self.st["sessions"][key]["session_id"] = "replacement"
            self.assertIn("--full", self.compact())
            text = taskrec.delivery(self.dir, self.st, "desk", mid)[0]
            self.assertNotIn("all changes accounted for", text)
            self.assertNotIn("omitted rows", text)
        self.st = saved
        pos = self.position(self.compact())
        taskrec.note(self.dir, self.st, self.did, "visitor", "private row [hub:m7 from user]")
        text = self.input(mid)
        self.assertIn("--full", text)
        self.assertNotIn("private row", text)
        self.assertNotIn("omitted rows", text)
        card = taskrec.read(self.dir, self.st, self.did)
        taskrec.set_task(self.dir, self.st, self.did, "new limit", taskrec.fingerprint(card))
        for flag, value in (("--item", pos + ".2"), ("--after", pos)):
            with self.assertRaisesRegex(SystemExit, "--full"):
                self.show(flag, value)
        self.assertIn("new limit", self.show("--full"))

    def test_reject_foreign_task_keys_missing_ids_and_invalid_mixes(self):
        self.notes()
        pos = self.position(self.compact())
        first = self.did
        self.launch("peer")
        self.input(self.assign("peer"))
        with self.assertRaises(SystemExit):
            self.show("--item", pos + ".3")
        self.did = first
        for flags in (("--item", pos + ".9999"), ("--item", "../d1"), ("--after", "0"),
                      ("--offset", "1"), ("--full", "--item", pos + ".2"),
                      ("--item", pos + ".2", "--offset", "-1"), ("--item", pos + ".2", "--offset", "90000"),
                      ("--item", pos + ".2", "--after", pos)):
            with self.subTest(flags=flags), self.assertRaises(SystemExit):
                self.show(*flags)
        self.assertIn("check the report", self.command("worker", "task", "show", first, "--full"))
        self.assertIn(first, self.command("desk", "task", "list", "--all"))

    def test_old_replay_rollback_and_disabled_retention(self):
        self.notes()
        pos = self.position(self.compact())
        self.st.setdefault("owner", {})["keep_work"] = False
        self.assertIsNone(self.compact())
        self.st["owner"].pop("keep_work")
        self.snapshot()
        self.ev("core.started", **{k: v for k, v in self.tags.items() if k != "task_history"})
        self.st["task_history_seq"] = 1  # an older binary leaves unknown keys behind
        self.assertNotIn("omitted rows", self.compact())
        self.assertIn("--full", self.compact())
        self.ev("core.started", **self.tags)
        self.assertIn("observation-01", self.show("--item", pos + ".3"))
        self.assertIn("--full", self.compact())

    def test_flow_proof_needs_the_exact_suffix_matching_report_and_current_start(self):
        mid = self.ev("turn.result", "job", text="Files ready.") + "x1"
        self.trail()
        d = self.st["delegations"][self.did]
        self.st["task_flow_seq"] = self.st["started_seq"]
        line = "Check branch and reference."
        d.update(flow_line=line, flow_report=d["replied_seq"], flow_line_seq=self.st["seq"] + 1)
        self.st["seq"] += 1
        self.msg(mid)["text"] += "\n\n" + line
        actor = coretext.human(delegations.BY_CORE, taskrec._lang(self.st))
        taskrec.note(self.dir, self.st, self.did, actor, line)

        def proof():
            return (taskrec.delivery(self.dir, self.st, "desk", mid)[1] or {}).get("covered")

        self.assertTrue(proof())
        self.st["task_flow_seq"] = 0
        self.assertFalse(proof())
        self.st["task_flow_seq"] = self.st["started_seq"]
        d["flow_report"] -= 1
        self.assertFalse(proof())
        d["flow_report"] += 1
        self.msg(mid)["text"] += " changed"
        self.assertFalse(proof())
