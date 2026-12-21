"""What a session is waiting for (owner decision 2026-10-03: directions end only on the owner's say-so, but if there is
something to do they must signal that they are waiting for something; a "free" label on all of them says nothing useful).
The session itself reports the fact `hub waiting "<whom/what>"` (session.waiting); the page shows it instead of
"free", with the time since. Another session does not say it for her; the hub and the owner can."""
import tests  # noqa: F401 — hide the machine's settings
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import platforms
from core import notices

from core import forms, journal, reducer, spool, views

OWNER = {"channel": "cli", "owner": True}
HUB = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "bin", "hub")


class Waiting(unittest.TestCase):
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        self.ev("session.requested", "maps", cwd="/g", session_id="s-g", **OWNER)
        self.ev("session.requested", "other", cwd="/o", session_id="s-o", **OWNER)

    def ev(self, type, entity=None, ts=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": ts or 100 + self.seq, "type": type,
                                                   "entity": entity, "data": data})
        return why

    def mine(self, **who):
        return {"channel": "session", "owner": False, **who}

    def test_session_says_what_it_waits_for_and_clears_it(self):
        self.assertIsNone(self.ev("session.waiting", "maps", ts=500, text="a reply from support on ticket 42", **self.mine(sender="maps")))
        self.assertEqual(self.st["sessions"]["maps"]["waiting"], {"text": "a reply from support on ticket 42", "ts": 500})
        self.assertIsNone(self.ev("session.waiting", "maps", clear=True, **self.mine(sender="maps")))
        self.assertNotIn("waiting", self.st["sessions"]["maps"])

    def test_only_the_session_itself_or_hub_or_owner(self):
        self.assertIsNotNone(self.ev("session.waiting", "maps", text="x", **self.mine(sender="other")))
        self.assertIsNone(self.ev("session.waiting", "maps", text="the hub knows", **self.mine(sender="hub")))
        self.assertIsNone(self.ev("session.waiting", "maps", text="the owner knows", **OWNER))
        self.assertIsNotNone(self.ev("session.waiting", "maps", text="", **OWNER))      # empty is not a fact
        self.assertIsNotNone(self.ev("session.waiting", "nobody", text="x", **OWNER))

    def test_a_message_after_the_label_makes_it_stale_and_saying_it_again_freshens_it(self):
        # 2026-10-13 (issue #118): the label is the session's word on why she is free; if someone wrote to her after it
        # (the owner, another
        # session) the word is stale (snapshot: waited, the page shows a gray "waited: ... until"), it is not erased.
        # The fact is the
        # message itself: whether she read it in a turn, by insertion or not yet does not matter
        maps = lambda: self.st["sessions"]["maps"]
        self.ev("session.waiting", "maps", ts=210, text="MR review", **self.mine(sender="maps"))
        self.ev("turn.started", "maps", ts=230)                         # the end of background work: a turn without the word
        self.ev("turn.result", "maps", ts=235, text="still waiting", turns=1)
        self.assertNotIn("stale", maps()["waiting"])
        for who in (OWNER, self.mine(sender="other")):
            self.ev("session.waiting", "maps", ts=240, text="MR review", **self.mine(sender="maps"))
            self.assertIsNone(self.ev("message.received", None, ts=300, to="maps", text="word", **who))
            self.assertEqual(maps()["waiting"], {"text": "MR review", "ts": 240, "stale": 300}, who)
            self.assertIsNone(reducer.tools.waiting_now(maps()))
            self.ev("message.received", None, ts=320, to="maps", text="more", **who)
            self.assertEqual(maps()["waiting"]["stale"], 300)           # the staleness time is the first one
        self.ev("session.waiting", "maps", ts=410, text="MR review", **self.mine(sender="maps"))
        self.assertEqual(maps()["waiting"], {"text": "MR review", "ts": 410})

    def test_a_message_redirected_from_a_sleeping_executor_stales_the_receivers_label(self):
        # review 2026-10-14: a message to a sleeping executor that handed in goes to the one who brought it up; the
        # label of the
        # recipient goes stale, not the executor's, who did not see the message
        self.ev("session.waiting", "maps", ts=210, text="MR review", **self.mine(sender="maps"))
        self.ev("session.waiting", "other", ts=211, text="the client's reply", **self.mine(sender="other"))
        self.st["sessions"]["maps"].update(role="executor", raised_by="other", state="retired")
        self.assertTrue(reducer.executors.dormant(self.st["sessions"]["maps"]))
        reducer.new_message(self.st, "m903", "maps", "how is it going?", 300, origin=forms.ORIGIN_HUB)
        self.assertEqual(self.st["messages"]["m903"]["session"], "other")
        self.assertNotIn("stale", self.st["sessions"]["maps"]["waiting"])
        self.assertEqual(self.st["sessions"]["other"]["waiting"]["stale"], 300)

    def test_a_message_redirected_to_a_sleeping_raiser_wakes_the_raiser_not_the_executor(self):
        # review 2026-10-14: a letter to a sleeping executor that handed in goes to the one who brought it up; if he
        # sleeps too, wake him, not the executor
        self.st["sessions"]["maps"].update(role="executor", raised_by="other", state="retired")
        self.st["sessions"]["other"]["state"] = "asleep"
        reducer.new_message(self.st, "m904", "maps", "how is it going?", 300, origin=forms.ORIGIN_HUB)
        self.assertEqual((self.st["_wake"], self.st["sessions"]["maps"]["state"], self.st["sessions"]["other"]["state"]),
                         (["other"], "retired", "starting"))

    def test_core_and_schedule_messages_do_not_make_it_stale(self):
        # a core reminder, the continuation of an interrupted turn, a `hub wait` check are not a new word
        self.ev("session.waiting", "maps", ts=210, text="MR review", **self.mine(sender="maps"))
        reducer.new_message(self.st, "m901", "maps", "check", 300, origin=forms.ORIGIN_CORE)
        reducer.new_message(self.st, "m902", "maps", "check", 300, origin=forms.ORIGIN_SCHEDULE, schedule="w1")
        self.assertNotIn("stale", self.st["sessions"]["maps"]["waiting"])

    def test_snapshot_gives_stale_label_as_waited(self):
        r = views.Reader()
        for i, (t, e, d) in enumerate([("session.requested", "maps", {"cwd": "/g", "session_id": "s-g", **OWNER}),
                                       ("session.waiting", "maps", {"text": "a review from a colleague", **OWNER})]):
            r.feed({"seq": i + 1, "ts": 100 + i, "type": t, "entity": e, "data": d})
        r.state["sessions"]["maps"]["waiting"]["stale"] = 150
        (s,) = [s for s in r.snapshot()["sessions"] if s["name"] == "maps"]
        self.assertIsNone(s["waiting"])
        self.assertEqual(s["waited"]["text"], "a review from a colleague")

    def test_snapshot_shows_it(self):
        r = views.Reader()
        for i, (t, e, d) in enumerate([("session.requested", "maps", {"cwd": "/g", "session_id": "s-g", **OWNER}),
                                       ("session.waiting", "maps", {"text": "a review from a colleague", **OWNER})]):
            r.feed({"seq": i + 1, "ts": 100 + i, "type": t, "entity": e, "data": d})
        (s,) = [s for s in r.snapshot()["sessions"] if s["name"] == "maps"]
        self.assertEqual(s["waiting"]["text"], "a review from a colleague")

    def test_cli_from_a_session(self):
        env = {**os.environ, "HUB_SESSION": "maps"}
        for args in (["waiting"], ["waiting", ""]):
            r = subprocess.run([sys.executable, HUB, *args], capture_output=True, text=True, env=env)
            self.assertNotEqual(r.returncode, 0, args)                                 # without text: a hint
        r = subprocess.run([sys.executable, HUB, "waiting", "reply", "Google"], capture_output=True, text=True,
                           env={**env, "HUB_CLI_WAIT": "0"})
        spool = os.path.join(os.environ["HUB_STATE_DIR"], "spool")
        items = []
        for n in sorted(os.listdir(spool)) if os.path.isdir(spool) else []:
            with open(os.path.join(spool, n)) as f:
                items.append(json.load(f))
            os.unlink(os.path.join(spool, n))
        got = [(i["type"], i["entity"], i["data"].get("text"), i["data"].get("sender")) for i in items
               if i["type"] == "session.waiting"]
        self.assertEqual(got, [("session.waiting", "maps", "reply Google", "maps")], r.stdout + r.stderr)

    def cli(self, me, *args):
        """`hub waiting ...` from the session me in a hub with the sessions hub (kind hub), maps and qa: what landed in the spool."""
        state = tempfile.mkdtemp(prefix="waiting-")
        self.addCleanup(shutil.rmtree, state, True)
        j = journal.Journal(os.path.join(state, "journal.jsonl"))
        j.append("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        for n in ("maps", "qa"):
            j.append("session.requested", n, {"cwd": "/" + n, "session_id": "s-" + n, **OWNER})
        env = {**os.environ, "HUB_STATE_DIR": state, "HUB_SESSION": me, "HUB_CLI_WAIT": "0"}
        r = subprocess.run([sys.executable, HUB, "waiting", *args], capture_output=True, text=True, env=env)
        return [(e["entity"], e["data"].get("clear"), e["data"].get("text"))
                for _, e in spool.take(os.path.join(state, "spool")) if e["type"] == "session.waiting"], r

    def test_the_hub_clears_another_sessions_waiting(self):
        # the hub's `hub waiting maps --clear` from its own session: the CLI took the name from HUB_SESSION, and the hub
        # itself got
        # "waiting: maps --clear" while maps kept its label
        got, r = self.cli("hub", "maps", "--clear")
        self.assertEqual(got, [("maps", True, None)], r.stdout + r.stderr)

    def test_a_session_naming_another_in_its_text_says_its_own_waiting(self):
        # the session name as the first word is her own words ("waiting: qa will recheck"), not a label for qa
        got, r = self.cli("maps", "qa", "rechecks", "stage")
        self.assertEqual(got, [("maps", None, "qa rechecks stage")], r.stdout + r.stderr)


class ActionWait(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="action-wait-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.j = journal.Journal(os.path.join(self.dir, "journal.jsonl"))
        self.st = reducer.empty()
        self.src = {"channel": "session", "sender": "desk", "owner": False}
        self.event("core.started", notice_delivery=2, run_delivery=1, fyi_delivery=1, coord_delivery=3, coord_actions=1)
        for name in ("desk", "worker"):
            self.event("session.requested", name, cwd="/w", session_id="s-" + name, **OWNER)
            self.event("session.started", name)
        self.event("turn.started", "desk")

    def event(self, event_type, name=None, **data):
        e = self.j.append(event_type, name, data)
        self.st, self.actions, reason = reducer.reduce(self.st, e)
        self.assertIsNone(reason, (event_type, reason))
        return e["seq"]

    def receipt(self, seq):
        return notices.receipt(self.st, "desk", seq)

    def test_one_event_registers_sending_and_waiting_before_even_an_immediate_reply(self):
        seq = self.event("message.received", to="worker", text="check the source", wait_for_reply="source check", **self.src)
        mid = f"m{seq}"
        self.assertEqual(self.st["sessions"]["desk"].get("waiting", {}).get("text"), "source check")
        self.assertEqual(self.st["messages"][mid]["text"], "check the source")
        self.assertIn("read unconfirmed", self.receipt(seq))
        self.event("host.done", "worker", do="type", attempt=1, message=mid, result="sent")
        self.assertIn("read unconfirmed", self.receipt(seq))
        read = self.event("turn.started", "worker", marker=mid)
        self.assertIn(f"read at #{read}", self.receipt(seq))
        self.event("turn.result", "worker", text="The independent source confirms this result.")
        self.assertIn("stale", self.st["sessions"]["desk"]["waiting"])
        self.assertEqual(len([m for m in self.st["messages"].values() if m.get("relay")]), 1)
        self.assertEqual(self.st, reducer.replay(journal.read(self.j.path)))

    def test_rejection_or_unrequested_action_cannot_arm_a_wait(self):
        self.event("message.received", to="worker", text="first", **self.src)
        for data in ({**self.src, "to": "gone"}, {**self.src, "to": "worker", "fyi": True},
                     {**self.src, "to": "worker", "schedule_job": "other"}, {**OWNER, "to": "worker"}):
            e = dict(type="message.received", seq=self.st["seq"]+1, ts=123, entity=None,
                     data=dict(text="test", wait_for_reply="worker", **data))
            st, actions, why = reducer.reduce(self.st, e)
            self.assertIsNotNone(why)
            self.assertFalse(actions)
            self.assertNotIn("waiting", st["sessions"]["desk"])
            self.assertEqual(st["messages"], self.st["messages"])

    def test_launch_accepted_before_assignment_and_before_read(self):
        seq = self.event("task.run_requested", "extra", task="review", wait_for_reply="review", **self.src)
        self.assertIn("ready", self.receipt(seq))
        self.assertNotIn("read at", self.receipt(seq))
        self.event("session.requested", "extra", raised_by="desk", executor=True, cwd="/w", session_id="e")
        task = self.event("delegation.created", session="extra", for_session="desk", context="review", **self.src)
        self.assertIn(f"d{task} working", self.receipt(seq))
        self.assertIn("read unconfirmed", self.receipt(seq))
        self.event("session.started", "extra")
        read = self.event("turn.started", "extra", marker=f"m{task}")
        self.assertIn(f"read at #{read}", self.receipt(seq))
        self.assertEqual(self.st, reducer.replay(journal.read(self.j.path)))

    def test_run_failure_does_not_leave_a_wait_or_cancel_a_newer_wait(self):
        for replaced in (False, True):
            name = "first" if not replaced else "second"
            self.event("task.run_requested", name, task="review", wait_for_reply="review", **self.src)
            self.assertIsNotNone(reducer.tools.waiting_now(self.st["sessions"]["desk"]))
            if replaced:
                self.event("session.waiting", "desk", text="different work", **self.src)
            self.event("task.run_failed", name, reason="unavailable")
            wait = reducer.tools.waiting_now(self.st["sessions"]["desk"])
            self.assertEqual(wait and wait["text"], "different work" if replaced else None)

    def test_new_task_has_an_exact_receipt_and_a_later_wait_supersedes_it(self):
        seq = self.event("delegation.created", session="worker", for_session="desk", context="review",
                         wait_for_reply="worker", **self.src)
        self.assertIn(f"d{seq} working", self.receipt(seq))
        self.assertIn("waiting recorded", self.receipt(seq))
        self.event("session.waiting", "desk", text="other work", **self.src)
        self.assertNotIn("waiting recorded", self.receipt(seq))

    def test_an_explicit_wait_for_one_letter_does_not_forward_an_unrelated_previous_reply(self):
        self.event("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.event("session.started", "other")
        old = self.event("message.received", to="other", text="unrelated observation", **self.src)
        self.event("turn.started", "other", marker=f"m{old}")
        seq = self.event("message.received", to="worker", text="check the source", wait_for_reply="source check", **self.src)
        self.event("turn.started", "worker", marker=f"m{seq}")
        self.event("turn.result", "other", text="another answer intended only for the record")
        self.assertFalse(any(m.get("relay") for m in self.st["messages"].values()))
        self.assertIn("waiting recorded", self.receipt(seq))
        self.event("turn.result", "worker", text="a result that needs review")
        self.assertEqual([m["text"] for m in self.st["messages"].values() if m.get("relay")],
                         ["a result that needs review"])

    def test_ordinary_receipts_and_fyi_need_a_real_read(self):
        for fyi in (False, True):
            seq = self.event("message.received", to="worker", text="explicit report", fyi=fyi, **self.src)
            mid = f"m{seq}"
            typed, = [a["message"] for a in self.actions if a["do"] == "type"]
            self.event("host.done", "worker", do="type", message=typed, result="sent", attempt=1)
            self.assertIn("read unconfirmed", notices.letter_receipt(self.st, mid))
            read = self.event("turn.started", "worker", marker=typed)
            self.assertIn(f"read at #{read}", notices.letter_receipt(self.st, mid))
            self.event("turn.result", "worker", text="done")
        self.assertNotIn("waiting", self.st["sessions"]["desk"])

    def test_wait_for_a_named_reply_survives_another_senders_update(self):
        self.event("session.requested", "other", cwd="/w", session_id="s-other", **OWNER)
        self.event("session.started", "other")
        seq = self.event("message.received", to="worker", text="check the source", wait_for_reply="source check", **self.src)
        self.event("turn.started", "worker", marker=f"m{seq}")
        self.event("message.received", to="desk", text="other update", **{**self.src, "sender": "other"})
        self.assertIn("waiting recorded", self.receipt(seq))
        self.event("turn.result", "worker", text="The independent source confirms this result.")
        self.assertEqual(len([m for m in self.st["messages"].values() if m.get("relay")]), 1)
        self.assertNotIn("waiting recorded", self.receipt(seq))

    def test_wait_for_second_assignment_survives_first_reply_from_same_session(self):
        first = self.event("delegation.created", session="worker", for_session="desk", context="first", **self.src)
        self.event("turn.started", "worker", marker=f"m{first}")
        second = self.event("delegation.created", session="worker", for_session="desk", context="second",
                            wait_for_reply="second", **self.src)
        self.event("turn.result", "worker", text="first report")
        self.assertIn("waiting recorded", self.receipt(second))
        self.event("turn.started", "worker", marker=f"m{second}")
        self.event("turn.result", "worker", text="second report")
        self.assertNotIn("waiting recorded", self.receipt(second))
        self.assertEqual(self.st["delegations"][f"d{first}"]["reply"], "first report")
        self.assertEqual(self.st["delegations"][f"d{second}"]["reply"], "second report")

    def test_explicit_hub_request_preserves_a_short_answer(self):
        self.event("session.requested", "chief", kind="hub", cwd="/w", session_id="s-chief", **OWNER)
        self.event("session.started", "chief")
        self.event("turn.started", "chief")
        seq = self.event("message.received", to="worker", text="which status?", wait_for_reply="verdict",
                         **{**self.src, "sender": "chief"})
        self.event("turn.started", "worker", marker=f"m{seq}")
        self.event("turn.result", "worker", text="blocked")
        self.assertEqual([(m["session"], m["text"]) for m in self.st["messages"].values() if m.get("relay")],
                         [("chief", "blocked")])

    def test_queued_launch_cancellation_expires_its_wait_only(self):
        self.event("task.queue_paused", **OWNER)
        seq = self.event("task.run_requested", "extra", task="review", wait_for_reply="review", **self.src)
        self.assertIn("queued", self.receipt(seq))
        self.event("task.run_cancelled", "extra", **self.src)
        self.assertNotIn("waiting recorded", self.receipt(seq))

    def test_note_cli_stamps_the_actual_task_row_and_active_attempt(self):
        seq = self.event("delegation.created", session="worker", for_session="desk", context="review", **self.src)
        turn = self.event("turn.started", "worker", marker=f"m{seq}")
        did = f"d{seq}"
        result, rows = self.cli("task", "note", did, "all files checked", me="worker")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["type"], "task.noted")
        self.assertEqual(rows[0]["data"]["note_turn"], turn)
        from core import taskrec
        last = taskrec.read(self.dir, self.st, did).splitlines()[-1]
        self.assertEqual(rows[0]["data"]["note_line"], taskrec._digest(last))

    def cli(self, *args, me="desk"):
        env = dict(os.environ, HUB_STATE_DIR=self.dir, HUB_CONFIG_DIR=self.dir, HUB_SESSION=me, HUB_CLI_WAIT="0")
        box = os.path.join(self.dir, "spool")
        old = {path for path, _ in spool.take(box)}
        result = subprocess.run([sys.executable, "-X", "utf8", HUB, *args], env=env, capture_output=True,
                                text=True, encoding="utf-8")
        return result, [e for path, e in spool.take(box) if path not in old]

    def test_cli_writes_one_fact_instead_of_two_and_leaves_existing_commands_alone(self):
        for cmd, expected, key in [(("send", "worker", "review"), "message.received", "text"),
                                   (("send", "worker", "--about", "d7", "review"), "message.received", "text"),
                                   (("task", "new", "worker", "review"), "delegation.created", "context"),
                                   (("task", "run", "extra", "review", "--work", "normal"), "task.run_requested", "task")]:
            with self.subTest(cmd=cmd):
                result, rows = self.cli(*cmd, "--waiting", "review outcome")
                self.assertEqual(result.returncode, 0, result.stderr)
                self.assertEqual([x["type"] for x in rows], [expected])
                self.assertEqual(rows[0]["data"][key], "review")
                self.assertEqual(rows[0]["data"]["wait_for_reply"], "review outcome")
                self.assertNotIn("waiting recorded", result.stdout)   # still in spool
        _, rows = self.cli("send", "worker", "review")
        self.assertNotIn("wait_for_reply", rows[0]["data"])

    def test_cli_invalid_or_unsupported_combinations_do_not_even_send(self):
        for tail in (("--waiting", ""), ("--waiting",), ("--waiting", "result", "--fyi"),
                     ("--waiting", "result", "--waiting", "other")):
            result, rows = self.cli("send", "worker", "review", *tail)
            self.assertNotEqual(result.returncode, 0)
            self.assertFalse(rows)
        self.event("core.started", notice_delivery=2, run_delivery=1, coord_delivery=3)
        result, rows = self.cli("send", "worker", "review", "--waiting", "result")
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse(rows)


if __name__ == "__main__":
    unittest.main()
