"""A session hook refuses a prompt and the core's own hook reports the prompt after that, as a live claude gives the two: the
refusal is written after the start it refused (core/hookorder.py). Before, the start came last and left the session "at work"
for good: a refused prompt has no Stop."""
import tests  # noqa: F401 — keeps the machine's settings out
import os
import unittest

from core import hookorder
from tests import test_event_order as order

OWNER = order.OWNER
NOTICE = "<task-notification>\n<task-id>t1</task-id>\n<status>completed</status>"
BY = {"channel": "session", "owner": False, "sender": "geo"}


class Late(unittest.TestCase):
    hook, stdout, kinds = order.EventOrder.hook, order.EventOrder.stdout, order.EventOrder.kinds

    def setUp(self):
        order.EventOrder.setUp(self)
        self.host.alive = lambda name: self.up
        self.up = True
        self.h.record("session.requested", "geo", {"cwd": os.path.join(self.state, "geo"), "session_id": "s-geo", **OWNER})
        self.h.record("session.started", "geo", {"session_id": "s-geo"})

    def tick(self, at):
        self.clock.t = at
        self.h.collect()

    def send(self, at, text="a secret", **extra):
        self.clock.t = at
        return "m%d" % self.h.record("message.received", None, {"to": "a", "text": text, **BY, **extra})["seq"]

    def refusal(self, at):
        self.stdout(at, order.line(type="result", subtype="success", num_turns=0, is_error=False,
                                   result="UserPromptSubmit operation blocked by hook:\n[/x/hook.py]: a secret"))

    def sess(self):
        return self.h.state["sessions"]["a"]

    def msg(self, mid):
        return self.h.state["messages"][mid]

    def test_the_start_that_comes_in_a_later_pass_is_written_first(self):
        mid = self.send(1001)
        self.refusal(1002)
        self.tick(1002.1)
        self.assertEqual((self.kinds("turn.result"), self.msg(mid)["state"]), ([], "typing"))
        self.hook(1002.3, "turn.started", marker=mid, prompt_head="x")
        self.tick(1002.5)
        self.assertEqual(self.kinds("turn.started", "turn.result"), ["turn.started", "turn.result"])
        self.assertEqual((self.sess()["state"], self.msg(mid)["state"], self.msg(mid)["reason"]),
                         ("idle", "failed", "blocked by hook"))
        after = self.send(1003, "the next one")
        self.assertEqual(self.msg(after)["state"], "typing")

    def test_and_in_the_same_pass(self):
        mid = self.send(1001)
        self.refusal(1002)
        self.hook(1002.3, "turn.started", marker=mid, prompt_head="x")
        self.tick(1002.5)
        self.assertEqual((self.kinds("turn.started", "turn.result"), self.sess()["state"]), (["turn.started", "turn.result"], "idle"))

    def test_a_start_that_came_first_is_as_before(self):
        mid = self.send(1001)
        self.hook(1002, "turn.started", marker=mid, prompt_head="x")
        self.refusal(1002.3)
        self.tick(1002.5)
        self.assertEqual((self.kinds("turn.started", "turn.result"), self.sess()["state"]), (["turn.started", "turn.result"], "idle"))

    def test_refused_notices_cost_no_letter_that_is_being_typed(self):
        # two builds ended, the hook refused both notices, and a letter had just been typed
        mid = self.send(1001, "the next one")
        self.refusal(1002)
        self.refusal(1002.1)
        self.tick(1002.2)
        for at in (1002.3, 1002.4):
            self.hook(at, "turn.started", marker=None, prompt_head=NOTICE, notice={"ended": ["t1"]})
        self.tick(1002.5)
        self.assertEqual(self.kinds("turn.started", "turn.result"), ["turn.started", "turn.result"] * 2)
        self.assertEqual((self.sess()["state"], self.msg(mid)["state"]), ("idle", "typing"))
        self.hook(1003, "turn.started", marker=mid, prompt_head="x")
        self.tick(1003.1)
        self.assertEqual((self.sess()["state"], self.msg(mid)["state"]), ("busy", "delivered"))

    def test_whoever_set_a_refused_task_is_told(self):
        self.clock.t = 1001
        self.h.record("delegation.created", None, {"session": "a", "context": "a secret", "for_session": "geo", **OWNER})
        ((did, task),) = self.h.state["delegations"].items()
        self.refusal(1002)
        self.tick(1002.1)
        self.hook(1002.3, "turn.started", marker=task["message"], prompt_head="x")
        self.tick(1002.5)
        self.assertEqual((self.h.state["delegations"][did]["state"], self.sess()["state"]), ("stopped", "idle"))

    def test_what_the_host_says_after_it_keeps_its_place(self):
        mid = self.send(1001)
        self.refusal(1002)
        self.stdout(1002.1, order.line(type="assistant", message={"content": [{"type": "text", "text": "later"}]}))
        self.tick(1002.2)
        self.assertEqual(self.kinds("turn.result", "session.said"), [])
        self.hook(1002.3, "turn.started", marker=mid, prompt_head="x")
        self.tick(1002.5)
        self.assertEqual(self.kinds("turn.started", "turn.result", "session.said"), ["turn.started", "turn.result", "session.said"])

    def test_no_start_it_is_written_as_it_came(self):
        for gone in (False, True):
            with self.subTest(gone=gone):
                self.setUp()
                mid = self.send(1001)
                self.refusal(1002)
                self.tick(1002.1)
                self.up = not gone   # the process went: nothing to wait for
                self.tick(1002.2 if gone else 1002.1 + hookorder.WAIT)
                self.assertEqual((self.kinds("turn.result"), self.msg(mid)["state"]), (["turn.result"], "failed"))
                self.assertEqual(self.h.host_facts.held, {})

    def test_a_long_pass_finds_the_start_behind_a_fact_of_another_session(self):
        mid = self.send(1001)
        self.refusal(1002)
        self.tick(1002.1)
        self.hook(1002.2, "turn.started", entity="geo", marker=None, prompt_head="x")
        self.hook(1002.3, "turn.started", marker=mid, prompt_head="x")
        self.tick(1003 + 2 * hookorder.WAIT)
        self.assertEqual((self.kinds("turn.started", "turn.result"), self.sess()["state"]), (["turn.started", "turn.result"], "idle"))

    def test_hubd_stops_and_nothing_that_waited_is_lost(self):
        self.send(1001)
        self.refusal(1002)
        self.refusal(1002.1)
        self.stdout(1002.2, order.line(type="assistant", message={"content": [{"type": "text", "text": "later"}]}))
        self.tick(1002.3)
        self.h.host_facts.flush()
        self.assertEqual(self.kinds("turn.result", "session.said"), ["turn.result", "turn.result", "session.said"])

    def test_the_hosts_own_start_for_a_hook_that_was_cut(self):
        mid = self.send(1001)
        self.refusal(1002)
        self.tick(1002.1)
        self.h.host_facts.take("turn.started", "a", {"marker": mid, "prompt_head": "x", "fallback": "hook"})
        self.assertEqual((self.kinds("turn.started", "turn.result"), self.sess()["state"]), (["turn.started", "turn.result"], "idle"))


if __name__ == "__main__":
    unittest.main()
