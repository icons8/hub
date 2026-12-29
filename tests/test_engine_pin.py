"""sess["engine"] (spec d3155086, slices 2 and 4): the engine each session is on — the core's record, written wherever
its model is written; the daemon pins the sessions an earlier core made with one fact at its start (engines.pinned);
the hub's main engine and the ones it has come as engines.set, and a new main one takes the hub and the system
sessions with it. The host's half and the account pool follow the record (reducer._engine)."""
import tests  # noqa: F401 — do not see the machine's settings (~/.config/hub-core), see tests/__init__.py
import unittest

from core import admit, reducer

OWN = {"channel": "cli", "owner": True}
CORE = {"channel": "core", "owner": False}


class Folding:
    def setUp(self):
        self.st, self.seq = reducer.empty(), 0

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, self.acts, why = reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                           "entity": entity, "data": data})
        return why

    def engine(self, name):
        return self.st["sessions"][name].get("engine")

    def note_done(self, name):
        """The core's note about an engine switch (slice 7) is typed to the new process first: its turn, done."""
        mid = self.st["sessions"][name].get("engine_note")
        if mid and self.st["messages"][mid]["state"] == "typing":
            self.ev("turn.started", name, marker=mid)
            self.ev("turn.result", name, text="noted")
            self.ev("turn.stopped", name)

    def same_as_routing(self, name):
        sess = self.st["sessions"][name]
        self.assertEqual(sess["engine"], reducer._engine(self.st, sess), name)


class Fold(Folding, unittest.TestCase):
    def test_a_claude_hub(self):
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **OWN))
        self.assertEqual(self.engine("maps"), "claude")
        self.same_as_routing("maps")

    def test_a_mixed_hub_follows_the_model_as_the_host_routes_it(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "claude")
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.assertEqual(self.engine("maps"), "codex")
        self.same_as_routing("maps")
        self.assertIsNone(self.ev("session.model_set", "maps", model="default", **OWN))
        self.assertEqual(self.engine("maps"), "claude")   # a cleared model goes to claude today (MuxHost by the model)
        self.same_as_routing("maps")

    def test_an_executor_raised_on_a_codex_model(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("session.requested", "maps-1", cwd="/home/x/maps", session_id="s-1", executor=True,
                raised_by="maps", model="codex/gpt-9-astra", **OWN)
        self.assertEqual(self.st["sessions"]["maps-1"].get("model"), "codex/gpt-9-astra")
        self.assertEqual(self.engine("maps-1"), "codex")
        self.same_as_routing("maps-1")

    def test_a_hub_entirely_on_codex_keeps_claude_names_on_codex(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "codex")
        self.assertIsNone(self.ev("session.model_set", "maps", model="opus", **OWN))
        self.assertEqual(self.engine("maps"), "codex")   # CodexHost.pick runs the hub's model for a Claude name
        self.same_as_routing("maps")

    def test_a_hub_kind_change_does_not_move_a_recorded_session(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("codex.host", None, on=True, **CORE)   # whole -> mixed: recorded, not recomputed (read from slice 4)
        self.assertEqual(self.engine("maps"), "codex")

    def test_the_liaison_of_a_mixed_hub_stays_on_claude_as_the_host_routes_it(self):
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "liaison", cwd="/home/x/bus", session_id="s-l", liaison=True, **CORE)
        self.assertTrue(self.st["sessions"]["liaison"].get("liaison"))
        self.ev("session.model_set", "liaison", model="codex/gpt-9-astra", **OWN)
        self.assertEqual(self.engine("liaison"), "claude")
        self.same_as_routing("liaison")

    def legacy(self, *names):
        for name in names:   # as a core before this one left them
            self.st["sessions"][name].pop("engine")

    def test_the_pin_fact(self):
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-d", **OWN)
        self.ev("session.requested", "tiles", cwd="/home/x/tiles", session_id="s-t", **OWN)
        self.st["sessions"]["tiles"]["state"] = "removed"
        self.legacy("maps", "docs", "tiles")
        self.st["sessions"]["docs"]["model"] = "codex/gpt-9-astra"
        self.ev("codex.host", None, on=True, **CORE)
        out = reducer.unpinned(self.st)
        self.assertEqual(out, {"maps": "claude", "docs": "codex", "tiles": "claude"})   # a removed one too: revive
        data = reducer.pinned_fact(out)
        self.assertEqual(data, {"rest": "claude", "sessions": {"docs": "codex"}})   # short: only the others by name
        self.assertIsNotNone(self.ev("engines.pinned", None, **data, **OWN))   # the core's only
        self.assertIsNone(self.st["sessions"]["maps"].get("engine"))
        self.assertIsNotNone(self.ev("engines.pinned", None, sessions=["maps"], rest="claude", **CORE))
        self.assertIsNone(self.ev("engines.pinned", None, **data, **CORE))
        self.assertEqual([self.engine(n) for n in ("maps", "docs", "tiles")], ["claude", "codex", "claude"])
        self.assertEqual(reducer.unpinned(self.st), {})
        self.assertIsNone(reducer.pinned_fact({}))
        self.ev("engines.pinned", None, rest="codex", sessions={}, **CORE)   # a pinned one is not moved
        self.assertEqual(self.engine("maps"), "claude")

    def test_the_daemon_pins_by_the_earlier_life_before_its_own_mark(self):
        from core import daemon
        self.ev("codex.host", None, on=True, whole=True, **CORE)   # the earlier life: entirely on Codex
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.legacy("maps")
        st, recorded = self.st, []

        class Hub:
            state = st

            def record(self, type, entity=None, data=None):
                recorded.append((type, data))

        daemon.Hub.engines_pin(Hub())
        self.assertEqual(recorded, [("engines.pinned", {"rest": "codex", "sessions": {}, "channel": "core",
                                                        "owner": False})])
        steps = daemon.Hub.start.__code__.co_names
        self.assertLess(steps.index("engines_pin"), steps.index("codex_mark"))   # before this life's codex.host

    def test_a_revived_session_keeps_the_engine_of_its_conversation(self):
        self.ev("codex.host", None, on=True, whole=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertEqual(self.engine("maps"), "codex")
        self.st["sessions"]["maps"]["state"] = "removed"   # as after a stop and hub session remove
        self.ev("codex.host", None, on=True, **CORE)   # whole -> mixed
        self.assertIsNone(self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", revive=True, **OWN))
        self.assertEqual(self.engine("maps"), "codex")
        self.st["sessions"]["maps"]["state"] = "removed"
        self.assertIsNone(self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-new", **OWN))
        self.assertEqual(self.engine("maps"), "claude")   # a new one under the old name: routed by the hub now

    def test_the_mailbox_cannot_write_the_pin(self):
        self.assertIn("engines.pinned", admit.CORE_ONLY)
        self.assertIn("engines.set", admit.CORE_ONLY)


class MainEngine(Folding, unittest.TestCase):
    """Slice 4: engines.set — the main engine and the ones the hub has; what follows a new main one."""

    def setUp(self):
        super().setUp()
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("session.requested", "liaison", cwd="/home/x/bus", session_id="s-l", liaison=True, **CORE)
        self.ev("agents.system", None, names=["hub-dev", "agent-dev"], trainer="agent-dev", **CORE)
        self.ev("session.requested", "hub-dev", cwd="/home/x/dev", session_id="s-d", **OWN)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertIsNone(self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE))

    def engines_of(self, *names):
        return [self.engine(n) for n in names]

    def test_only_the_core_and_a_whole_fact(self):
        self.assertIsNotNone(self.ev("engines.set", None, main="codex", allowed=["claude", "codex"], **OWN))
        self.assertIsNotNone(self.ev("engines.set", None, main="codex", allowed=["claude"], **CORE))
        self.assertEqual(reducer.hub_engines(self.st), ("claude", ("claude", "codex")))

    def test_a_new_main_engine_takes_the_hub_and_the_system_sessions(self):
        self.ev("session.started", "hub")
        self.assertIsNone(self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE))
        self.assertEqual(self.engines_of("hub", "liaison", "hub-dev", "maps"), ["codex", "codex", "codex", "claude"])
        spawned = [a.get("engine") for a in self.acts if a.get("do") == "spawn"]
        self.assertIn("codex", spawned)   # a free one comes up again at once, on Codex (a busy one — after its turn)
        self.assertEqual(self.engines_of("maps"), ["claude"])   # a work session stays where it is

    def test_a_system_session_moved_by_its_model_stays(self):
        self.ev("session.model_set", "hub-dev", model="opus", **OWN)
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        self.assertEqual(self.engines_of("hub-dev", "hub"), ["claude", "codex"])

    def test_a_new_session_and_the_cleared_model(self):
        self.ev("engines.set", None, main="codex", allowed=["codex", "claude"], **CORE)
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-o", **OWN)
        self.assertEqual(self.engine("docs"), "codex")   # no model of its own: the main engine
        self.ev("session.model_set", "docs", model="sonnet", **OWN)
        self.assertEqual(self.engine("docs"), "claude")
        self.ev("session.model_set", "docs", model="default", **OWN)
        self.assertEqual(self.engine("docs"), "codex")   # default: the main engine's own model

    def test_an_engine_turned_off_keeps_its_sessions(self):
        self.ev("codex.host", None, on=True, **CORE)   # the daemon writes it with engines.set (codex_mark)
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.assertEqual(self.engine("maps"), "codex")   # it sleeps on its engine, not moved (spec §3.2)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.assertEqual(self.engine("maps"), "codex")


class EngineOff(Folding, unittest.TestCase):
    """Spec §3.2 (the owner's answer 6): an engine turned off — its sessions sleep with a mark, what waits for them stays queued, the
    owner is told once with the way out; moved to the main engine or the engine on again — they come up."""

    def setUp(self):
        super().setUp()
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.assertIsNone(self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN))
        self.ev("session.started", "maps")
        self.ev("session.started", "maps")   # the relaunch for its new model
        self.note_done("maps")
        self.assertEqual((self.engine("maps"), self.sess()["state"]), ("codex", "idle"))

    def sess(self):
        return self.st["sessions"]["maps"]

    def did(self, do):
        return [a for a in self.acts if a.get("do") == do]

    def owners(self):
        """The ids of the owner's messages to maps (not the core's engine switch note)."""
        return [m for m, msg in self.st["messages"].items() if msg["session"] == "maps" and msg.get("from_owner")]

    def off(self):
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        acts = self.acts
        self.ev("codex.host", None, on=False, **CORE)   # the daemon's codex_mark after it
        self.acts = acts + self.acts

    def write(self, text="next step"):
        self.assertIsNone(self.ev("message.received", None, to="maps", text=text, channel="web", owner=True))

    def test_a_free_session_sleeps_at_once_and_keeps_its_engine(self):
        self.off()
        self.assertEqual([a["session"] for a in self.did("release")], ["maps"])
        self.assertEqual(self.did("spawn"), [])
        self.assertEqual((self.sess()["state"], self.sess()["engine_off"], self.engine("maps")),
                         ("asleep", "codex", "codex"))
        self.assertEqual(self.did("owner_notice"), [])   # the owner turned it off himself: nothing waits, nothing to say

    def test_a_busy_session_sleeps_after_its_turn(self):
        self.write()
        self.ev("turn.started", "maps", marker=self.owners()[0])
        self.assertEqual(self.sess()["state"], "busy")
        self.off()
        self.assertEqual((self.sess()["state"], self.did("release")), ("busy", []))   # its turn goes on
        self.ev("turn.result", "maps", text="done")
        self.assertEqual((self.sess()["state"], self.did("spawn")), ("asleep", []))
        self.assertEqual([a["session"] for a in self.did("release")], ["maps"])

    def test_a_message_waits_and_the_owner_is_told_once(self):
        self.off()
        self.write()
        self.assertEqual((self.sess()["state"], self.did("spawn")), ("asleep", []))
        [msg] = [self.st["messages"][m] for m in self.owners()]
        self.assertEqual(msg["state"], "queued")
        [told] = self.did("owner_notice")
        self.assertEqual((told["about"], told["engine_off"]), ("maps", {"session": "maps", "engine": "codex",
                                                                          "to": "claude"}))
        self.assertIn("hub session model maps default", told["text"])
        self.write("and this")
        self.assertEqual((self.did("owner_notice"), self.did("spawn")), ([], []))   # once per such sleep

    def test_moved_to_the_main_engine_it_comes_up_with_what_waits(self):
        self.off()
        self.write()
        self.assertIsNone(self.ev("session.model_set", "maps", model="default", **OWN))
        self.assertEqual([a["engine"] for a in self.did("spawn")], ["claude"])
        self.assertEqual((self.sess()["state"], self.engine("maps")), ("starting", "claude"))
        self.assertNotIn("engine_off", self.sess())
        self.assertNotIn("engine_told", self.sess())

    def test_the_engine_on_again_raises_those_with_a_message_only(self):
        self.ev("session.requested", "docs", cwd="/home/x/docs", session_id="s-d", **OWN)
        self.ev("session.model_set", "docs", model="codex/gpt-9-astra", **OWN)
        self.ev("session.started", "docs")
        self.ev("session.started", "docs")
        self.note_done("docs")
        self.off()
        self.write()
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.assertEqual([(a["session"], a["engine"]) for a in self.did("spawn")], [("maps", "codex")])
        self.assertEqual((self.st["sessions"]["docs"]["state"], self.sess()["state"]), ("asleep", "starting"))
        self.assertNotIn("engine_off", self.st["sessions"]["docs"])   # a message wakes it as any sleeping one
        self.write("later")
        self.assertEqual(self.did("owner_notice"), [])

    def test_a_system_session_on_the_engine_turned_off_moves_to_the_main_one(self):
        self.ev("session.model_set", "hub", model="codex/gpt-9-astra", **OWN)
        self.ev("session.started", "hub")
        self.ev("session.started", "hub")   # the relaunch for its new model
        self.note_done("hub")
        self.assertEqual((self.engine("hub"), self.st["sessions"]["hub"]["state"]), ("codex", "idle"))
        self.off()
        self.assertEqual((self.engine("hub"), self.st["sessions"]["hub"].get("model")), ("claude", None))
        self.assertEqual([(a["session"], a["engine"]) for a in self.did("spawn")], [("hub", "claude")])
        self.assertNotIn("engine_off", self.st["sessions"]["hub"])

    def test_asked_up_by_name_it_is_refused_with_the_way_out(self):
        self.off()
        self.assertEqual(self.sess()["state"], "asleep")
        why = self.ev("session.wake_requested", "maps", **OWN)
        self.assertIn("hub session model maps default", str(why))
        self.assertEqual(self.sess()["state"], "asleep")
        why = self.ev("session.requested", "maps", cwd="/home/x/maps", **OWN)   # a revive
        self.assertIn("hub engines allow codex", str(why))

    def test_the_notice_goes_when_it_comes_up(self):
        self.off()
        self.write()
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.assertEqual([a["id"] for a in self.did("owner_resolved")], ["engine_off:maps"])
        self.ev("session.started", "maps")
        [mid] = self.owners()
        self.ev("turn.started", "maps", marker=mid)
        self.ev("turn.result", "maps", text="done")
        self.off()
        self.assertEqual(self.sess()["state"], "asleep")
        self.write("again")
        self.assertEqual(len(self.did("owner_notice")), 1)   # a new sleep: told again
        self.ev("session.model_set", "maps", model="default", **OWN)
        self.assertEqual([a["id"] for a in self.did("owner_resolved")], ["engine_off:maps"])

    def test_a_new_codex_model_is_refused_while_codex_is_off(self):
        self.off()
        self.assertIsNotNone(self.ev("session.model_set", "hub", model="codex/gpt-9-astra", **OWN))

    def test_the_daemon_writes_the_notice_with_whom_and_the_button(self):
        from core import daemon
        recorded = []

        class Hub:
            def record(self, type, entity=None, data=None, **kw):
                recorded.append((type, data))

        self.off()
        self.write()
        [told] = self.did("owner_notice")
        daemon.Hub.execute(Hub(), told)
        [(kind, data)] = recorded
        self.assertEqual((kind, data["session"], data["engine_off"]["to"], data["source"], data["id"]),
                         ("owner.notify", "maps", "claude", "engines", "engine_off:maps"))
        self.assertIsNone(told["session"])   # not an action on the session's process
        st, _, why = reducer.reduce(self.st, {"seq": 999, "ts": 999, "type": kind, "entity": None, "data": data})
        self.assertIsNone(why)
        daemon.Hub.execute(Hub(), {"do": "owner_resolved", "session": None, "id": "engine_off:maps"})
        kind, data = recorded[-1]
        self.assertEqual((kind, data["id"]), ("owner.notify_resolved", "engine_off:maps"))
        _, _, why = reducer.reduce(st, {"seq": 1000, "ts": 1000, "type": kind, "entity": None, "data": data})
        self.assertIsNone(why)


class EngineOffButton(unittest.TestCase):
    """The bot's "Move to Claude Code" under the core's notice: the same session.model_set default as the model menu."""

    def setUp(self):
        import os
        import tempfile
        import platforms
        from core import journal
        from modules.telegram import bot as tg
        from tests.test_telegram import OWNER, FakeBotApi
        self.dir = tempfile.mkdtemp(prefix="hub-engine-tg-")
        self.addCleanup(platforms.current.rmtree, self.dir)
        self.state = os.path.join(self.dir, "state")
        old = os.environ.get("HUB_TELEGRAM_CONFIG")
        os.environ["HUB_TELEGRAM_CONFIG"] = os.path.join(self.dir, "telegram.json")
        self.addCleanup(lambda: os.environ.__setitem__("HUB_TELEGRAM_CONFIG", old) if old is not None
                        else os.environ.pop("HUB_TELEGRAM_CONFIG", None))
        tg.save_config({"token": "1:x", "owners": [OWNER]})
        self.fake = FakeBotApi()
        self.addCleanup(self.fake.server.server_close)
        self.addCleanup(self.fake.server.shutdown)
        self.j = journal.Journal(os.path.join(self.state, "journal.jsonl"))
        self.j.append("session.requested", "hub", {"cwd": "/w", "session_id": "h", "kind": "hub"})
        self.bot = tg.Bot(self.state, tg.Api("1:x", base=self.fake.base))
        self.bot.spec_wait = 0
        self.bot.catch_up()
        self.owner = OWNER

    def buttons(self):
        return [b for b in self.fake.sent() if b.get("reply_markup", {}).get("inline_keyboard")]

    def engines(self, *allowed):
        self.j.append("engines.set", None, {"main": "claude", "allowed": list(allowed), "channel": "core",
                                            "owner": False})
        self.j.append("codex.host", None, {"on": "codex" in allowed, "channel": "core", "owner": False})

    def asleep_on_codex(self):
        own = {"channel": "cli", "owner": True}
        self.engines("claude", "codex")
        self.j.append("session.requested", "maps", {"cwd": "/home/x/maps", "session_id": "s-m", **own})
        self.j.append("session.model_set", "maps", {"model": "codex/gpt-9-astra", **own})
        self.j.append("session.started", "maps", {})
        self.j.append("session.started", "maps", {})
        self.engines("claude")
        self.bot.tick()
        self.assertEqual(self.bot.reader.state["sessions"]["maps"].get("engine_off"), "codex")

    def press(self, data, cid="q1"):
        import os
        from core import spool
        self.bot.on_callback({"id": cid, "data": data, "from": {"id": self.owner},
                              "message": {"chat": {"id": self.owner, "type": "private"}}})
        taken = spool.take(os.path.join(self.state, "spool"))
        for path, _ in taken:
            os.unlink(path)
        return [i for _, i in taken if i["type"] == "session.model_set"]

    def test_the_button_moves_the_session_to_the_main_engine(self):
        self.asleep_on_codex()
        off = {"session": "maps", "engine": "codex", "to": "claude"}
        self.j.append("owner.notify", None, {"title": "Codex is off", "id": "engine_off:maps", "session": "maps",
                                             "text": "maps runs on Codex", "engine_off": off}, src="core")
        self.bot.tick()
        [sent] = self.buttons()
        key = sent["reply_markup"]["inline_keyboard"][0][0]
        self.assertEqual(key["text"], "Move to Claude Code")
        [asked] = self.press(key["callback_data"])
        self.assertEqual((asked["entity"], asked["data"]["model"], asked["data"]["owner"]), ("maps", "default", True))
        self.engines("claude", "codex")   # Codex on again: maps comes up on its own conversation
        self.bot.tick()
        self.assertEqual(self.press(key["callback_data"], "q2"), [])   # the old button moves nothing
        # a session's own notice with the same fields gets no button: only the core's
        self.j.append("owner.notify", "maps", {"title": "x", "id": "y", "text": "move?", "engine_off": off},
                      src="session")
        self.bot.tick()
        self.assertEqual(len(self.buttons()), 1)


class Doctor(unittest.TestCase):
    """hub doctor (spec §3.3): a row for each engine the hub has; a tmux hub says its Codex sessions sleep (§6)."""

    def rows(self, engines_cfg, host=None, st=None):
        import json
        import os
        import sys
        import tempfile
        import unittest.mock
        import platforms
        from core import catalog, journal, modcli
        root = tempfile.mkdtemp(prefix="doctor-engines-")
        self.addCleanup(platforms.current.rmtree, root)
        state = os.path.join(root, "state")
        os.makedirs(os.path.join(state, "spool"))
        path = catalog.config_path(state)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            json.dump({"engines": engines_cfg}, f)
        env = {k: v for k, v in os.environ.items() if k != "HUB_HOST"}
        if host:
            env["HUB_HOST"] = host
        with unittest.mock.patch.object(journal, "load_state", lambda state_dir: st or {}), \
                unittest.mock.patch.object(modcli, "codex_checks", lambda state_dir: [("ok", "codex", "asked")]), \
                unittest.mock.patch.dict(os.environ, env, clear=True):
            return [(level, what, detail) for level, what, detail in modcli.checks(state, [sys.executable])
                    if what in ("codex", "claude")]

    def test_a_row_for_each_engine(self):
        both = {"default": "claude", "allowed": ["claude", "codex"]}
        self.assertEqual([r[1] for r in self.rows(both)], ["codex", "claude"])
        self.assertEqual(self.rows(both)[0], ("ok", "codex", "asked"))
        self.assertEqual([r[1] for r in self.rows({"default": "claude", "allowed": ["claude"]})], ["claude"])
        self.assertEqual([r[1] for r in self.rows({"default": "codex", "allowed": ["codex"]})], ["codex"])

    def test_a_tmux_hub_says_codex_sleeps_there(self):
        [codex, claude] = self.rows({"default": "claude", "allowed": ["claude", "codex"]}, host="tmux")
        self.assertEqual((codex[0], codex[1], claude[1]), ("warn", "codex", "claude"))
        self.assertIn("HUB_HOST=tmux", codex[2])
        # from a terminal without hubd's HUB_HOST: the engines hubd bounded to its host say it
        both = {"default": "claude", "allowed": ["claude", "codex"]}
        bounded = {"engines": {"main": "claude", "allowed": ["claude"]}}
        self.assertEqual(self.rows(both, st=bounded)[0][0], "warn")
        self.assertEqual(self.rows(both, st={"engines": {"main": "claude", "allowed": ["claude", "codex"]}})[0],
                         ("ok", "codex", "asked"))


class Daemon(Folding, unittest.TestCase):
    """The daemon's engines.set: from the settings, bounded by this life's host, written only on a change."""

    def hub(self, host, config):
        from core import daemon
        test, recorded = self, []

        class Hub:
            state = property(lambda self: test.st)

            def record(self, type, entity=None, data=None):
                recorded.append((type, dict(data)))
                test.ev(type, entity, **data)

        h = Hub()
        h.host, h.config = host, config
        h.host_engines = lambda main, allowed: daemon.Hub.host_engines(h, main, allowed)
        h.codex_half = lambda allowed: None
        return (lambda: daemon.Hub.engines_mark(h)), recorded

    def test_written_only_on_a_change(self):
        from hosts.codex import MuxHost
        mux = MuxHost(object(), make_codex=object)
        mark, recorded = self.hub(mux, {})
        mark()
        self.assertEqual(recorded, [])   # a Claude hub with no setting: nothing new, as in main
        mark, recorded = self.hub(mux, {"engines": {"default": "claude", "allowed": ["claude", "codex"]}})
        mark()
        mark()
        self.assertEqual([d["allowed"] for _, d in recorded], [["claude", "codex"]])

    def test_the_host_bounds_them(self):
        import types
        from hosts.codex import CodexHost
        tmux = types.SimpleNamespace()   # no Codex half
        mark, recorded = self.hub(tmux, {"engines": {"default": "claude", "allowed": ["claude", "codex"]}})
        mark()
        self.assertEqual(recorded, [])   # Claude only: the same as the earlier marks
        whole = CodexHost.__new__(CodexHost)
        whole.all_sessions = True
        mark, recorded = self.hub(whole, {"engines": {"default": "codex", "allowed": ["codex", "claude"]}})
        mark()
        self.assertEqual([(d["main"], d["allowed"]) for _, d in recorded], [("codex", ["codex"])])   # claude: a restart


class Waits(Folding, unittest.TestCase):
    """daemon.wait_engine: a spawn on a turned-off engine waits; one on Codex waits while the half is being made."""

    def hub(self, host):
        from core import daemon
        test = self

        class Hub:
            state = property(lambda self: test.st)
            delayed = []

            def clock(self):
                return 100.0

            def record(self, type, entity=None, data=None):
                self.recorded.append((type, entity, dict(data)))
                test.ev(type, entity, **data)

            def codex_signed(self):   # asked only for a new hub's session that never ran (core/firstrun.py launch)
                raise AssertionError("the sign-in was asked of a session that ran")

        h = Hub()
        h.host = host
        h.delayed, h.recorded = [], []
        return h, (lambda action: daemon.Hub.wait_engine(h, action))

    def test_a_held_spawn_on_an_engine_turned_off_since_sleeps(self):
        self.ev("session.requested", "hub", cwd="/home/x/hub", session_id="s-h", kind="hub", **OWN)
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        self.ev("codex.host", None, on=True, **CORE)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-m", **OWN)
        self.ev("session.model_set", "maps", model="codex/gpt-9-astra", **OWN)
        self.ev("session.started", "maps")   # the relaunch for its new model: the spawn the daemon holds
        held = next(a for a in self.acts if a.get("do") == "spawn")   # delayed (the Codex half in the making)
        self.ev("engines.set", None, main="claude", allowed=["claude"], **CORE)
        self.assertEqual(self.st["sessions"]["maps"]["state"], "starting")
        h, wait = self.hub(object())
        self.assertTrue(wait(held))
        self.assertEqual((h.delayed, [r[:2] for r in h.recorded]), ([], [("session.engine_off", "maps")]))
        self.assertEqual((self.st["sessions"]["maps"]["state"], self.st["sessions"]["maps"]["engine_off"]),
                         ("asleep", "codex"))
        self.assertFalse(wait({"do": "spawn", "session": "docs", "engine": "claude"}))
        self.assertFalse(wait({"do": "spawn", "session": "old"}))   # an action of a core before the record
        self.assertIsNotNone(self.ev("session.engine_off", "hub", engine="codex", **OWN))   # only the core

    def test_the_codex_half_in_the_making_holds_the_spawn(self):
        from hosts.codex import MuxHost
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], **CORE)
        started = []
        mux = MuxHost(object(), make_codex=object)
        object.__setattr__(mux, "codex_start", lambda: started.append(1))   # past MuxHost's own __setattr__
        h, wait = self.hub(mux)
        self.assertTrue(wait({"do": "spawn", "session": "maps", "engine": "codex"}))
        self.assertEqual(started, [1])
        held = h.delayed[-1][1]
        self.assertEqual(held["half_since"], 100.0)
        # a half that does not come up: after CODEX_HALF_WAIT the spawn goes and makes it itself — one that cannot be
        # made fails as a spawn does (host.error), the session is not held in "starting" for good
        from core import daemon
        self.assertFalse(wait({**held, "half_since": 100.0 - daemon.CODEX_HALF_WAIT}))
        mux.codex   # made
        self.assertFalse(wait({"do": "spawn", "session": "maps", "engine": "codex"}))

    def test_codex_turned_on_later_is_made_in_the_background(self):
        """A hub that started with Claude only: the tick after `hub engines allow codex` does not make the Codex half
        itself (its app-server, seconds) — it starts it in the background; only the start makes it at once."""
        from core import daemon
        from hosts.codex import MuxHost
        made, started = [], []
        mux = MuxHost(object(), make_codex=lambda: made.append(1) or object())
        object.__setattr__(mux, "codex_start", lambda: started.append(1))
        h, _ = self.hub(mux)
        daemon.Hub.codex_half(h, False)   # the start: Claude only
        daemon.Hub.codex_half(h, True)    # a tick after Codex was turned on
        self.assertEqual((made, started), ([], [1]))
        h2, _ = self.hub(MuxHost(object(), make_codex=lambda: made.append(1) or object()))
        daemon.Hub.codex_half(h2, True)   # a hub with Codex: made at its start, as before
        self.assertEqual(made, [1])

    def test_a_pool_folder_does_not_make_the_half_in_the_tick(self):
        from hosts.codex import MuxHost
        made, started = [], []
        mux = MuxHost(object(), make_codex=lambda: made.append(1) or object())
        object.__setattr__(mux, "codex_start", lambda: started.append(1))
        self.assertEqual(mux.prepare_codex("/home/x/acc"), (False, None))   # «being prepared»: the spawn waits
        self.assertEqual((made, started), ([], [1]))
        # a spawn wait_engine let go after CODEX_HALF_WAIT is not held a second time for the folder
        from core import daemon
        self.assertIsNone(self.ev("codex.pool", None, profiles=[{"name": "acc", "home": "/home/x/acc"}], **CORE))
        h, _ = self.hub(mux)
        self.assertFalse(daemon.Hub.wait_codex_folder(h, {"do": "spawn", "session": "maps", "engine": "codex",
                                                          "home": "/home/x/acc"}))
        self.assertEqual(h.delayed, [])
        # an action of a core before the record (no engine): wait_engine did not hold it — the folder wait does
        self.assertTrue(daemon.Hub.wait_codex_folder(h, {"do": "spawn", "session": "maps", "home": "/home/x/acc"}))


class Mux(unittest.TestCase):
    """The host: the session's engine picks the half; the Codex half is made at its first use only."""

    def test_the_half_by_the_engine(self):
        from hosts.codex import MuxHost
        self.assertEqual(MuxHost.half("codex", "opus"), "codex")      # the record wins over the model
        self.assertEqual(MuxHost.half("claude", "codex/gpt-9"), "stream")
        self.assertEqual(MuxHost.half(None, "codex/gpt-9"), "codex")   # an action of a core before the record
        self.assertEqual(MuxHost.half(None, "codex/gpt-9", liaison=True), "stream")

    def test_a_claude_hub_never_makes_the_codex_half(self):
        from hosts.codex import MuxHost
        made = []

        class Stream:
            procs = {}

            def stamped(self):
                return 5.0, [(1.0, "turn.started", "maps", {})]

            def sessions(self):
                return ["maps"]

            def leaving(self, name, session_id=None):
                return False

            def reap(self, pid, session_id):
                return False

            def shutdown(self, wait=8.0, final=False):
                pass

            def kill_server(self):
                pass

            def resumable(self, name, sess):
                return None

        mux = MuxHost(Stream(), make_codex=lambda: made.append(1))
        mux.modules = "mods"
        self.assertEqual(mux.stamped(), (5.0, [(1.0, "turn.started", "maps", {})]))
        self.assertEqual(mux.sessions(), ["maps"])
        self.assertFalse(mux.leaving("maps") or mux.reap(1, "s"))
        self.assertIsNone(mux.resumable("maps", {"engine": "claude", "model": "codex/x"}))
        mux.shutdown()
        mux.kill_server()
        self.assertEqual(made, [])

    def test_the_codex_half_gets_what_was_plugged_in_before_it(self):
        from hosts.codex import MuxHost

        class Half:
            procs = {}

        mux = MuxHost(Half(), make_codex=Half)
        mux.modules = "mods"
        self.assertEqual(mux.codex.modules, "mods")
        self.assertIs(mux.codex, mux.codex)

    def test_a_value_plugged_in_while_the_half_is_made_reaches_it(self):
        """hubd plugs in from its thread while codex_start makes the half in the background: the new value reaches the
        half, the plug-in of the others is not cut short, and the half is not used before it has all of them."""
        import threading
        from hosts.codex import MuxHost
        inside, go, seen = threading.Event(), threading.Event(), {}

        class Stream:
            procs = {}

        class Half(Stream):   # the Codex half: its plug-in stops midway while hubd sets another value
            def __setattr__(self, attr, value):
                if attr == "modules" and not inside.is_set():
                    seen["published"] = mux.codex_ready()
                    inside.set()
                    go.wait(2)   # hubd's set happens now, mid plug-in
                object.__setattr__(self, attr, value)

        mux = MuxHost(Stream(), make_codex=Half)
        mux.modules = "mods"
        mux.tool_flags = "flags"
        maker = threading.Thread(target=lambda: mux.codex)
        maker.start()
        self.assertTrue(inside.wait(2))
        setter = threading.Thread(target=setattr, args=(mux, "session_env", "env"))
        setter.start()
        setter.join(0.3)
        go.set()
        maker.join(2)
        setter.join(2)
        self.assertFalse(seen["published"])
        half = mux._codex
        self.assertEqual((half.modules, half.tool_flags, half.session_env), ("mods", "flags", "env"))


if __name__ == "__main__":
    unittest.main()
