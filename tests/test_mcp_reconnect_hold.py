"""A session that reconnects an MCP server in place does not read its stdin until the request ends (the server's own
timeout, MCP_TIMEOUT, is 180 s). The core used to count that time as failed deliveries: the line typed meanwhile got
"already sent" from the host at every retry, spent MAX_ATTEMPTS and went to GAVE_UP, and the watcher said "not
delivered" - while the session was fine and started the turn by itself once the request ended. And the quiet retries
of the ladder (mcpwatch.LADDER) sent a new reconnect, a new 180 s block, every 30-600 s.

Replay of a real journal (names neutral): session.info with a failed server -> host.done mcp_reconnect sent -> the
turn stops -> a line is typed (host.done type sent) -> timer.fired every 30 s -> 180 s later session.mcp_reconnected
ok:false "timed out after 180000ms" -> turn.started with the line's marker.
Both changes are off until hub.json has `"mcp_reconnect_hold": true` (owner.settings)."""
import tests  # noqa: F401 - keeps the machine's settings out
import os
import tempfile
import unittest

from core import mcpwatch, reducer, spool
from core.machines import CONFIRM_SECONDS, GAVE_UP, MAX_ATTEMPTS
from core.parking import MCP_WAIT
from modules.watch import watch
from tests.test_watch import OWNER, journal

TIMEOUT = 'MCP server "probe" connection timed out after 180000ms'


class Hold(unittest.TestCase):
    T0 = 1000

    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []

    def ev(self, ts, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": ts, "type": type, "entity": entity,
                                                      "data": data})
        self.acts += acts
        return why

    def start(self, hold=True):
        """A session that ran a turn; the core asks for a reconnect of a failed server in it (T0 + 5)."""
        t = self.T0
        if hold:
            self.ev(t, "owner.settings", None, timezone="UTC", mcp_reconnect_hold=True)
        self.ev(t, "session.requested", "w", cwd="/w", session_id="s-w", **OWNER)
        self.ev(t + 1, "session.started", "w", source="resume")
        self.ev(t + 2, "session.info", "w", mcp=["probe"], mcp_failed=[], mcp_auth=[])
        self.ev(t + 3, "turn.started", "w", marker=None)
        self.ev(t + 5, "session.mcp", "w", servers={"probe": "failed"})
        self.assertEqual([a["do"] for a in self.acts if a.get("do") == "mcp_reconnect"], ["mcp_reconnect"])
        self.ev(t + 5, "host.done", "w", do="mcp_reconnect", message=None, attempt=None, result="sent", server="probe")
        self.ev(t + 6, "turn.stopped", "w")
        self.ev(t + 7, "message.received", None, to="w", text="continue", **OWNER)
        self.mid = f"m{self.seq}"
        self.ev(t + 7, "host.done", "w", do="type", message=self.mid, attempt=1, result="sent")
        self.assertEqual(self.msg()["state"], "typing")

    def msg(self):
        return self.st["messages"][self.mid]

    def clock(self, until, start=None):
        """The daemon's timers (hubd.fire_timers): every second, timer.fired for each deadline that has passed; the
        host answers a repeated type with "already sent" (hosts/streamjson.py)."""
        for now in range(start or self.T0 + 8, until + 1):
            for deadline, mid, attempt in reducer.pending_timers(self.st, now):
                if deadline <= now and mid == self.mid:
                    self.ev(now, "timer.fired", mid, attempt=attempt, n=attempt)
                    if self.msg()["state"] == "typing" and self.msg()["attempt"] > attempt:
                        self.ev(now, "host.done", "w", do="type", message=mid, attempt=self.msg()["attempt"],
                                result="already sent")

    def test_a_line_typed_while_the_reconnect_hangs_is_not_given_up(self):
        self.start()
        end = self.T0 + 5 + 180
        self.assertLess(MAX_ATTEMPTS * CONFIRM_SECONDS, 180)
        self.clock(end - 1)
        self.assertEqual(self.msg()["state"], "typing", "the line was given up while the session reconnected MCP")
        self.assertEqual(self.msg()["attempt"], 1, "an attempt was spent on a session that cannot read its input")
        self.assertEqual([a for a in self.acts if a.get("do") == "type"][1:], [], "typed again into a blocked stdin")
        self.ev(end, "session.mcp_reconnected", "w", server="probe", ok=False, error=TIMEOUT)
        self.ev(end + 1, "turn.started", "w", marker=self.mid)
        self.assertEqual(self.msg()["state"], "delivered")

    def test_the_end_of_the_request_gives_the_usual_attempts_back(self):
        self.start()
        self.clock(self.T0 + 60)
        self.ev(self.T0 + 61, "session.mcp_reconnected", "w", server="probe", ok=True, error=None)
        self.assertNotIn("probe", self.st["sessions"]["w"].get("mcp_reconnect_at") or {})
        self.clock(self.T0 + 61 + (MAX_ATTEMPTS + 1) * CONFIRM_SECONDS, start=self.T0 + 62)
        self.assertEqual(self.msg()["state"], "failed")
        self.assertEqual(self.msg()["reason"], GAVE_UP)

    def test_a_request_that_never_answers_holds_no_longer_than_the_mcp_wait(self):
        self.start()
        self.clock(int(self.T0 + 5 + MCP_WAIT + (MAX_ATTEMPTS + 1) * CONFIRM_SECONDS))
        self.assertEqual(self.msg()["state"], "failed")

    def test_a_sleep_of_the_machine_stretches_the_hold(self):
        self.start()
        self.clock(self.T0 + 100)
        self.ev(self.T0 + 100 + 600, "core.slept", None, seconds=600)
        self.clock(int(self.T0 + 5 + MCP_WAIT + 600 - 1), start=self.T0 + 700)
        self.assertEqual((self.msg()["state"], self.msg()["attempt"]), ("typing", 1))

    def test_the_process_exit_ends_the_hold(self):
        self.start()
        self.assertIn("probe", self.st["sessions"]["w"]["mcp_reconnect_at"])
        self.ev(self.T0 + 20, "session.exited", "w", code=1)
        self.assertNotIn("mcp_reconnect_at", self.st["sessions"]["w"])

    def test_off_by_default_the_line_is_given_up_as_before(self):
        self.start(hold=False)
        self.assertNotIn("mcp_reconnect_at", self.st["sessions"]["w"])
        self.clock(self.T0 + 7 + (MAX_ATTEMPTS + 1) * CONFIRM_SECONDS)
        self.assertEqual(self.msg()["state"], "failed")
        self.assertEqual(self.msg()["reason"], GAVE_UP)


class Retry(unittest.TestCase):
    """After a reconnect that timed out the next one is not at the short ladder: each one blocks the session for 180 s."""

    def setUp(self):
        self.st, self.seq, self.acts = reducer.empty(), 0, []
        self.ev(0, "owner.settings", None, timezone="UTC", mcp_reconnect_hold=True)
        self.ev(1, "session.requested", "w", cwd="/w", session_id="s-w", **OWNER)
        self.ev(2, "session.started", "w")
        self.ev(3, "session.info", "w", mcp=["probe"], mcp_failed=[], mcp_auth=[])

    def ev(self, ts, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": ts, "type": type, "entity": entity,
                                                      "data": data})
        self.acts += acts

    def reconnects(self):
        return [a for a in self.acts if a.get("do") == "mcp_reconnect"]

    def round(self, ts):
        """The server is failed at the status, the reconnect runs 180 s and times out."""
        self.ev(ts, "session.mcp", "w", servers={"probe": "failed"})
        self.ev(ts + 180, "session.mcp_reconnected", "w", server="probe", ok=False, error=TIMEOUT)

    def test_the_pause_grows_after_each_timeout(self):
        ts, waits = 1000, []
        for _ in range(4):
            before = len(self.reconnects())
            self.round(ts)
            self.assertEqual(len(self.reconnects()), before + 1)
            gap = self.st["sessions"]["w"]["mcp_watch"]["fix"]["probe"]["wait"]
            waits.append(gap)
            self.ev(ts + 180 + gap - 1, "session.mcp", "w", servers={"probe": "failed"})   # still too early
            self.assertEqual(len(self.reconnects()), before + 1, "reconnected again before the pause ran out")
            ts = ts + 180 + gap
        self.assertEqual(waits, [600, 1800, 3600, 3600])   # 10, 30, 60 min, then 60

    def test_the_short_ladder_is_not_used_for_a_timeout(self):
        self.round(1000)
        fix = self.st["sessions"]["w"]["mcp_watch"]["fix"]["probe"]
        self.assertNotIn("next", fix)
        self.assertGreaterEqual(fix["wait"], mcpwatch.RETRY)

    def test_a_connected_server_starts_the_pause_anew(self):
        self.round(1000)
        self.round(1000 + 180 + 600)
        self.ev(5000, "session.mcp", "w", servers={"probe": "connected"})
        self.round(6000)
        self.assertEqual(self.st["sessions"]["w"]["mcp_watch"]["fix"]["probe"]["wait"], 600)

    def test_a_network_blip_keeps_the_ladder(self):
        self.ev(1000, "session.mcp", "w", servers={"probe": "failed"})
        self.ev(1001, "session.mcp_reconnected", "w", server="probe", ok=False, error="read ECONNRESET")
        self.assertIn("next", self.st["sessions"]["w"]["mcp_watch"]["fix"]["probe"])

    def test_off_by_default_a_timeout_takes_the_ladder_as_before(self):
        self.st["owner"].pop("mcp_reconnect_hold")
        self.round(1000)
        fix = self.st["sessions"]["w"]["mcp_watch"]["fix"]["probe"]
        self.assertIn("next", fix)
        self.assertNotIn("wait", fix)


class Switch(unittest.TestCase):
    """hub.json `mcp_reconnect_hold`: off by default and then nothing is added to the journal; a later change of the key
    reaches the state without a restart."""

    def hub(self, cfg):
        from core.daemon import Hub
        h = Hub(tempfile.mkdtemp(prefix="hold-"), type("H", (), {"alive": lambda s, n: True})(),
                registry_dir=tempfile.mkdtemp())
        h.read_config = lambda: cfg
        h.load_catalog()
        return h, cfg

    def test_off_by_default(self):
        h, _ = self.hub({})
        self.assertNotIn("mcp_reconnect_hold", h.state["owner"])
        self.assertFalse(mcpwatch.hold_on(h.state))

    def test_the_key_turns_it_on_and_off(self):
        h, cfg = self.hub({"mcp_reconnect_hold": True})
        self.assertTrue(mcpwatch.hold_on(h.state))
        cfg["mcp_reconnect_hold"] = False
        h.load_catalog()
        self.assertFalse(mcpwatch.hold_on(h.state))
        self.assertNotIn("mcp_reconnect_hold", h.state["owner"])

    def test_a_value_that_is_not_true_is_off(self):
        h, _ = self.hub({"mcp_reconnect_hold": "yes"})
        self.assertFalse(mcpwatch.hold_on(h.state))


class Watcher(unittest.TestCase):
    def setUp(self):
        self.state = tempfile.mkdtemp(prefix="watch-")
        journal(self.state, [(1, 100, "owner.settings", None, {"timezone": "UTC", "mcp_reconnect_hold": True}),
                             (2, 100, "session.requested", "w", {"cwd": "/w", "session_id": "s-w", **OWNER}),
                             (3, 101, "session.started", "w", {"source": "resume"}),
                             (4, 102, "session.info", "w", {"mcp": ["probe"], "mcp_failed": []}),
                             (5, 105, "host.done", "w", {"do": "mcp_reconnect", "result": "sent", "server": "probe"}),
                             (6, 107, "message.received", None, {"to": "w", "text": "continue", **OWNER})])
        self.w = watch.Watcher(self.state, {}, ask=lambda text: {"trouble": False}, needs=None, urgent=None,
                               recap=lambda text: "")
        self.step(108)

    def step(self, now):
        self.w.step(now)
        return [ev for path, ev in spool.take(os.path.join(self.state, "spool")) if not os.unlink(path)]

    def alerts(self, now):
        return [e for e in self.step(now) if e["data"].get("kind") == "undelivered"]

    def test_no_alarm_while_the_session_reconnects_mcp(self):
        self.assertEqual(self.alerts(107 + watch.UNDELIVERED + 1), [],
                         "a false 'not delivered': the session reads its line once the reconnect ends")

    def test_a_request_that_never_ends_alarms_after_the_mcp_wait(self):
        self.assertEqual(self.alerts(105 + MCP_WAIT + watch.UNDELIVERED - 1), [])
        self.assertEqual(len(self.alerts(105 + MCP_WAIT + watch.UNDELIVERED + 1)), 1)


if __name__ == "__main__":
    unittest.main()
