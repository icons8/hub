"""Report excerpts are published and checked by the real reducer."""
from core import reducer, reportquote
from tests import test_coord_extract as extract
from tests import test_coord_guard as guard
from tests.test_core_notices import by
from tests.fakes.lang import report_ru as ru


class Excerpts(guard.GuardFixture):
    review = extract.Facts.review

    def checked(self, role, action):
        seq, text = action["recap_of"], action["prepared"]
        self.assertIn(f"hub show m{seq} --full", text)
        self.assertLessEqual(len(text), 600)
        stamp = dict(by="codex", text=text, recap_of=seq)
        now = self.events[-1]["ts"]
        self.assertTrue(reducer.current_recap(self.st, role, stamp, now))
        self.assertFalse(reducer.current_recap(self.st, role, dict(stamp, text=text + "."), now))
        self.ev("session.recap", role, src="host", **stamp)
        self.assertEqual(self.st, reducer.replay(self.events))
        return text

    def test_change_with_counted_checks_and_scoped_non_execution(self):
        body = ru("R47 {ready} — {retention_changed} 7 {to} 16 {days}, {all} {three} {checks_ok}, {clean_branch}.\n"
                  "- {Branch} `private/path`.\n"
                  "- {Checks} `days=16`, `format=json`, `public=false` — PASS (3/3).\n"
                  "{Merge} {in} `main` {and} {release_banned_plural}. {Not_performed}.")
        text = self.checked("job", self.finish("job", body))
        for item in (ru("{from} 7 {to} 16 {days}"), ru("{three} {checks_ok}"), "format=json", "public=false",
                     "PASS (3/3)", ru("{release_banned_plural}. {Not_performed}.")):
            self.assertIn(item, text)
        for hidden in ("R47", "private/path", ru("{ready}")):
            self.assertNotIn(hidden, text)

    def test_table_keeps_change_and_reason_without_identifier(self):
        body = ru("Q61 {reviewed}. {Branch} private/path {ready}. {All} {four_fields_passed}, main "
                  "{unchanged_branch}.\n"
                  "| {Field} | {Result} |\n"
                  "|---|---|\n"
                  "| `hours` | 5 → 8 {hours}. {Meets_limit} Q61. {Requested} 10 {hours} {over_limit}. |\n"
                  "| `format` | `yaml`, {unchanged} |\n"
                  "| `public` | `false`, {access_closed} |\n"
                  "{No_merge_or_publish}.")
        text = self.checked("job", self.finish("job", body))
        for item in (ru("{four_fields_passed}"), ru("5 → 8 {hours}"), ru("{Meets_limit}"),
                     ru("{Requested} 10 {hours} {over_limit}."), "yaml", ru("{access_closed}"), ru("{not_performed}")):
            self.assertIn(item, text)
        for hidden in ("private/path", "Q61"):
            self.assertNotIn(hidden, text)

    def test_report_facts_one_accepts_only_the_original_publication(self):
        body = ru("{Retention_changed} 6 {to} 15 {days}, {all} {three} {checks_passed}.\n"
                  "- {Branch} `private/path`.\n"
                  "{Publish_release_forbidden}. {Not_performed}.")
        action = self.finish("job", body)
        events = list(self.events)
        events[0] = dict(events[0], data=dict(events[0]["data"], report_facts=1))
        before, actions, why = reducer.reduce(reducer.replay(events[:-1]), events[-1])
        self.assertFalse(why)
        old, = [a["prepared"] for a in actions if a["do"] == "recap"]
        self.assertIn(ru("{Publish_release_forbidden}."), old)
        self.assertNotIn(ru("15 {days}"), old)
        self.assertIn(ru("15 {days}"), action["prepared"])
        stamp = dict(by="codex", text=old, recap_of=action["recap_of"])
        now = events[-1]["ts"]
        self.assertTrue(reducer.current_recap(before, "job", stamp, now))
        self.assertFalse(reducer.current_recap(self.st, "job", stamp, now))
        self.assertFalse(reducer.current_recap(before, "job", dict(stamp, text=action["prepared"]), now))

    def test_disputed_or_incomplete_count_does_not_certify_the_change(self):
        value = ru("{Retention_changed} 6 {to} 15 {days}, {all} {three} {checks_passed}.")
        row = ru("- {Checks} `days=15`, `format=json`, `public=false` — PASS (3/3).")
        for bad in (ru("{If} ") + value, ru("{For_example}, ") + value, "«" + value + "»", ru("{Incorrect}. ") + value,
                    value + ru("\n"
                               "{Checks} {not_performed}."), value + ru("\n"
                                             "{Not_performed}."),
                    value + "\n" + row.replace("3/3", "2/3"), value + "\n" + row.replace("3/3", "4/4"),
                    value + "\n" + row.replace("days=15", "days=30"), value + "\n" + row.replace("days", "private")):
            with self.subTest(bad=bad):
                text = "\n".join(reportquote._checks(bad))
                self.assertNotIn(ru("15 {days}"), text)
                self.assertNotIn("PASS", text)
                self.assertNotIn("private", text)

    def test_unrelated_denial_conflicting_units_and_dispute_keep_no_success(self):
        body = ru("{Retention_changed} 6 {to} 15 {days}, {all} {three} {checks_passed}.")
        row = ru("- {Checks} `hours=15`, `format=json`, `public=false` — PASS (3/3).")
        for extra in (ru("{Disputed}."), row, ru("{Merge} {and_release_banned}.\n\n"
                                             "{Not_performed}."),
                      ru("| `hours` | 6 → 15 {days}. {Meets_limit} P9. {Requested} 19 {days} {over_limit}. |")):
            with self.subTest(extra=extra):
                text = "\n".join(reportquote._checks(body + "\n" + extra))
                self.assertNotIn(ru("{checks_passed}"), text)
                self.assertNotIn("PASS", text)

    def test_failure_after_verified_count_preserves_rejection_and_ban_only(self):
        body = ru("{Retention_changed} 6 {to} 15 {days}, {all} {three} {checks_passed}.\n"
                  "- {Checks} `days=15`, `format=json`, `public=false` — PASS (3/3).\n"
                  "{Rejected}. {Merge} {and_release_banned}. {Not_performed}.")
        text = self.checked("job", self.finish("job", body))
        self.assertIn(ru("{Rejected}."), text)
        self.assertIn(ru("{Merge} {and_release_banned}. {Not_performed}."), text)
        self.assertNotIn("PASS", text)
        self.assertNotIn(ru("15 {days}"), text)

    def test_worker_failure_does_not_hide_unrelated_restriction(self):
        body = ru("{Build_stopped}.\n"
                  "{Read_error} `dir/report.txt`.\n"
                  "{Publish_release_forbidden}.")
        text = self.checked("job", self.finish("job", body))
        self.assertIn(ru("{Build_stopped}."), text)
        self.assertIn(ru("{Publish_release_forbidden}."), text)
        self.assertNotIn("dir/report", text)

    def test_reviewer_retains_failure_and_restriction_in_order(self):
        body = ru("{Tests_finished}.\n- {Branch} `test/demo`.\n"
                  "{Merge} {and_release_banned}.\n"
                  "{Upload_error}.")
        text = self.checked("desk", self.review(body))
        self.assertIn(ru("{Merge} {and_release_banned}."), text)
        self.assertIn(ru("{Upload_error}."), text)
        self.assertLess(text.index(ru("{Merge}")), text.index(ru("{Error_present}")))
        self.assertNotIn("test/demo", text)

    def both(self, raw):
        return "\n".join(reportquote._checks(raw)), reportquote._review_facts(raw)

    def test_failure_retains_only_safe_negative_units_in_both_roles(self):
        for failure, ban in (("Build failed.", "Merge, push and release are forbidden."),
                             (ru("{Rejected}."), ru("{Publication_forbidden}.")),
                             ("Deployment blocked.", "Publication is prohibited.")):
            body = f"All 5 tests passed. {failure}\n- Branch `work/topic`.\n- **{ban}**"
            for text in self.both(body):
                with self.subTest(failure=failure, text=text):
                    self.assertIn(failure, text)
                    self.assertIn(ban, text)
                    self.assertNotIn("passed", text)
                    self.assertNotIn("work/topic", text)

    def test_unfinished_check_after_a_metric_is_not_discarded(self):
        for note in (ru("{Verify_access}."), ru("{Verify_permissions}."), ru("{Verify_report}.")):
            body = ru("{All} {three} {checks_passed}. {note}\n"
                      "- {Branch} `private/path`.\n"
                      "**{Publication_forbidden}**.", note=note)
            for text in self.both(body):
                with self.subTest(note=note, text=text):
                    self.assertIn(note, text)
                    self.assertIn(ru("{Publication_forbidden}."), text)
                    self.assertNotIn("private", text)

    def test_unknown_qualification_cannot_leave_lone_success(self):
        for tail in (ru("{However_manual}."), "But one check remains.", ru("{Except_build}."),
                     ru("{Need_to_finish}."), "One did not pass.", "One check is still pending.",
                     ru("{Need_check} `private`."), ru("{Verify_user_permissions}.")):
            for text in self.both("All 4 tests passed. " + tail + "\n- Branch `work/topic`."):
                with self.subTest(tail=tail, text=text):
                    self.assertNotIn("passed", text)
                    self.assertNotIn(ru("{Surname}"), text)
                    self.assertNotIn("private", text)

    def test_no_detached_prohibitions_from_revoked_or_quoted_text(self):
        ban = ru("{Publish_release_forbidden}.")
        for body in (ru("{If_check_fails}. {ban}", ban=ban), ru("{Example}. {ban}", ban=ban),
                     ru("«{Text}. {ban} {End}.»", ban=ban),
                     ru("{Error}. {ban} {Ban_lifted}.", ban=ban), ru("{ban} {Ban_cancelled}.", ban=ban),
                     ru("{ban} {Order_lapsed}.", ban=ban),
                     ru("{Quote}:\n{ban}", ban=ban), ru("    {ban}\n{Error}.", ban=ban), ru("        {ban}\n{Error}.", ban=ban),
                     ru("{Log} `{Entry}. {ban} {End}.`", ban=ban), ru("{ban} {Ban_mistake}.", ban=ban),
                     ru("{ban} {Instruction} ({cancelled_neuter}).", ban=ban), "Release forbidden. Order cancelled.",
                     "Release forbidden. Restriction lifted.", "Build failed. Release forbidden. Order revoked.",
                     ru("{Error}. {Run} `private` {prohibited}."), ru("{Error}. {Publish_personal}.")):
            for text in self.both(ru("- {Branch} `work/topic`.\n") + body):
                with self.subTest(body=body, text=text):
                    self.assertNotIn(ru("{forbidden_stem}"), text)
                    self.assertNotIn("forbidden", text)
                    self.assertNotIn("private", text)
                    self.assertNotIn(ru("{Surname}"), text)

    def test_itemized_amounts_survive_list_markers_and_trailing_dots(self):
        body = ru("{In} amounts.csv {of_revision} J9 {counted} 2 {orders_total} 76.\n"
                  "* A22 — 54.  \n"
                  "* C31 — 22.\n"
                  "{Order} B07 {to} 6 {excluded} {from_totals}. {Cause} — {status} `cancelled` ({cancelled})")
        text = self.checked("job", self.finish("job", body))
        for value in (ru("{amount} 76"), "A22 — 54", "C31 — 22", ru("B07 {to} 6 {excluded}"), "cancelled"):
            self.assertIn(value, text)
        for bad in (body + ru(". {However_wrong}."), body.replace("22.", ru("22. {Except_part}."))):
            self.assertNotIn("76", "\n".join(reportquote._checks(bad)))

    def test_review_bullets_and_optional_punctuation_preserve_complete_units(self):
        body = ru("- **{Report} edit №58 {accepted_after}**\n- {Branch} `topic/demo`.\n"
                  "* {Await_report} QA!")
        text = self.checked("desk", self.review(body))
        self.assertIn(ru("№58 {accepted}"), text)
        self.assertIn(ru("{Await_report} QA"), text)
        self.assertNotIn("topic/demo", text)

    def test_branch_status_is_not_lost_while_normalizing_markdown(self):
        body = ru("{Increased} 7 {until} 16 {days}.\n- {Branch} `test/demo`.\n"
                  "`main` {unchanged_branch}. {Publication_forbidden}.")
        text = self.checked("desk", self.review(body))
        self.assertIn(ru("main {unchanged_branch}."), text)
        self.assertIn(ru("{Publication_forbidden}."), text)

    def test_metadata_punctuation_does_not_decide_whether_review_facts_survive(self):
        sha = "a" * 40
        raw = ru("- {In} `review/part` {only_retention} 6 {until} 15 {days}\n"
                 "* {Request} QA №32 {bound_to_commit} `{sha}`", sha=sha)
        for suffix in ("", "!", "."):
            text = reportquote._review_facts(raw + suffix)
            self.assertIn(ru("{from} 6 {until} 15 {days}"), text)
            self.assertIn(ru("{Request} QA №32"), text)
            self.assertNotIn(sha, text)
            self.assertNotIn("review/part", text)

    def test_explicit_negative_permission_does_not_authorize_other_excerpts(self):
        for text in self.both("All 3 tests passed. Build failed. Release not permitted."):
            self.assertIn("Release not permitted.", text)
            self.assertNotIn("passed", text)
        for text in self.both("Release not permitted. Release now permitted."):
            self.assertFalse(text)

    def test_intermediate_review_with_path_keeps_acceptance_change_and_wait(self):
        action = self.review(ru("{Report} edit №58 {accepted_after}. {In} `task/demo` {only_retention} 7 {until} 16 {days}. QA "
                                "{depends_on_commit}. {Await_her_report}."))
        text = self.checked("desk", action)
        self.assertIn(ru("№58 {accepted}"), text)
        self.assertIn(ru("{from} 7 {until} 16 {days}"), text)
        self.assertIn(ru("{Await_her_report}."), text)
        self.assertNotIn("task/demo", text)
        self.assertNotIn(ru("{received}"), text)

    def test_inline_hash_and_assignment_do_not_constitute_a_read(self):
        sha = "b" * 40
        action = self.review(ru("{Report} edit №58 {accepted_after}. {All} {four} {checks_passed}. {Request} QA №75 "
                                "{bound_to_commit} `{sha}`. {Await_report} QA.", sha=sha))
        text = self.checked("desk", action)
        for token in (ru("№58 {accepted}"), ru("{four} {checks}"), ru("{Request} QA №75"), ru("{Await_report} QA.")):
            self.assertIn(token, text)
        self.assertNotIn(sha, text)

    def test_metadata_with_punctuation_preserves_table_reason_and_all_restrictions(self):
        action = self.review(ru("{Increased} 7 {until} 16 {days}. {All} {three} {checks_ok}, {both_accepted}.\n"
                                "{Original_goal} — 20 {days}. {Revision} R8 {replaced} R7 {limited} 16 {days_due_to_archive_limit}.\n"
                                "- **{Branch}** — `work/topic`.\n"
                                "- **SHA** — `") + "c" * 40 + ru("`.\n| {Check} | {Result} |\n"
                                             "|---|---|\n"
                                             "| {Retention} | ✅ `days=16` |\n"
                                             "| {Format} | ✅ `format=csv`, {kept} |\n"
                                             "| {Access} | ✅ `public=false`, {kept} |\n"
                                             "{Merge}, {publish_release_forbidden} {and} {not_performed}."))
        text = self.checked("desk", action)
        for token in (ru("7 {until} 16"), ru("20 {days}"), ru("R8 {replaced} R7"), ru("{archive_limit}"), ru("{three} {checks}"),
                      "days=16", "format=csv", "public=false", ru("{both_accepted}"), ru("{Merge}, {publish_release_forbidden}")):
            self.assertIn(token, text)
        self.assertNotIn("work/topic", text)

    def test_worker_mixed_bold_and_check_list(self):
        action = self.finish("job", ru("R8 {ready}, {retention_set} 16 {days}, {all} {three} {checks_passed}.\n"
                                       "- {Branch} `work/job`, {clean_copy}.\n"
                                       "- {Successful_checks} — `days=16`, `format=csv`, `public=false`.\n"
                                       "**{Merge} {in} main, {publish_release_forbidden}.** {Branch_kept}."))
        text = self.checked("job", action)
        for token in (ru("16 {days}"), ru("{all} {three} {checks_passed}"), "days=16", "format=csv", "public=false",
                      ru("{Merge} {in} main, {publish_release_forbidden}.")):
            self.assertIn(token, text)
        self.assertNotIn("work/job", text)

    def test_worker_table_keeps_complete_limit_and_explanation(self):
        action = self.finish("job", ru("R8 — {all} 3 {checks_ok}, {branch} work/job {ready}, main {unchanged_branch}.\n"
                                       "| {Field} | {Result} |\n"
                                       "|---|---|\n"
                                       "| `days` | 7 → 16 {days}. {Limit_met} R8, {requested} 20 {days} {over_limit}. |\n"
                                       "| `public` | `false`, {public_closed}. |\n"
                                       "| `internal` | `private` |\n"
                                       "{No_merge_or_publish}."))
        text = self.checked("job", action)
        for token in (ru("{all} 3 {checks}"), ru("7 → 16 {days}"), ru("20 {days} {over_limit}"), ru("{public_closed}"),
                      ru("{No_merge_or_publish}.")):
            self.assertIn(token, text)
        self.assertNotIn("work/job", text)
        self.assertNotIn("private", text)

    def test_worker_itemized_total_and_exclusion_stay_together(self):
        action = self.finish("job", ru("{In} items.csv {of_revision} R8 {counted} 2 {orders_total} 65.\n\n"
                                       "- A11 — 42\n"
                                       "- D15 — 23\n\n"
                                       "{Order} B03 {to} 9 {excluded} {from_totals} {by_coordinator}. {Cause} — {status} `cancelled` "
                                       "({cancelled}).\n\n"
                                       "**{Lessons}**\n\n"
                                       "{Paid_only} (`paid`)."))
        text = self.checked("job", action)
        tokens = [ru("2 {paid_orders}"), ru("{amount} 65"), "A11 — 42", "D15 — 23", ru("B03 {to} 9 {excluded}"),
                  ru("{from_totals}"), "cancelled"]
        for token in tokens:
            self.assertIn(token, text)
        positions = [text.index(t) for t in tokens]
        self.assertEqual(positions, sorted(positions))

    def test_conditions_quotations_and_commands_do_not_become_success(self):
        body = ru("{Condition}:\n"
                  "{All} {three} {checks_passed}.\n"
                  "- {Branch} `topic/demo`.\n"
                  "{Revoked_condition}.\n"
                  "`All 3 checks passed. End.`\n"
                  "- {Successful_checks} — `days=16`, `format=csv`, `command=execute`.\n"
                  "{Run} `private` {prohibited}.\n"
                  "{Merge_forbidden}.")
        text = self.checked("job", self.finish("job", body))
        for token in (ru("{passed_verb}"), "passed", "execute", "private", "days=16"):
            self.assertNotIn(token, text)

    def test_no_unknown_exceptions_or_private_fields_in_a_new_format(self):
        body = ru("R8 — {all} 3 {checks_ok}, {except_second}.\n"
                  "| `days` | 7 → 16 {days}. {Limit_met} R8, {except_file}. |\n"
                  "- {Branch} `work/job`.\n"
                  "{Example} `private` {forbidden}.\n"
                  "{Merge_forbidden}.")
        text = self.checked("job", self.finish("job", body))
        for token in (ru("{checks_ok}"), "7 → 16", "private"):
            self.assertNotIn(token, text)

    def test_inline_code_example_is_not_a_completed_check(self):
        body = "Status copied from `Sample. All 4 checks passed. End.`\n- Branch `work/topic`."
        text = self.checked("job", self.finish("job", body))
        self.assertNotIn("passed", text)

    def test_change_in_a_path_and_outstanding_check_are_not_lost(self):
        body = ru("- {Only_field} `days` {in} `private/archive.json` {from} 7 {to} 16 {by_coordinator}.\n"
                  "{Check_copy}.\n"
                  "{Merge} {and_release_banned}.")
        text = self.checked("job", self.finish("job", body))
        for token in (ru("{from} 7 {to} 16"), ru("{Check_copy}."),
                      ru("{release_banned_plural}")):
            self.assertIn(token, text)
        self.assertNotIn("private", text)

    def test_qualification_in_a_separate_sentence_cannot_be_ignored(self):
        body = ("All 4 tests passed. This is not correct.\n- Branch `work/topic`.\nDo not publish.")
        text = self.checked("job", self.finish("job", body))
        self.assertNotIn("passed", text)

    def test_limit_with_prior_revision_keeps_reason_and_restriction(self):
        body = ru("R9 {passed_all} 3 {checks}. {Branch} work/job {ready_with} 16 {days}.\n"
                  "| `days` | 7 → 16 {days}. {Limit_met} R9, {superseding} R8. {Requested} 20 {few_days} {over_limit}. "
                  "|\n"
                  "{Not_performed_by_task}.")
        text = self.checked("job", self.finish("job", body))
        for token in (ru("{all} 3 {checks}"), "7 → 16", ru("{superseding} R8"), ru("{over_limit}"), ru("{not_performed}")):
            self.assertIn(token, text)

    def test_review_excludes_wait_recorded_before_acceptance_and_unproven_read(self):
        mid = self.ev("turn.result", "job", src="host", text="Job complete.") + "x1"
        self.trail()
        self.input(mid)
        self.ev("session.waiting", "desk", text="QA awaits acceptance of the report.", **by("desk"))
        raw = "Report accepted. QA received inputs for a separate check. Awaiting a report."
        text = self.checked("desk", self.finish("desk", raw))
        self.assertIn("Report accepted.", text)
        self.assertIn("Awaiting a report.", text)
        self.assertNotIn("received inputs", text)
        self.assertNotIn("awaits acceptance", text)

    def test_preceding_version_validates_its_own_excerpt_on_replay(self):
        action = self.finish("job", ru("R5 {ready}, {retention_set} 16 {days}, {all} {three} {checks_passed}.\n"
                                       "- {Branch} `work/topic`.\n"
                                       "{Merge_forbidden}."))
        events = list(self.events)
        tags = dict(events[0]["data"])
        tags.pop("report_facts", None)
        events[0] = dict(events[0], data=tags)
        st, actions, why = reducer.reduce(reducer.replay(events[:-1]), events[-1])
        self.assertFalse(why)
        old, = [a["prepared"] for a in actions if a["do"] == "recap"]
        self.assertNotIn(ru("{checks_passed}"), old)
        self.assertIn(ru("{checks_passed}"), action["prepared"])
        data = dict(by="codex", text=old, recap_of=action["recap_of"])
        self.assertTrue(reducer.current_recap(st, "job", data, events[-1]["ts"]))
        self.assertFalse(reducer.current_recap(self.st, "job", data, events[-1]["ts"]))
