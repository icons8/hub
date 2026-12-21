"""Provider accounting over a buffered host, a journal copy and the real CLI parser."""
import tests  # noqa: F401
import contextlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import codexmodel, journal, perms, reducer, usage
from core.daemon import Hub
from hosts import codex_life
from tests import test_task_mail as mail
from tests import test_service_facts as services
from tests.test_codex_items import bare_host, note, turn_completed, turn_started


def update(thread="P", turn="T", number=1, cached=6):
    last = {"inputTokens": 10, "outputTokens": 2, "reasoningOutputTokens": 1}
    if cached is not None:
        last["cachedInputTokens"] = cached
    usage_data = {"last": last, "total": {k: v * number for k, v in last.items()}}
    return note("thread/tokenUsage/updated", thread, turnId=turn, tokenUsage=usage_data)


def events(*packets):
    host, proc, _ = bare_host()
    proc.model = "test-model"
    return [(kind, data) for p in packets for kind, _, data in host._line("maps", p)
            if kind in ("turn.result", "codex.spent")]


class Provider(unittest.TestCase):
    def test_public_start_only_keeps_the_legacy_totals(self):
        meter = usage.ProviderUsage(enabled=False)
        params = update()["params"]
        self.assertEqual(meter.add(params, "P", "T"), (10, 2))
        self.assertEqual(meter.add(params, "P", "T"), (10, 2))
        self.assertEqual(meter.take(), {})
        self.assertEqual(meter.service(), {})

    def test_partial_identity_retains_the_legacy_total_once_without_guessing_a_breakdown(self):
        incomplete = update()
        del incomplete["params"]["turnId"]
        (_, result), = events(turn_started("T"), incomplete, incomplete, turn_completed("T"))
        self.assertEqual((result["tokens_in"], result["tokens_out"]), (10, 2))
        self.assertNotIn("provider_usage", result)

    def test_a_placeholder_total_does_not_drop_the_old_service_accounting(self):
        readings = [update(), update()]
        for rpc, tin, tout in zip(readings, (9000, 600), (30, 10)):
            rpc["params"]["tokenUsage"] = dict(last=dict(inputTokens=tin, outputTokens=tout),
                                                total=dict(inputTokens=0, outputTokens=0))
        (_, result), = events(turn_started("T"), *readings, turn_completed("T"))
        self.assertEqual((result["tokens_in"], result["tokens_out"]), (9600, 40))
        self.assertIsNone(result["provider_usage"][0]["calls"])

    def test_equal_calls_count_but_rpc_replay_and_other_methods_do_not(self):
        packets = [turn_started("T"), update(), update(), update(number=2), update(),
                   note("rawResponse/completed", turnId="T", responseId="x", usage={"inputTokens": 99}),
                   update(turn="previous", number=3), turn_completed("T"), turn_completed("T")]
        (kind, data), = events(*packets)
        self.assertEqual((kind, data["tokens_in"], data["tokens_out"]), ("turn.result", 20, 4))
        self.assertEqual(data.get("provider_usage"), [
            dict(thread="P", turn="T", calls=2, input=20, cached=12, output=4)])

    def test_child_crossing_the_end_of_the_turn_is_split_once(self):
        (_, root), (kind, tail) = events(turn_started("T"), turn_started("U", "C"), update(),
                                         update("C", "U"), turn_completed("T"), update("C", "U"),
                                         update("C", "U", 2), turn_completed("U", "C"))
        self.assertEqual((root["tokens_in"], kind, tail["tokens_in"]), (20, "codex.spent", 10))
        self.assertEqual(len(root.get("provider_usage", [])), 2)
        self.assertEqual(tail["provider_usage"][0]["parent"], "T")
        self.assertEqual(tail["provider_usage"][0]["turn"], "U")

    def test_unknown_cache_and_unidentified_repeats_are_not_measured_zero(self):
        ambiguous = update(turn="U")
        del ambiguous["params"]["tokenUsage"]["total"]
        (_, first), (_, second) = events(turn_started("T"), update(cached=None), turn_completed("T"),
                                        turn_started("U"), ambiguous, ambiguous, turn_completed("U"))
        self.assertIsNone(first["provider_usage"][0]["cached"])
        self.assertIsNone(second["provider_usage"][0]["calls"])

    def test_unrecognized_cumulative_reading_cannot_interrupt_the_turn(self):
        packet = update()
        packet["params"]["tokenUsage"]["total"] = 12
        (_, result), = events(turn_started("T"), packet, turn_completed("T"))
        self.assertEqual((result["tokens_in"], result["tokens_out"]), (10, 2))
        self.assertIsNone(result["provider_usage"][0]["calls"])

    def test_an_unrelated_thread_and_a_late_child_reading_cannot_charge_the_session(self):
        (_, result), = events(turn_started("T"), update("other", "x"), turn_started("U", "C"),
                              update("C", "U"), turn_completed("U", "C"), update("C", "U", 2),
                              update(), turn_completed("T"))
        self.assertEqual((result["tokens_in"], result["tokens_out"]), (20, 4))

    def test_counter_gap_is_not_an_exact_count_and_a_new_turn_is_not_a_replay(self):
        (_, first), (_, second) = events(turn_started("T"), update(), update(number=3), turn_completed("T"),
                                        turn_started("U"), update(turn="U"), turn_completed("U"))
        self.assertIsNone(first["provider_usage"][0]["calls"])
        self.assertIsNone(second["provider_usage"][0]["calls"])

    def test_idle_child_settles_into_the_next_turn_only_once(self):
        (_, first), (_, second) = events(turn_started("T"), turn_started("U", "C"), update(), turn_completed("T"),
                                        update("C", "U"), turn_started("V"), update("C", "U", 2),
                                        turn_completed("U", "C"), update(turn="V", number=2), turn_completed("V"))
        self.assertEqual((first["tokens_in"], second["tokens_in"]), (10, 30))
        child, = [r for r in second["provider_usage"] if "parent" in r]
        self.assertEqual((child["calls"], child["parent"], child["cached"]), (2, "T", 12))


class Attribution(mail.Fixture):
    def test_a_task_riding_with_an_unrelated_owner_input_does_not_get_the_whole_turn(self):
        self.begin(**services.FEATURES, usage_detail=1)
        self.launch()
        self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.ev("turn.result", "desk", text="Awaiting review.")
        mid = self.post("question", "Approve release?", within=60)
        self.input(mid, read=False)
        owner = self.ev("message.received", to="desk", owner=True, channel="web", text="Other request")
        self.ev("turn.started", "desk", src="host", codex_turn="T", marker=owner, also=[mid])
        self.assertEqual(usage.scope(self.st, "desk", "T")["tasks"], [])

    def test_task_mail_and_result_in_the_real_journal_have_one_task_and_recipient(self):
        self.begin(**services.FEATURES, coord_decisions=1, usage_detail=1)
        self.launch()
        self.input(self.assign())
        self.attempt = self.st["delegations"][self.did]["attempt_seq"]
        self.ev("turn.result", "desk", text="Awaiting review.")
        mid = self.post("question", "Approve release?", within=60)
        self.input(mid, read=False)
        self.ev("turn.started", "desk", src="host", codex_turn="T", marker=mid)
        self.ev("turn.stopped", "desk", src="host", codex_turn="T")
        previous = reducer.copy_state(self.st)
        hub = Hub.__new__(Hub)
        hub.state, hub.spare_of = self.st, None
        hub.journal = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        # A multi-line write marks a rejected fact paired with its rejection.
        for event in self.events:
            hub.journal.write(event)
        hub.journal.seq = self.st["seq"]
        hub.state_dir, hub.clock = self.dir, lambda: self.events[-1]["ts"] + 1
        hub.corewrite, hub.modules = mock.Mock(), mock.Mock()
        hub.corewrite.on.return_value = False
        hub.snapshot_due = hub.state_due = lambda: False
        hub.pulse = lambda: None
        actions = []
        hub.execute = actions.append
        (_, data), = events(turn_started("T"), update(), turn_completed("T"))
        hub.record("turn.result", "desk", data, src="host")
        self.assertEqual(usage.details(self.dir, self.did)["totals"]["total"], 12)
        self.assertEqual(hub.state, reducer.replay(journal.read(hub.journal.path)))
        self.assertEqual(hub.state["messages"][mid]["session"], "desk")
        self.assertEqual(hub.state["mail_due"][mid], previous["messages"][mid]["created"] + 60)
        self.assertEqual(hub.state["messages"][mid]["mail_sessions"], previous["messages"][mid]["mail_sessions"])
        self.assertNotIn("usage_input", hub.state["sessions"]["desk"])
        baseline = {**self.events[0], "data": {**self.events[0]["data"], "usage_detail": 0}}
        legacy = reducer.replay([baseline, *self.events[1:]])
        _, old_actions, why = reducer.reduce(legacy, dict(seq=legacy["seq"] + 1, ts=hub.clock(), type="turn.result",
                                                         src="host", entity="desk", data=data))
        self.assertFalse(why)
        self.assertEqual(actions, old_actions)

    def test_source_is_the_first_input_and_snapshot_cannot_resurrect_a_task(self):
        self.begin(version=3, coord_actions=1, coord_dispatch=1, coord_mail=1, usage_detail=1)
        self.launch()
        marker = self.assign()
        self.input(marker, read=False)
        self.ev("turn.started", "job", src="host", codex_turn="T", marker=marker)
        self.ev("turn.started", "job", src="host", codex_turn="T")
        self.snapshot()
        self.assertEqual(self.st, reducer.replay(self.events))
        scope = usage.scope(self.st, "job", "T")
        self.assertEqual((scope["source"], scope["role"], scope["tasks"]), ("coordination", "executor", [self.did]))
        self.assertFalse(usage.scope(self.st, "job", "wrong"))
        self.st["started_seq"] += 1
        self.assertFalse(usage.scope(self.st, "job", "T"))
        self.ev("core.started")
        self.assertFalse(usage.scope(self.st, "job", "T"))

    def test_owner_background_and_mixed_tasks(self):
        self.begin(version=3, coord_actions=1, usage_detail=1)
        self.ev("turn.started", "worker", src="host", codex_turn="background", notice={"ended": ["a"]})
        self.assertEqual(usage.scope(self.st, "worker", "background")["source"], "background")
        self.ev("turn.result", "worker", text="done")
        mid = self.ev("message.received", to="worker", owner=True, channel="web", text="review")
        self.ev("turn.started", "worker", src="host", marker=mid, codex_turn="O")
        self.st["sessions"]["worker"].update(also_tasks=["d2"], delegation="d3")
        scope = usage.scope(self.st, "worker", "O")
        self.assertEqual(scope["source"], "owner")
        self.assertFalse(scope["tasks"])

    def test_core_advertises_the_version(self):
        hub = Hub.__new__(Hub)
        hub.host, hub.app_release = None, lambda: None
        hub.config = {"coordination_efficiency": True}
        self.assertEqual(hub.started_data().get("usage_detail"), 1)

    def test_only_result_based_watch_and_recap_calls_get_the_result_number(self):
        services.Monitor.prepare(self)
        self.ev("turn.stopped", "worker", src="host")
        self.ev("turn.result", "worker", src="host", turns=1, engine="codex", text=services.REPORT)
        w = services.Monitor.monitor(self, self.events)
        triggers = []

        def capture(*args, **kwargs):
            triggers.append(usage.ProviderUsage().service().get("usage_of"))
            return {}

        w.needs = capture
        w.owner_needed(self.events[-1]["ts"] + 1)
        host, _, _ = services.buffered()
        host.state_dir = self.dir
        with mock.patch.object(codexmodel, "ask", side_effect=capture):
            codex_life._recap(host, "desk", "review", {"recap_of": 33})
        capture()
        self.assertEqual(triggers, [self.events[-1]["seq"], 33, None])


class Report(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)
        self.live = self.path / "journal.jsonl"

    def write(self, records, path=None):
        (path or self.live).write_text("".join(journal._line(x) for x in records), encoding="utf-8")

    def turn(self, seq=2):
        (_, data), = events(turn_started("T"), update(), turn_completed("T"))
        data.update(text="private answer", command="private command",
                    usage_scope=dict(source="owner", role="agent", tasks=["d9", "d3"]))
        return dict(seq=seq, ts=100, type="turn.result", entity="maps", src="host", data=data)

    def test_detail_reads_compressed_archive_with_an_overlapping_live_tail(self):
        import gzip
        archive = self.path / journal.ARCHIVE
        archive.mkdir()
        service = dict(seq=4, ts=101, type="codex.spent", entity="codex:recap", src="model",
                       data=dict(tokens_in=5, tokens_out=2, usage_of=2,
                                 provider_usage=[dict(thread="S", turn="Z", calls=1, input=5, cached=0, output=2)]))
        with gzip.open(archive / "journal-1-4.jsonl.gz", "wt", encoding="utf-8") as f:
            f.write(journal._line(self.turn()) + journal._line(service))
        self.write([service])
        self.assertEqual(usage.details(str(self.path), "d9")["totals"],
                         dict(input=15, cached=6, output=4, total=19, calls=2))

    def test_rotated_repeated_rejected_and_separate_service(self):
        initial = self.turn()
        archive = self.path / journal.ARCHIVE
        archive.mkdir()
        self.write([initial], archive / "journal-1-2.jsonl")
        detail = dict(thread="S", turn="Z", calls=1, input=5, cached=0, output=2)
        service = dict(seq=4, ts=101, type="codex.spent", entity="codex:recap", src="model",
                       data=dict(tokens_in=5, tokens_out=2, provider_usage=[detail], usage_of=2))
        other = dict(service, seq=6, entity="codex:watch", data=dict(service["data"], usage_of=999,
                     provider_usage=[dict(detail, thread="other")]))
        self.write([initial, self.turn(3), service, dict(service, seq=5), other, dict(other, seq=7,
                    data=dict(tokens_in=700, tokens_out=1)), dict(seq=8, type="core.rejected", data={"of": 7})])
        report = usage.details(str(self.path))
        self.assertEqual(report["totals"], dict(input=20, cached=6, output=6, total=26, calls=3))
        self.assertEqual(report["sources"]["service"]["calls"], 2)
        self.assertEqual(report["services"]["watch"]["total"], 7)
        self.assertEqual(report["roles"]["agent"]["total"], 12)
        self.assertEqual(report["tasks"]["d9"]["total"], 19)
        self.assertEqual(report["tasks"]["d3"]["total"], 19)
        self.assertEqual(report["threads"]["P"]["total"], 12)
        self.assertEqual(usage.details(str(self.path), "d9")["totals"]["total"], 19)
        self.assertNotIn("private", json.dumps(report))
        self.assertFalse(list(archive.glob("*.usage.json")))

    def test_old_facts_keep_the_old_statistics_without_inventing_a_breakdown(self):
        data = dict(tokens_in=100, tokens_out=5, engine="codex", text="private")
        self.write([dict(seq=1, ts=100, type="turn.result", entity="maps", src="host", data=data)])
        before = usage.report(str(self.path), now=110)
        out = usage.details(str(self.path))
        self.assertEqual(out["totals"], dict(input=100, cached=None, output=5, total=105, calls=None))
        self.assertEqual(out["sources"]["unknown"]["total"], 105)
        self.assertEqual(usage.report(str(self.path), now=110), before)
        self.assertNotIn("private", json.dumps(out))

    def test_mixed_coverage_still_shows_known_calls_and_cache(self):
        old = dict(seq=1, ts=100, type="codex.spent", entity="codex:watch", src="model",
                   data={"tokens_in": 20, "tokens_out": 4})
        self.write([old, self.turn()])
        out = usage.details(str(self.path))
        self.assertIsNone(out["totals"]["calls"])
        self.assertEqual(out["known"], dict(calls=1, input=30, output=6, cached=6, total=36))
        self.assertIsNone(usage.details(str(self.path), "d888")["totals"]["total"])

    def test_no_reading_is_unknown_and_invalid_cache_is_not_an_additional_cost(self):
        first = self.turn()
        first["data"]["provider_usage"][0]["cached"] = 20
        empty = dict(first, seq=3, data=dict(tokens_in=0, tokens_out=0, engine="codex", codex_turn="new"))
        self.write([first, empty])
        report = usage.details(str(self.path))
        self.assertEqual(report["known"]["total"], 12)
        self.assertIsNone(report["totals"]["total"])
        self.assertIsNone(report["known"]["cached"])

    def test_two_parts_of_a_child_keep_the_launching_task_and_not_the_next_one(self):
        (_, a), (_, b) = events(turn_started("T"), turn_started("U", "C"), update(), update("C", "U"),
                               turn_completed("T"), turn_started("V"), update("C", "U", 2),
                               turn_completed("U", "C"), update(turn="V", number=2), turn_completed("V"))
        self.write([dict(seq=i, ts=100, type="turn.result", entity="maps", src="host",
                         data=dict(data, usage_scope=dict(source="owner", role="agent", tasks=[f"d{i}"])))
                    for i, data in enumerate((a, b), 1)])
        out = usage.details(str(self.path))
        self.assertEqual((out["tasks"]["d1"]["total"], out["tasks"]["d2"]["total"]), (36, 12))
        self.assertEqual(out["roles"]["subagent"]["calls"], 2)
        self.assertEqual(len(out["turns"]), 3)

    def test_duplicate_provider_completion_does_not_change_role_or_count_twice(self):
        fact = self.turn()
        self.write([fact, dict(fact, seq=3, entity="renamed"), dict(fact, seq=4, type="codex.spent",
                                                                   entity="codex:watch", src="model")])
        report = usage.details(str(self.path))
        self.assertEqual(report["totals"]["calls"], 1)
        self.assertEqual(report["roles"], {"agent": report["totals"]})

    def test_unknown_detail_format_keeps_aggregate_without_inventing_a_recipient(self):
        fact = self.turn()
        fact["data"].update(usage_scope="unknown", provider_usage=[None])
        self.write([fact])
        report = usage.details(str(self.path))
        self.assertEqual(report["totals"], dict(input=10, output=2, total=12, calls=None, cached=None))
        self.assertEqual(report["sources"]["unknown"]["total"], 12)
        self.assertFalse(report["tasks"])

    def test_completion_repeated_across_upgrade_has_only_one_cost(self):
        old = self.turn()
        old["data"].pop("provider_usage")
        for pair in ([old, self.turn(3)], [self.turn(1), old]):
            self.write(pair)
            self.assertEqual(usage.details(str(self.path))["totals"]["total"], 12)

    def test_cli_is_local_terminal_only_and_neighbouring_branches_still_work(self):
        self.write([self.turn()])
        env = dict(HUB_STATE_DIR=str(self.path), HUB_CONFIG_DIR=str(self.path), HUB_NO_MODEL="1",
                   HUB_SESSION="", HUB_MODULE="", HUB_EXTENSION="")
        with mock.patch.dict(os.environ, env), mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.object(platforms.current, "utf8_mode"), mock.patch.object(perms, "private"), \
                mock.patch("subprocess.Popen", side_effect=AssertionError("unexpected client")):
            main = runpy.run_path(str(Path(__file__).parents[1] / "bin" / "hub"))["main"]
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                main(["usage", "d9"])
            self.assertEqual(json.loads(out.getvalue())["totals"]["total"], 12)
            with contextlib.redirect_stdout(io.StringIO()):
                main(["status", "--json"])
                main(["usage", "--help"])
            for args in (["usage", "d0"], ["usage", "d1", "d2"]):
                with self.assertRaises(SystemExit):
                    main(args)
            for key in ("ME", "OUTSIDER"):
                with mock.patch.dict(main.__globals__, {key: "x"}), self.assertRaises(SystemExit):
                    main(["usage"])

    def test_service_records_only_numeric_usage_and_trigger_on_its_existing_fact(self):
        meter = usage.ProviderUsage()
        params = update("S", "Z")["params"]
        for _ in range(2):
            meter.add(params, "S", "Z")
        with usage.trigger(42):
            codexmodel._spent(str(self.path), "watch", "m", (10, 2), meter)
        (file,) = (self.path / "spool").glob("*.json")
        data = json.loads(file.read_text(encoding="utf-8"))["data"]
        self.assertEqual(data["usage_of"], 42)
        self.assertEqual(data["provider_usage"], [dict(thread="S", turn="Z", calls=1, input=10, cached=6, output=2)])
