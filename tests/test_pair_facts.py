"""The original Codex envelope and a real assignment in the in-memory reducer."""
from copy import deepcopy
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import tests  # noqa: F401
from core import executors, modelrecap, reducer
from core.daemon import Hub
from tests import test_task_mail as mail
from tests.test_core_notices import OWNER, by
from tests.test_model_pair import start, pair, incoming, event, answer, result
from tests.test_task_flow import INFO, PLAN, PROOF, TIP
from tests.fakes.lang import report_ru as ru

BRANCH = "topic/検査-42"
FULL = f"Updated `options.toml`, branch `{BRANCH}`.\nCommit `{TIP}`. Checked `tests=12` and `files=2`.\nDo not release."
SHORT = f"Branch {BRANCH} at {TIP}. Checked tests=12 and files=2 in options.toml. Release forbidden."


def terminal(full, short, sid="s"):
    host, _, calls = start(sid=sid)
    incoming(host, calls)
    item = answer(pair(calls, full, short))
    event(host, "item/completed", item=item)
    response = result(event(host, "turn/completed",
                            turn=dict(id="T", items=[item], status="completed", itemsView="summary")))
    assert response["text"] == full
    return response


class Transport(unittest.TestCase):
    def test_non_ascii_punctuation_cannot_hide_a_long_unknown_identifier(self):
        for token in ("e" * 40 + "。", "v" * 42 + "…", "校" + "0a" * 22, "a" * 64 + "！"):
            with self.subTest(token=token):
                self.assertNotIn("model_recap", terminal("No such value.", ru("{Stated} {token}", token=token)))
        raw = terminal(FULL, f"更新 {BRANCH}、 {TIP}。")
        self.assertIn("model_recap", raw)

    def test_literal_names_in_other_scripts_and_a_full_commit_from_the_answer(self):
        for short in (SHORT, f"El cambio {BRANCH} está listo. No distribuir.",
                      "检查完成，文件 `options.toml` 已更新。", ru("{In} `options.toml` {verified} `tests=12`. {Release_forbidden}.")):
            with self.subTest(short=short):
                data = terminal(FULL, short)
                self.assertEqual(data.get("model_recap", {}).get("summary"), short)

    def test_commands_credentials_private_locations_and_spoofed_substrings(self):
        for token in ("../private", "/users/me", "C:\\folder", ".private/key", "host:/tmp",
                      "https://example.invalid", "host:pass@location", "foo/.env", "bad//path",
                      "a/../b", "x:secret", "a/b?query", "login=person@example.invalid",
                      "token=abc123", "key=15625364", "n=1234567890", "y=" + "a"*48,
                      "path/name;foo", "a/script.sh&&go", "a/b|c", "a/b#1234", "a/\u202etxt"):
            with self.subTest(token=token):
                data = terminal(f"Value `{token}` verified.", f"Review {token} before proceeding.")
                self.assertNotIn("model_recap", data)
        for actual, forged in (("x/" + BRANCH, BRANCH), (BRANCH + "-old", BRANCH), ("z"+TIP, TIP),
                               ("."+TIP, TIP), (TIP[:-1]+"e", TIP), ("notests=12", "tests=12"),
                               ("tests=120", "tests=12"), ("dir/options.toml", "`options.toml`")):
            with self.subTest(actual=actual, forged=forged):
                data = terminal(f"Value `{actual}` verified.", f"Check {forged} before proceeding.")
                self.assertNotIn("model_recap", data)


class Facts(mail.Fixture):
    def captured(self, state, data):
        hub = Hub.__new__(Hub)
        hub.state, hub.snapshot_due, hub.clock = state, lambda: False, lambda: 1000
        hub.journal = Mock()
        hub.journal.event.side_effect = StopIteration
        with patch("core.usage.scope", return_value=None), self.assertRaises(StopIteration):
            hub.record("turn.result", "job", data, src="host")
        return hub.journal.event.call_args.args[2]

    def report(self, full=FULL, short=SHORT, old=False):
        h, _, _ = start()
        flags = Hub.started_data(SimpleNamespace(config={"coordination_efficiency": True}, host=h, app_release=lambda: None))
        if old:
            flags.pop("pair_literals", None)
        self.ev("core.started", **flags)
        self.ev("engines.set", channel="core", main="codex", allowed=["codex"])
        self.ev("session.requested", "desk", cwd="/w", session_id="s-desk", kind="hub", **OWNER)
        self.ev("session.started", "desk")
        mid = self.ev("message.received", to="desk", text="Review.", **OWNER)
        self.ev("turn.started", "desk", marker=mid)
        self.ev("task.flow_requested", "job", task="review", **by("desk"), **PLAN)
        self.ev("task.run_ready", "job", channel="core")
        for kind, name, data in executors.events_for(self.st, "job", self.st["runs"]["job"], INFO["path"],
                                                     dict(INFO, branch=BRANCH)):
            mid = self.ev(kind, name, **data)
        self.did = "d" + mid[1:]
        self.ev("session.started", "job")
        self.ev("turn.started", "job", src="host", marker=mid, codex_turn="T", recap_thread="root")
        self.ev("turn.result", "desk", text="Awaiting the check.")
        sid = self.st["sessions"]["job"]["session_id"]
        attempt = self.st["delegations"][self.did]["attempt_seq"]
        for key, arg, value in (("tests", "unit", 12), ("result", "", {"files": 2})):
            self.ev("turn.tool", "job", src="host", id=key, name="Read", input={})
            self.ev("task.output", self.did, key=key, input=arg, value=value, proof=PROOF,
                    attempt=attempt, sid=sid, **by("job"))
        data = terminal(full, short, sid)
        self.ev("turn.stopped", "job", src="host", codex_turn="T")
        self.ev("turn.result", "job", src="host", **data)
        self.seq = self.st["seq"]
        act, = [a for a in self.actions if a["do"] == "recap"]
        self.assertNotIn(short, act["prepared"])
        self.pub = dict(by="codex", text=act["prepared"], recap_of=self.seq)
        self.assertTrue(reducer.current_recap(self.st, "job", self.pub, 2000))
        self.before = deepcopy(self.st)
        self.ev("session.recap", "job", src="host", **self.pub)
        self.assertNotIn(short, str(self.st["sessions"]["job"]["away"]))
        self.ev("core.task_checked", self.did, report=self.seq, proof=PROOF)
        self.ev("turn.started", "desk", marker=f"m{self.seq}x1")
        self.assertEqual(self.st, reducer.replay(self.events))

    def view(self, who="desk"):
        return modelrecap.preview(self.st, "job", (who, False))

    def test_private_summary_needs_this_exact_copy_and_attempt_on_display(self):
        self.report()
        self.assertTrue(self.view())
        self.assertIn(SHORT, self.view()[-1])
        self.assertFalse(self.view("outsider"))
        self.snapshot()
        self.assertIn(SHORT, self.view(None)[-1])
        self.st["sessions"]["job"]["worktree"]["branch"] = "topic/other"
        self.assertFalse(self.view())
        self.before["sessions"]["job"]["worktree"]["branch"] = "topic/other"
        self.assertFalse(reducer.current_recap(self.before, "job", self.pub, 2000))

    def test_bad_evidence_never_records_a_path_or_an_unrelated_long_value_as_recap(self):
        self.report()
        before = reducer.replay(self.events[:self.seq-1])
        data = self.events[self.seq-1]["data"]
        self.assertIn("model_recap", self.captured(before, data))
        for token in ("archive/client", "a" * 40, "files=77"):
            raw = terminal(f"Source `{token}`.", f"Review {token} first.", data["model_recap"]["sid"])
            self.assertNotIn("model_recap", self.captured(before, raw))
        before["sessions"]["job"]["worktree"]["branch"] = "topic/other"
        self.assertNotIn("model_recap", self.captured(before, data))

    def test_no_trailing_dots_or_masked_technical_words(self):
        self.report(full=FULL + " Names: branch/path.", short="Caution: branch/path...")
        data = self.events[self.seq-1]["data"]
        self.assertNotIn("model_recap", data)

    def test_legacy_or_forged_refs_do_not_gain_the_new_view(self):
        self.report(old=True)
        self.assertFalse(self.view())
        for literal in ("archive/client", "a"*40, "files=77", "code=654", "other/value", "tests=15"):
            with self.subTest(literal=literal):
                self.setUp()
                self.report(f"Source is `{literal}`.", f"Review {literal} first.")
                self.assertFalse(self.view())
                self.assertFalse(self.view(None))
