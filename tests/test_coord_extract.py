"""Check the real preparation and publication gates with fresh daemon flags."""
import os
from unittest import mock

from core import journal, passive, reducer, reportquote, taskrec
from tests import test_coord_guard as guard
from tests.fakes.lang import report_ru as ru


class Facts(guard.GuardFixture):

    def assert_ordered(self, text, source, warning):
        self.assertLessEqual(len(text), 600)
        lines = text.splitlines()[1:]  # the separate incomplete-source heading
        self.assertEqual(lines[:2], source[:2])
        self.assertEqual(lines[-1], source[-1])
        self.assertIn(warning, lines)
        self.assertIn("…", lines)
        positions = [source.index(line) for line in lines if line != "…"]
        self.assertEqual(positions, sorted(set(positions)))
        for i, j in zip(positions, positions[1:]):
            gap = lines[lines.index(source[i]) + 1:lines.index(source[j])]
            self.assertEqual(gap, ["…"] if j > i + 1 else [])

    def test_outstanding_step_before_final_prohibition(self):
        decision = ru("d17 m54 → job: {Limit_rule} DELTA-12.")
        title = ru("{Branch_verified}, {duration_limited_by_archive}.")
        warning = ru("{Check_copy}.")
        rows = [title, *(ru("{Row} {i} {verified_against_archive}.", i=i) for i in range(21)),
                warning, ru("{Merge} {and_release_banned}.")]
        text = reportquote.excerpt("\n".join(rows), decision, 120, lang="ru")
        self.assertEqual(text.splitlines()[0], ru("{Incomplete} … hub show m120 --full"))
        self.assert_ordered(text, [decision, *rows], warning)

    def test_middle_qualifications_outrank_numbered_evidence(self):
        decision = "d17 m54 → job: Apply rule DELTA-12."
        for warning in (ru("{Verify_sums}."), ru("{Needs_recheck}."),
                        ru("{However_deadline}."), "One check remains.",
                        "The archive still needs a review.", "Subject to independent verification."):
            with self.subTest(warning=warning):
                rows = [f"Entry REF-{i} matches the original." for i in range(45)]
                rows.insert(23, warning)
                rows.insert(0, "Inventory review complete.")
                rows.append("Release forbidden.")
                text = reportquote.excerpt("\n".join(rows), decision, 61)
                self.assert_ordered(text, [decision, *rows], warning)

    def test_review_action_binds_the_outstanding_step_to_the_source(self):
        warning = "The separate copy is yet to be verified."
        rows = ["The archive was inspected.", *(f"Record R{i} matches the manifest." for i in range(40)),
                warning, "Publication forbidden."]
        act = self.review("\n".join(rows))
        mid = self.st["delegations"][self.did]["last_order"]
        decision = f"{self.did} {mid} → job: Previous order cancelled. Rule GREEN-32 applies."
        text = act["prepared"]
        self.assertEqual(text.splitlines()[0], f"Incomplete … hub show m{act['recap_of']} --full")
        self.assert_ordered(text, [decision, *rows], warning)
        data = dict(by="codex", text=text, recap_of=act["recap_of"])
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, "desk", data, now))
        edited = dict(data, text=text.replace(warning + "\n", ""))
        self.assertFalse(reducer.current_recap(self.st, "desk", edited, now))

    def review(self, report, **kw):
        q, _ = self.question()
        self.decide(q, "--record", text="Previous order cancelled. Rule GREEN-32 applies.")
        self.input(self.msg(q)["answer"])
        self.ev("turn.result", "desk", text="Awaiting the check.")
        mid = self.ev("turn.result", "job", src="host", text="Job complete.") + "x1"
        self.trail()
        self.input(mid)
        return self.finish("desk", report, **kw)

    def test_no_loss_of_intermediate_restriction_or_retry_reason(self):
        act = self.review("Review complete.\n\n| Part | Status | Notes |\n|---|---|---|\n"
                          "| File | Unstable | FAIL timeout then PASS |\n\n"
                          + "Evidence checked.\n" * 22 + "Do not publish.\n"
                          + "".join(f"Item REF-{i} inspected.\n" for i in range(25)) + "Acceptance pending.")
        text = act["prepared"]
        self.assertLessEqual(len(text), 600)
        self.assertIn("FAIL timeout then PASS", text)
        self.assertIn("Do not publish.", text)
        self.assertIn("GREEN-32", text)
        self.assertIn(f"hub show m{act['recap_of']} --full", text)
        self.assertTrue(text.endswith("Acceptance pending."))

    def test_markdown_and_commit_do_not_leave_the_disposition_to_a_paraphrase(self):
        act = self.review("Check complete.\n\n- **Revision** — `" + "a" * 40 + "`\n\n"
                          + "Status verified.\n" * 40 + "Merge, push and release are forbidden.")
        text = act.get("prepared", "")
        self.assertIn("Merge, push and release are forbidden.", text)
        self.assertNotIn("a" * 40, text)
        self.assertLessEqual(len(text), 600)
        data = dict(by="codex", text=text, recap_of=act["recap_of"])
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, "desk", data, now))
        self.assertFalse(reducer.current_recap(self.st, "desk", dict(data, text="Merge approved."), now))
        self.ev("core.started", **self.tags)
        self.assertFalse(reducer.current_recap(self.st, "desk", data, now))

    def test_no_clipped_permission_when_only_a_suffix_would_fit(self):
        act = self.review("Report ready.\nDo not " + "ever " * 180 + "publish.")
        text = act["prepared"]
        self.assertNotIn("publish.", text)
        self.assertNotIn("Report ready.", text)
        self.assertIn(f"hub show m{act['recap_of']} --full", text)

    def test_exact_published_reference_has_session_scope_and_survives_compaction(self):
        body = "The change awaits review.\n" + "Example. " * 85 + "Do not ship."
        act = self.review(body)
        src = self.events[-1]
        ref = f"m{src['seq']}"
        self.ev("session.recap", "desk", by="codex", text=act["prepared"], recap_of=src["seq"], src="host")
        self.snapshot()
        with mock.patch.object(journal, "event_at", return_value=src):
            self.st["sessions"]["desk"]["card_epoch"] = self.st["seq"]
            self.assertIn(body, passive.entry(self.dir, self.st, ref, "desk"))
            self.assertFalse(passive.entry(self.dir, self.st, ref, "job"))
            self.st["sessions"]["desk"]["session_id"] = "replacement"
            self.assertFalse(passive.entry(self.dir, self.st, ref, "desk"))

    def test_published_reference_opens_the_exact_source_in_the_real_cli(self):
        body = "Status incomplete.\n" + "Check all prior evidence. " * 48 + "Do not ship."
        act = self.review(body)
        ref = f"m{act['recap_of']}"
        self.ev("session.recap", "desk", by="codex", text=act["prepared"], recap_of=act["recap_of"], src="host")
        # This fixture has already spooled records. Project into a separate
        # file for the real reader, one accepted journal line per event.
        original = self.dir
        self.dir = os.path.join(original, "reader")
        os.mkdir(self.dir)
        try:
            log = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
            for event in self.events:
                log.write(event)
            journal.save_state(self.dir, self.st)
            self.assertIn(body, self.command("desk", "show", ref, "--full"))
            with self.assertRaises(SystemExit) as denied:
                self.command("worker", "show", ref, "--full")
            self.assertNotIn(body, str(denied.exception))
        finally:
            self.dir = original

    def test_worker_recovery_preserves_the_original_long_version_beyond_the_card(self):
        body = "Ready for review. " * 70 + "Do not merge."
        seq = self.ev("turn.result", "job", src="host", text=body)
        self.trail()
        d = self.st["delegations"][self.did]
        card = taskrec.read(self.dir, self.st, self.did)
        self.assertNotIn("Do not merge.", card)
        self.assertIn(f"hub show {seq} --full", taskrec.recovery(self.st, d, card, 3200, 60))
        with mock.patch.object(journal, "event_at", return_value=self.events[-1]):
            self.assertIn(body, passive.entry(self.dir, self.st, seq, "job"))
            self.assertFalse(passive.entry(self.dir, self.st, seq, "worker"))
        d["attempt_seq"] += 1
        self.assertIsNone(reportquote.original(self.st, d))

    def test_repeated_restrictions_and_order_never_become_a_positive_decision(self):
        old, block = "Check permitted.", "Release forbidden."
        report = "\n".join([old, "One. " * 160, block, "Revised.", block, "Still blocked."])
        text = reportquote.excerpt(report, "d2 m9 → job: Revoke the previous order.", 123)
        self.assertLessEqual(len(text), 600)
        self.assertEqual(text.count(block), 2)
        self.assertLess(text.index("Revoke"), text.index(block))
        self.assertTrue(text.endswith("Still blocked."))

    def test_unsafe_formatted_input_is_reference_only(self):
        act = self.review("Ready to publish.\n> quoted private order\nDo not ship.")
        self.assertNotIn("private order", act["prepared"])
        self.assertNotIn("Ready", act["prepared"])
        self.assertIn("hub show m", act["prepared"])

    def test_worker_mixed_format_keeps_its_own_final_restriction_not_unrelated_material(self):
        body = ("The author has finished the checks.\n\n- Branch `task/job`.\n\n"
                "**Merge, push and release are forbidden.**")
        act = self.finish("job", body)
        self.assertIn("Merge, push and release are forbidden.", act["prepared"])
        self.assertNotIn("task/job", act["prepared"])
        self.assertIn(self.did + " replied", act["prepared"])
        self.assertIn(f"hub show m{act['recap_of']} --full", act["prepared"])

    def test_worker_quoted_instructions_do_not_become_a_disposition(self):
        body = ("The author has finished the checks.\n\n> Private rejection: rule VIOLET-32.\n"
                "Do not ship VIOLET-32.")
        act = self.finish("job", body)
        self.assertNotIn("VIOLET", act["prepared"])
        self.assertIn("hub show m", act["prepared"])

    def test_worker_measurements_are_part_of_the_safe_excerpt(self):
        body = ru("{Retention_changed} 7 {until} 16 {days}, {all} {four} {checks_passed}, {clean_branch}.\n\n"
                  "- {Branch} `task/demo`.\n"
                  "- {Checks} — `duration=16` PASS, `format=json` PASS, `public=false` PASS.\n"
                  "- {Command} `print variables`.\n"
                  "{Merge} {and_release_banned}.")
        text = self.finish("job", body)["prepared"]
        for token in (ru("7 {until} 16 {days}"), ru("{four} {checks_passed}"), "format=json", "public=false",
                      ru("{release_banned_plural}")):
            self.assertIn(token, text)
        self.assertNotIn("print variables", text)
        self.assertNotIn("task/demo", text)
        self.assertLessEqual(len(text), 600)

    def test_worker_conditions_and_exceptions_do_not_become_success(self):
        body = ru("{If} {all} {three} {checks_passed}, {then_start}. {Still_checking}.\n"
                  "{Incorrect}, {that_all_three_passed}. {Error_present}.\n"
                  "All 3 checks passed, except the release check. Tests pending.\n"
                  "- Branch `work/part`.")
        text = self.finish("job", body)["prepared"]
        self.assertIn("hub show m", text)
        self.assertNotIn(ru("{checks_passed}"), text)
        self.assertNotIn("passed", text)

    def test_worker_must_not_extract_a_whole_sentence_inside_a_quote(self):
        body = "The note said «Draft. All 5 tests passed. End.»\n- Branch `work/part`."
        text = self.finish("job", body)["prepared"]
        self.assertIn("hub show m", text)
        self.assertNotIn("passed", text)

    def test_prior_measurements_do_not_split_unknown_context_at_gaps(self):
        state = {"sessions": {"job": {"away": {}}}, "delegations": {"d2": {"session": "job", "success_seq": 9}}}
        for line in (ru("{If} {all} {three} {checks_passed}, {start}."), ru("{Incorrect}, {that_all_three_passed}."),
                     "All 3 checks passed, except one.", "They said … All 5 tests passed.",
                     "All 3 checks passed … except one.", "«All 4 tests passed.»",
                     ru("| `days` | 10 → 11 {days}. {This_wrong}. |")):
            with self.subTest(line=line):
                state["sessions"]["job"]["away"]["text"] = line
                self.assertFalse(reportquote._prior_checks(state, {"task": "d2", "published": True}, "d2.result"))

    def test_worker_verified_table_excludes_private_data_and_commands(self):
        body = ru("{All} 5 {fields_match}. {Branch} `work/branch`.\n"
                  "| {Field} | {Result} |\n"
                  "|---|---|\n"
                  "| `duration` | 5 → 23 {few_days} |\n"
                  "| `format` | `yaml`, {unchanged} |\n"
                  "| `visible` | `false`, {access_closed} |\n"
                  "| `account` | `PRIVATE`, {unchanged} |\n"
                  "| `command` | `run code` |\n"
                  "{No_merge_publication}.")
        text = self.finish("job", body)["prepared"]
        for token in (ru("5 {fields_of}"), ru("5 → 23 {few_days}"), "yaml", "false", ru("{access_closed}"),
                      ru("{no_publication}")):
            self.assertIn(token, text)
        self.assertNotIn("PRIVATE", text)
        self.assertNotIn("run code", text)

    def test_safe_enum_in_final_table_and_no_receipt_inference(self):
        body = ru("{Independent_result}. {Reviewer_received} `d27.result`.\n"
                  "| {Field} | {Status} |\n"
                  "|---|---|\n"
                  "| {Format} | ✅ `format=csv`, {kept} |\n"
                  "| {Value} | ✅ `code=private` |\n"
                  "{Publication_forbidden}.")
        text = self.review(body)["prepared"]
        self.assertIn("format=csv", text)
        self.assertNotIn("code=private", text)
        self.assertNotIn(ru("{received}"), text)
        self.assertIn(ru("{Publication_forbidden}."), text)

    def test_no_assumed_heading_or_superseded_permission_in_partial_table(self):
        rows = [f"Case {i} | Pending | " + "Repeated. " * 9 for i in range(6)]
        body = "\n".join(["Release permitted.", *rows, "Permission withdrawn. Release forbidden."])
        text = reportquote.excerpt(body, "", 77)
        for i in range(6):
            self.assertIn(f"Case {i} | Pending", text)
        self.assertNotIn("Release permitted.", text)
        self.assertIn("Release forbidden.", text)
        self.assertLessEqual(len(text), 600)

    def test_partial_conflicting_update_does_not_keep_only_the_revoked_order(self):
        body = "Release forbidden.\n" + "Evidence. " * 120 + "Restriction withdrawn. Release permitted."
        text = reportquote.excerpt(body, "", 77)
        self.assertNotIn("Release forbidden.", text)
        self.assertNotIn("Release permitted.", text)
        self.assertIn("hub show m77 --full", text)

    def test_no_disclosure_of_numeric_private_fields_or_unverified_access(self):
        body = ru("{Independent_result}. {Reviewer_assigned} `d27.result`.\n"
                  "| {Field} | {Status} |\n"
                  "|---|---|\n"
                  "| {Private} | ✅ `code=7592` |\n"
                  "{Publication_forbidden}.")
        text = self.review(body)["prepared"]
        self.assertIn(ru("{assigned}"), text)
        self.assertNotIn("7592", text)
        self.assertNotIn(ru("{received}"), text)
