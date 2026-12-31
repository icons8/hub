"""A message put into a running turn that the session never read comes back to its queue (core/insertback.py).

An insertion is "delivered" as soon as the core decides to type it. A full restart of the hub ended the process in the
middle of a turn; core.started came first, and by the state of before the restart the session was still busy, so the
owner's word went "into its turn": the host answered "no process", then the reconcile wrote session.exited, and the word
stayed "delivered" in a session that had never seen it. Nobody said a thing for hours."""
import tests  # noqa: F401 — ignore this machine's settings
import re
import unittest

from core import insertback, machines, reducer

OWNER = {"channel": "web", "owner": True}
A = {"channel": "session", "owner": False, "sender": "a"}
HUB = {"channel": "session", "owner": False, "sender": "hub"}


class Base(unittest.TestCase):
    MARKS = {"insert_back": 1}

    def setUp(self):
        self.st, self.seq, self.ts, self.acts = reducer.empty(), 0, 1000.0, []
        self.start_core()
        self.ev("session.requested", "hub", cwd="/h", session_id="s-h", kind="hub", **OWNER)
        for n in ("a", "b"):
            self.ev("session.requested", n, cwd="/" + n, session_id="s-" + n, **OWNER)
        for n in ("hub", "a", "b"):
            self.ev("session.started", n)

    def ev(self, type, entity=None, after=0, **data):
        self.seq += 1
        self.ts += after
        e = {"seq": self.seq, "ts": self.ts, "type": type, "entity": entity, "data": data}
        self.st, acts, why = reducer.reduce(self.st, e)
        self.acts += acts
        return why

    def ok(self, *a, **kw):
        self.assertIsNone(self.ev(*a, **kw))

    def start_core(self, after=0, **data):
        self.ok("core.started", None, after, **{"pid": self.seq, "host": "stream", **self.MARKS, **data})

    def his(self, text="words", to="b", after=0, **extra):
        self.ok("message.received", None, after, to=to, text=text, **{**OWNER, **extra})
        return f"m{self.seq}"

    def now(self, text="now", to="b", **extra):
        return self.his(text, to, now=True, **extra)

    def busy(self, name="b"):
        self.ok("turn.started", name, marker=None, prompt_head="long work")

    def read(self, mid, *also, name="b"):
        self.ok("turn.started", name, marker=mid, prompt_head="…", **({"also": list(also)} if also else {}))

    def end(self, name="b"):
        self.ok("turn.result", name, text="done")
        self.ok("turn.stopped", name)

    def typed(self, name="b"):
        return [a for a in self.acts if a["do"] == "type" and a["session"] == name]

    def marks(self, act):
        return re.findall(r"^\[hub:(m\d+)", act["text"], re.M)

    def fails(self, act, error="no process"):
        self.ok("host.error", act["session"], do="type", message=act["message"], attempt=act["attempt"], error=error)

    def gone(self, name="b", why="reconcile"):
        self.ok("session.exited", name, code=None, why=why)

    def up(self, name="b", source="resume"):
        self.ok("session.started", name, source=source)

    def msg(self, mid):
        return self.st["messages"][mid]

    def state(self, mid):
        return self.msg(mid)["state"]

    def sess(self, name="b"):
        return self.st["sessions"][name]

    def unread(self, mid):
        m = self.msg(mid)
        self.assertEqual((m["state"], m.get("injected"), m.get("delivered_at")), ("queued", None, None))


class Restart(Base):
    def test_a_word_over_a_full_restart_reaches_the_session(self):
        # the chain of the case: an insertion by the state of before the restart, "no process", then the reconcile
        self.busy()
        self.start_core(after=30)
        mid = self.now("and one more thing")
        for act in self.typed():
            self.fails(act)
        self.gone()
        self.assertIn(self.state(mid), ("queued", "typing"))
        self.up()
        self.assertEqual(self.state(mid), "typing")
        self.assertIn(mid, self.marks(self.typed()[-1]))
        self.read(mid)
        self.end()
        self.assertEqual(self.state(mid), "delivered")

    def test_urgent_ones_wait_for_the_reconcile_too(self):
        self.busy()
        self.start_core(after=5)
        mid = self.now()
        self.ok("message.received", None, to="b", text="the hub's", now=True, **HUB)
        self.assertEqual(self.typed(), [])
        self.assertIsNotNone(self.ev("message.inject", mid, channel="web", owner=True))
        self.gone()
        self.up()
        self.assertEqual(self.state(mid), "typing")

    def test_a_tmux_session_outlives_hubd_and_takes_words_at_once(self):
        self.busy()
        self.start_core(after=5, host="tmux")
        mid = self.now()
        self.assertEqual((self.state(mid), len(self.typed())), ("delivered", 1))

    def test_the_wait_ends_with_the_turn(self):
        self.busy()
        self.start_core(after=5)
        self.end()
        self.busy()
        mid = self.now()
        self.assertEqual(self.state(mid), "delivered")

    def test_a_core_without_the_mark_folds_as_before(self):
        # an older journal folded by this core: what it typed then stays typed, nothing old is typed once more
        self.start_core(insert_back=0)
        self.busy()
        mid = self.now()
        self.fails(self.typed()[-1])
        self.gone()
        self.assertEqual(self.state(mid), "delivered")


class HostError(Base):
    def test_a_failed_insertion_returns(self):
        self.busy()
        mid = self.now()
        self.assertEqual(self.state(mid), "delivered")
        self.fails(self.typed()[-1])
        self.unread(mid)
        self.assertNotIn("inserted_unread", self.sess())

    def test_no_loop_in_the_same_turn(self):
        self.busy()
        mid = self.now()
        self.fails(self.typed()[-1])
        for _ in range(5):
            self.ok("turn.tool", "b", id=f"t{self.seq}", name="Bash", input={})
        self.assertEqual(len(self.typed()), 1)
        self.end()
        self.assertEqual((self.state(mid), self.msg(mid)["attempt"]), ("typing", 2))

    def test_attempts_are_counted_and_end(self):
        self.busy()
        mid = self.now()
        for _ in range(machines.MAX_ATTEMPTS):
            self.assertEqual(self.state(mid), "delivered")
            self.fails(self.typed()[-1])
            if self.state(mid) != "queued":
                break
            self.sess().pop(insertback.HOLD)   # a new turn that would take it at once
            self.ok("message.inject", mid, channel="web", owner=True)
        self.assertEqual((self.state(mid), self.msg(mid)["reason"]), ("failed", machines.GAVE_UP))
        self.assertEqual(len(self.typed()), machines.MAX_ATTEMPTS)

    def test_a_stale_error_changes_nothing(self):
        self.busy()
        mid = self.now()
        act = self.typed()[-1]
        self.ok("host.error", "b", do="type", message=mid, attempt=act["attempt"] - 1, error="x")
        self.ok("host.error", "b", do="mcp_set", message=mid, attempt=act["attempt"], error="x")
        self.ok("host.error", "a", do="type", message=mid, attempt=act["attempt"], error="x")
        self.assertEqual(self.state(mid), "delivered")

    def test_a_read_one_is_not_repeated(self):
        self.busy()
        mid = self.now()
        self.read(mid)
        self.fails(self.typed()[-1])
        self.assertEqual(self.state(mid), "delivered")

    def test_only_the_failed_one_returns(self):
        self.busy()
        one, two = self.now("one"), self.now("two")
        self.fails(self.typed()[-1])
        self.assertEqual((self.state(one), self.state(two)), ("delivered", "queued"))
        self.assertEqual(self.sess()["inserted_unread"], [one])

    def test_an_fyi_rides_again(self):
        self.busy()
        self.ok("message.received", None, to="b", text="for information", fyi=True, **A)
        fyi = f"m{self.seq}"
        mid = self.now()
        self.assertEqual(self.state(fyi), "delivered")
        self.fails(self.typed()[-1])
        self.assertEqual((self.state(mid), self.state(fyi)), ("queued", "aside"))
        self.end()
        self.assertIn("for information", self.typed()[-1]["text"])
        self.read(mid)
        self.assertEqual((self.state(mid), self.state(fyi)), ("delivered", "delivered"))

    def test_an_urgent_task_returns_and_the_turn_does_not_answer_it(self):
        self.busy()
        self.ok("delegation.created", None, session="b", context="count it", for_session="hub", now=True, **HUB)
        did = next(iter(self.st["delegations"]))
        self.assertEqual(self.sess().get("delegation"), did)
        self.fails(self.typed()[-1])
        self.assertIsNone(self.sess().get("delegation"))
        self.end()
        self.assertEqual(self.st["delegations"][did]["state"], "working")


class ProcessGone(Base):
    def test_the_cut_turn_goes_on_with_its_own_matter_not_with_the_task_it_never_read(self):
        his = self.his("draw the map")
        self.read(his)
        self.ok("delegation.created", None, session="b", context="count it", for_session="hub", now=True, **HUB)
        (did,) = self.st["delegations"]
        self.gone(why="crash")
        self.assertEqual(self.sess()["resume_due"], {"re": his})
        self.up()
        cont = next(m for m in self.st["messages"].values() if m.get("re") == his)
        self.assertIsNone(cont.get("for_delegation"))
        self.assertEqual(self.st["delegations"][did]["state"], "working")

    def test_a_crash_mid_turn(self):
        self.busy()
        mid = self.now()
        self.gone(why="crash")
        self.assertEqual(self.state(mid), "queued")
        self.up()
        self.assertEqual(self.state(mid), "typing")
        self.assertEqual(len(self.typed()), 2)

    def test_a_new_process_with_no_exit_seen(self):
        self.busy()
        mid = self.now()
        self.up(source="startup")
        self.assertIn(self.state(mid), ("queued", "typing"))

    def test_clear_and_compact_keep_the_process_and_its_input(self):
        for source in ("clear", "compact"):
            with self.subTest(source):
                self.setUp()
                self.busy()
                mid = self.now()
                self.up(source=source)
                self.assertEqual(self.state(mid), "delivered")

    def test_a_read_one_is_not_repeated(self):
        self.busy()
        one, two = self.now("one"), self.now("two")
        self.read(one, two)
        self.gone()
        self.up()
        self.assertEqual((self.state(one), self.state(two)), ("delivered", "delivered"))

    def test_a_read_carrier_keeps_its_fyi(self):
        self.busy()
        self.ok("message.received", None, to="b", text="for information", fyi=True, **A)
        fyi = f"m{self.seq}"
        self.read(self.now())
        self.gone()
        self.assertEqual(self.state(fyi), "delivered")

    def test_a_closed_session_fails_it_with_the_reason(self):
        self.busy()
        mid = self.now()
        self.ev("session.close_requested", "b", now=True, **OWNER)
        self.gone(why="closed")
        self.assertNotEqual(self.state(mid), "delivered")

    def test_a_cancelled_one_stays_cancelled(self):
        self.busy()
        mid = self.now()
        self.fails(self.typed()[-1])
        self.ok("message.cancel", mid, **OWNER)
        state = self.state(mid)
        self.gone()
        self.up()
        self.assertEqual(self.state(mid), state)
        self.assertEqual([a for a in self.typed() if a["message"] == mid], self.typed()[:1])


class Read(unittest.TestCase):
    def test_the_sign_of_reading(self):
        self.assertEqual(insertback.read({"marker": "m1", "also": ["m2"]}), {"m1", "m2"})
        self.assertEqual(insertback.read({"marker": None}), set())


if __name__ == "__main__":
    unittest.main()
