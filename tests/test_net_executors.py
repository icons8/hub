"""An outage of the network under a specialist's executors (a colleague's hub: 80 minutes without the internet, 14
executors in 19 minutes). The turn of the one at work ended with the error, its task was told "stopped", two minutes
later the core put it to sleep, its place went to the next in the queue, and that one fell the same way; after the
network came back nobody went on. The daemon's own steps run here (the timers, the queue, the retirement) over a fake
session host: a turn answers when the network is there and ends with Claude Code's error when it is not."""
import tests  # noqa: F401 — ignore the machine's settings
import tempfile
import unittest

from core import delegations, executors, netcut, reducer
from core.daemon import Hub

OWNER = {"channel": "cli", "owner": True}
DIRECT = "API Error: Can't reach the API server — check your internet or DNS (ENOTFOUND)"
# what Claude Code 2.1.358 says of the 502 of the accounts gateway (a run against a fake API)
GATEWAY = ("API Error: 502 the hub's gateway: upstream unreachable (gaierror). This is a server-side issue, usually temporary — "
           "try again in a moment. If it persists, check your inference gateway (127.0.0.1:18472).")
NO_ROUTE = "Failed to authenticate. API Error: 403 Request not allowed"
NAMES = ("maps-a", "maps-b", "maps-c")
STEP = 10


class Host:
    kind = "stream"

    def poll(self):
        return []

    def alive(self, name):
        return True


class Outage(unittest.TestCase):
    TEXT = DIRECT

    def setUp(self):
        self.now, self.online, self.probe = 1000.0, True, None
        self.h = Hub(tempfile.mkdtemp(prefix="net-x-"), Host(), clock=lambda: self.now)
        self.h.execute = lambda a: None
        self.h.net_up = lambda route=False: self.online if self.probe is None else self.probe
        self.rec("core.started", None, **self.h.started_data())
        self.rec("session.requested", "hub", cwd=tempfile.mkdtemp(), session_id="s-hub", kind="hub", **OWNER)
        self.rec("session.started", "hub")
        self.rec("session.requested", "maps", cwd=tempfile.mkdtemp(), session_id="s-maps", role="agent", about="Maps", **OWNER)
        self.rec("session.started", "maps")
        self.st["owner"]["parallel"] = 1
        for name in NAMES:
            self.rec("task.run_requested", name, task=f"draw {name}", channel="session", owner=False, sender="maps")

    @property
    def st(self):
        return self.h.state

    def rec(self, what, name=None, **data):
        return self.h.record(what, name, data)

    def state(self, name):
        return (self.st["sessions"].get(name) or {}).get("state")

    def task(self, name):
        return next((d for d in self.st["delegations"].values() if d["session"] == name), None)

    def told(self, name, word=""):
        """What the raiser was told of this executor's task."""
        return [m["text"] for m in self.st["messages"].values()
                if m["session"] == "maps" and m.get("task") == (self.task(name) or {}).get("id") and word in m["text"]]

    def tick(self):
        """One pass of the daemon and of the sessions behind it: a turn takes a step, then answers or fails."""
        self.now += STEP
        self.h.fire_timers()
        self.h.run_tasks()
        self.h.retire_executors()
        for name in NAMES:
            sess = self.st["sessions"].get(name)
            if not sess:
                continue
            if sess["state"] in ("starting", "parked"):
                self.rec("session.started", name)
            elif sess["state"] == "busy":
                self.rec("turn.stopped", name)
                self.rec("turn.result", name, turns=1, **({"text": f"{name} is drawn"} if self.online else
                                                          {"text": self.TEXT, "is_error": True}))
            else:
                mid = next((m["id"] for m in self.st["messages"].values() if m["session"] == name and m["state"] == "typing"), None)
                if mid:
                    self.rec("turn.started", name, marker=mid)

    def run_for(self, seconds, until=lambda: False):
        end = self.now + seconds
        while self.now < end and not until():
            self.tick()

    def test_ten_minutes_without_the_network(self):
        self.run_for(300, lambda: self.state("maps-a") == "busy")
        self.assertEqual(self.state("maps-a"), "busy")
        self.online = False
        self.run_for(600)
        self.assertEqual(self.state("maps-a"), "idle", "awake, it waits for the network")
        self.assertEqual([self.state(n) for n in NAMES[1:]], [None, None], "the queue does not rise into the outage")
        self.assertEqual(self.task("maps-a")["state"], "working")
        self.assertEqual(self.told("maps-a"), [], "nothing is told of work that goes on")
        self.online = True
        self.run_for(3600, lambda: all((self.task(n) or {}).get("state") == "replied" for n in NAMES))
        for name in NAMES:
            self.assertEqual(self.task(name)["state"], "replied", name)
            self.assertEqual(len(self.told(name, "is drawn")), 1, name)
            self.assertEqual(self.told(name, "STOPPED"), [], name)

    def test_the_api_answers_and_the_turns_still_fail(self):
        self.probe = True   # the probe passes every time, so every try is spent
        self.run_for(300, lambda: self.state("maps-a") == "busy")
        self.online = False
        self.run_for(3 * 3600, lambda: self.told("maps-a"))
        self.assertEqual(self.st["sessions"]["maps-a"]["net_tries"], netcut.NET_TRIES)
        self.assertEqual(len(self.told("maps-a", "STOPPED")), 1, "the raiser hears of the end")
        self.assertEqual(self.task("maps-a")["state"], "stopped")
        self.run_for(executors.RETIRE_AFTER + 2 * STEP)
        self.assertEqual(self.state("maps-a"), "retired", "it holds its place no longer")
        self.assertEqual(len(self.told("maps-a")), 1)

    def test_the_raiser_writes_before_the_core_goes_on(self):
        self.run_for(300, lambda: self.state("maps-a") == "busy")
        self.online = False
        self.run_for(60)
        self.rec("message.received", None, to="maps-a", text="the network is back, go on", channel="session", owner=False, sender="maps")
        self.online = True
        self.run_for(60)
        self.assertEqual(self.task("maps-a")["state"], "replied")
        self.assertEqual(len(self.told("maps-a", "is drawn")), 1)


class ThroughTheGateway(Outage):
    TEXT = GATEWAY


class Kept(unittest.TestCase):
    """The task of a cut turn in the fold: whose it stays and what an earlier core's journal says."""

    def setUp(self):
        self.st, self.seq = reducer.empty(), 0

    def ev(self, what, name=None, **data):
        self.seq += 1
        self.st, _, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 1000 + self.seq, "type": what, "entity": name, "data": data})
        return why

    def cut(self, text=DIRECT, **mark):
        self.ev("core.started", None, pid=1, i18n=1, **mark)
        self.ev("session.requested", "hub", cwd="/h", session_id="s-hub", kind="hub", **OWNER)
        self.ev("session.started", "hub")
        self.ev("session.requested", "maps", cwd="/m", session_id="s-m", **OWNER)
        self.ev("session.started", "maps")
        self.ev("message.received", None, to="hub", text="draw the map", **OWNER)
        self.mid = f"m{self.seq}"
        self.ev("delegation.created", None, session="maps", context="draw", channel="session", owner=False, sender="hub", **{"for": self.mid})
        self.did = f"d{self.seq}"
        self.ev("turn.started", "maps", marker=self.st["delegations"][self.did]["message"])
        self.ev("turn.stopped", "maps")
        self.ev("turn.result", "maps", text=text, is_error=True, turns=1)

    def stopped(self):
        return [m for m in self.st["messages"].values() if m["session"] == "hub" and m["text"].startswith("STOPPED")]

    @property
    def task(self):
        return self.st["delegations"][self.did]

    def test_the_task_stays_in_work_and_its_term_starts_anew(self):
        self.cut(**{netcut.MARK: 1})
        self.assertEqual((self.task["state"], self.stopped()), ("working", []))
        self.assertGreaterEqual(self.task["deadline"], 1000 + self.seq + 90 * 60)

    def test_another_failure_stops_it_at_once(self):
        self.cut("API Error: 529 Overloaded", **{netcut.MARK: 1})
        self.assertEqual((self.task["state"], len(self.stopped())), ("stopped", 1))

    def test_an_earlier_cores_journal_folds_as_it_was_written(self):
        self.cut()
        self.assertEqual((self.task["state"], len(self.stopped())), ("stopped", 1))

    def test_a_core_rolled_back_to_drops_the_rule(self):
        self.cut(**{netcut.MARK: 1})
        self.ev("core.started", None, pid=2, i18n=1)
        self.ev("turn.started", "maps", prompt_head="x")
        self.ev("turn.stopped", "maps")
        self.st["sessions"]["maps"]["delegation"] = self.did
        self.ev("turn.result", "maps", text=DIRECT, is_error=True, turns=1)
        self.assertEqual((self.task["state"], len(self.stopped())), ("stopped", 1))

    def test_a_turn_it_began_itself_is_still_the_tasks(self):
        self.cut(**{netcut.MARK: 1})
        self.ev("turn.started", "maps", prompt_head="a background helper finished")   # no mark: the core's "continue" is off
        self.ev("turn.stopped", "maps")
        self.ev("turn.result", "maps", text="the map is drawn", turns=1)
        self.assertEqual((self.task["state"], self.task["reply"]), ("replied", "the map is drawn"))

    def test_the_answer_to_the_hub_that_asked_first_is_shown_to_the_owner(self):
        self.cut(**{netcut.MARK: 1})
        self.ev("message.received", None, to="maps", text="where is the map?", channel="session", owner=False, sender="hub")
        self.ev("turn.started", "maps", marker=f"m{self.seq}")
        self.ev("turn.stopped", "maps")
        seq = self.seq + 1
        self.ev("turn.result", "maps", text="The map is drawn: nine tiles of the south and four of the north, all of them checked twice. " * 3, turns=1)
        self.assertEqual(self.st["sessions"]["maps"].get("owner_out"), seq)

    def letter(self, name, text, sender):
        self.ev("message.received", None, to=name, text=text, channel="session", owner=False, sender=sender)
        return f"m{self.seq}"

    def turn(self, name, marker, text, **extra):
        self.ev("turn.started", name, marker=marker)
        self.ev("turn.stopped", name)
        self.ev("turn.result", name, text=text, turns=1, **extra)

    def resume(self):
        self.ev("timer.fired", netcut.NET_TIMER + "maps", attempt=0)
        return [m["id"] for m in self.st["messages"].values() if m["session"] == "maps" and m["state"] == "typing"][-1]

    def test_nothing_to_continue_is_no_result_the_reminder_asks_for_one(self):
        self.cut(**{netcut.MARK: 1})
        self.turn("maps", self.resume(), "nothing to continue")
        self.assertEqual((self.task["state"], self.task.get("reply")), ("working", None))
        self.assertIsNotNone(delegations.nudge_at(self.st, self.task))
        self.turn("maps", self.letter("maps", "how many tiles?", "hub"), "nine")   # a turn on another matter is not the task's
        self.assertEqual(self.task["state"], "working")
        reminder = self.letter("maps", "Task: answer with a result", "hub")
        self.st["messages"][reminder]["for_delegation"] = self.did
        self.turn("maps", reminder, "the map is drawn")
        self.assertEqual((self.task["state"], self.task["reply"]), ("replied", "the map is drawn"))

    def test_the_term_starts_anew_when_it_goes_on(self):
        self.cut(**{netcut.MARK: 1})
        for how in ("continue", "a letter"):
            self.task.update(timed_out=True, deadline=0, nudges=2)   # the hub was told once, in a long outage
            if how == "continue":
                self.resume()
            else:
                self.turn("maps", self.resume(), DIRECT, is_error=True)
                self.task.update(timed_out=True, deadline=0, nudges=2)
                self.ev("turn.started", "maps", marker=self.letter("maps", "go on", "hub"))
            self.assertFalse(self.task["timed_out"], how)
            self.assertNotIn("nudges", self.task, how)
            self.assertGreaterEqual(self.task["deadline"], 1000 + self.seq + 90 * 60, how)

    def test_a_letter_with_the_vpn_still_off_is_no_refusal_of_the_plan(self):
        self.cut(NO_ROUTE, **{netcut.MARK: 1})
        mid = self.letter("maps", "go on", "hub")
        self.st["messages"][mid]["for_delegation"] = self.did
        self.turn("maps", mid, NO_ROUTE, is_error=True)
        self.assertEqual((self.task["state"], self.stopped()), ("working", []))
        self.assertTrue(netcut.waits(self.st["sessions"]["maps"]))

    def test_a_refusal_again_with_the_network_let_in_is_told_at_once(self):
        # the API says the same words of a plan with no Claude Code in it (core/trouble.py)
        self.cut(NO_ROUTE, **{netcut.MARK: 1})
        self.assertEqual((self.task["state"], self.stopped()), ("working", []))
        self.assertTrue(netcut.waits(self.st["sessions"]["maps"]))
        self.turn("maps", self.resume(), NO_ROUTE, is_error=True)
        self.assertEqual((self.task["state"], len(self.stopped())), ("stopped", 1))
        self.assertTrue(self.st["sessions"]["maps"]["net_cut"], "the core still tries")
        self.assertFalse(netcut.waits(self.st["sessions"]["maps"]), "but holds no place for it")


class Words(unittest.TestCase):
    """The failures Claude Code 2.1.358 names a lost network by; the first five are from runs against a fake API."""

    def test_an_outage(self):
        for text in (GATEWAY, GATEWAY.replace("gaierror", "TimeoutError"), GATEWAY.replace("gaierror", "SSLEOFError"),
                     "API Error: Connection to the API was lost (ECONNRESET). This is usually temporary — try again.",
                     "Request timed out. If the API is slow to answer, or a proxy or gateway holds responses, set API_TIMEOUT_MS above 4000.",
                     "API Error: Connection to the API was lost (EPIPE). This is usually temporary — try again.",
                     "API Error: Connection lost mid-response. The response above may be incomplete.",
                     "API Error: Connection lost before a response was produced. Try again.",
                     "API Error: The response stalled before a response was produced. Try again.",
                     "API Error: The response stopped arriving. The response above may be incomplete.",
                     "API Error: Part of the response never arrived. The response above may be incomplete.",
                     "API Error: Your computer went to sleep mid-response. The response above may be incomplete."):
            self.assertTrue(netcut.net_cut({"is_error": True, "text": text}), text)
            self.assertFalse(netcut.net_cut({"text": text}), "words of an answer, not a failure")

    def test_not_an_outage(self):
        for text in (GATEWAY.replace("gaierror", "SSLCertVerificationError"),   # a wait does not make it trusted
                     "API Error: 502 Bad Gateway", "API Error: 503 status code (no body). This is a server-side issue",
                     "API Error: Server error mid-response. The response above may be incomplete.",
                     "API Error: 401 the hub's gateway: no account for the request",
                     "The build says: Request timed out"):
            self.assertFalse(netcut.net_cut({"is_error": True, "text": text}), text)


if __name__ == "__main__":
    unittest.main()
