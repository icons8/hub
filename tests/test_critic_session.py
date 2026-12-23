"""The critic as a session of the hub (spec d3173829, slice 1): its model is the owner's pick or the earlier settings read
as one (§4.1), a spare model of the other engine (§4), its name; and it only reads (§5) — the Claude critic's command
line (the core's profile, Read/Grep/Glob, dontAsk, no user or project settings, no MCP, its model and effort explicit,
the outside folders by --add-dir), its guard, and the Codex critic's rules file, features and thread. No model is called."""
import tests  # noqa: F401 — ignore this machine's settings
import json
import os
import tempfile
import unittest

from core import critic
from hooks import critic_guard
from hosts import codex_items, codex_rules
from hosts.common import write_hook_settings
from hosts.streamjson import StreamHost

BOTH, CLAUDE, CODEX = ("claude", "codex"), ("claude",), ("codex",)
LISTED = [{"id": "gpt-6-astra", "efforts": ["low", "medium", "high"], "default": True},
          {"id": "gpt-6", "efforts": ["minimal", "low"], "default": False}]


class Model(unittest.TestCase):
    def test_the_earlier_settings_read_as_one_model(self):
        """§4.1: an untouched hub.json meant Codex — Codex where the hub has it, opus where it has none."""
        on = {"critic": {"enabled": True}}
        self.assertEqual(critic.use(on, BOTH, LISTED), {"model": "codex/gpt-6-astra", "effort": "high", "engine": "codex"})
        self.assertEqual(critic.use(on, CLAUDE, LISTED), {"model": "opus", "effort": "high", "engine": "claude"})
        self.assertEqual(critic.use(on, CODEX, LISTED)["model"], "codex/gpt-6-astra")
        claude = {"critic": {"engine": "claude", "claude_model": "sonnet"}}
        self.assertEqual(critic.use(claude, BOTH, LISTED), {"model": "sonnet", "effort": "high", "engine": "claude"})
        self.assertEqual(critic.use({"critic": {"engine": "claude"}}, CODEX, LISTED)["engine"], "codex")   # no Claude there
        own = {"critic": {"model": "gpt-6", "effort": "medium"}}
        self.assertEqual(critic.use(own, BOTH, LISTED), {"model": "codex/gpt-6", "effort": "low", "engine": "codex"})
        self.assertEqual(critic.use(on, BOTH, None)["model"], "codex/gpt-6-astra")   # the list not read yet

    def test_a_codex_model_the_sign_in_has(self):
        """A plan without the default model: the critic takes the sign-in's own default, not a refusal on every request;
        its effort is one the model knows (moved from the one-shot critic's tests)."""
        both = ["low", "medium", "high"]

        def got(listed, own=None):
            rows = None if listed is None else [{"id": i, "efforts": e, "default": d} for i, d, e in listed]
            u = critic.use({"critic": {"enabled": True, **(own or {})}}, CODEX, rows)
            return u["model"][len("codex/"):], u["effort"]
        self.assertEqual(got([("gpt-5-mini", True, both), ("gpt-5", False, both)])[0], "gpt-5-mini")
        self.assertEqual(got([("gpt-5-mini", False, both), ("gpt-5", False, both)])[0], "gpt-5-mini")   # none marked: the first
        self.assertEqual(got([("gpt-5-mini", True, both), ("gpt-6-astra", False, both)])[0], "gpt-6-astra")   # on the plan
        self.assertEqual(got(None)[0], "gpt-6-astra")   # the list not read yet
        # d3193556: no id of the core's own — the deepest the list names, the newest first in Codex's order
        newer = [("gpt-6.2-sol", True, both), ("gpt-6.2-astra", False, both), ("gpt-6-astra", False, both)]
        self.assertEqual(got(newer)[0], "gpt-6.2-astra")
        self.assertEqual(got([("gpt-6.2-astra", True, ["low", "xhigh", "ultra"])], {"effort": "ultra"})[1], "ultra")
        self.assertEqual(got([("gpt-5-mini", True, both)], {"model": "gpt-7"})[0], "gpt-7")   # the owner's word stays
        low = ["low", "medium"]
        self.assertEqual(got([("gpt-5-mini", True, low)]), ("gpt-5-mini", "medium"))   # high asked, medium its top
        self.assertEqual(got([("gpt-5-mini", True, low)], {"effort": "low"})[1], "low")
        self.assertEqual(got([("gpt-5-mini", True, ["high"])], {"effort": "low"})[1], "high")   # none that low
        self.assertEqual(got([("gpt-5-mini", True, [])])[1], "high")   # none listed: as asked

    def test_the_owners_pick_wins_and_its_effort_fits_the_model(self):
        pick = {"critic": {"use": {"model": "opus", "effort": "max"}, "engine": "codex"}}
        self.assertEqual(critic.use(pick, BOTH, LISTED), {"model": "opus", "effort": "max", "engine": "claude"})
        pick = {"critic": {"use": {"model": "codex/gpt-6", "effort": "high"}}}
        self.assertEqual(critic.use(pick, BOTH, LISTED)["effort"], "low")   # the highest it knows below high
        # a pick on an engine the hub does not allow now stays the pick: the spare model takes the request (§4)
        self.assertEqual(critic.use({"critic": {"use": {"model": "opus"}}}, CODEX, LISTED)["engine"], "claude")
        # not a model name: the earlier settings
        self.assertEqual(critic.use({"critic": {"use": {"model": "gpt"}}}, CLAUDE, LISTED)["model"], "opus")
        # an effort picked without a model: for the model the earlier settings give
        self.assertEqual(critic.use({"critic": {"use": {"effort": "low"}}}, CLAUDE, LISTED)["effort"], "low")
        self.assertEqual(critic.use({"critic": {"use": {"effort": "max"}}}, BOTH, LISTED)["effort"], "high")

    def test_the_spare_model_is_the_other_engines_default(self):
        self.assertEqual(critic.spare("codex", BOTH, LISTED), {"model": "opus", "effort": "high", "engine": "claude"})
        self.assertEqual(critic.spare("claude", BOTH, LISTED),
                         {"model": "codex/gpt-6-astra", "effort": "high", "engine": "codex"})
        self.assertIsNone(critic.spare("claude", CLAUDE, LISTED))

    def test_the_name_is_critic_and_the_asking_session(self):
        self.assertEqual(critic.session_name("maps"), "critic-maps")
        long1, long2 = critic.session_name("a" * 50 + "x"), critic.session_name("a" * 50 + "y")
        self.assertLessEqual(len(long1), 40)
        self.assertNotEqual(long1, long2)
        self.assertTrue(critic.is_critic(long1))


class ClaudeCritic(unittest.TestCase):
    def setUp(self):
        self.host = StreamHost(tempfile.mkdtemp(prefix="critic-"), claude=("claude",))

    def test_its_command_line_reads_only(self):
        cmd = self.host.critic_command("critic-maps", "s-1", model="opus", effort="max")
        line = " ".join(cmd)
        for part in ("--permission-mode dontAsk", "--tools Read,Grep,Glob", "--strict-mcp-config",
                     "--model opus", "--effort max", "--session-id s-1"):
            self.assertIn(part, line)
        self.assertEqual(cmd[cmd.index("--setting-sources") + 1], "")   # no user or project settings: their hooks are code
        for grant in ("--add-dir", "--allowedTools"):   # they would open more than the list: only its guard allows a read
            self.assertNotIn(grant, cmd)
        self.assertNotIn("--mcp-config", cmd)
        self.assertNotIn("bypassPermissions", line)
        settings = cmd[cmd.index("--settings") + 1]
        self.assertTrue(settings.endswith("hooks-settings-critic.json"))
        with open(cmd[cmd.index("--append-system-prompt-file") + 1], encoding="utf-8") as f:
            self.assertIn("You are a critic", f.read())
        self.assertIn("--resume", self.host.critic_command("critic-maps", "s-1", resume=True))

    def test_its_level_fits_its_own_model(self):
        """The level is fitted by the critic's model in Claude Code's list, not by the list's default model."""
        from unittest import mock
        import platforms
        from core import modellist, runtime
        d = tempfile.mkdtemp(prefix="critic-list-")
        self.addCleanup(platforms.current.rmtree, d)
        modellist.write(d, "claude", [{"id": "haiku", "title": "Haiku", "efforts": ["low", "high"], "default": True},
                                      {"id": "opus", "title": "Opus", "efforts": ["low", "high", "max"], "default": False}])
        with mock.patch.object(runtime, "state_dir", return_value=d):
            cmd = self.host.critic_command("critic-maps", "s-1", model="opus", effort="max")
            self.assertEqual(cmd[cmd.index("--effort") + 1], "max")
            cmd = self.host.critic_command("critic-maps", "s-1", model="haiku", effort="max")
            self.assertEqual(cmd[cmd.index("--effort") + 1], "high")

    def test_its_guard_comes_first_on_every_tool(self):
        path = write_hook_settings(os.path.join(tempfile.mkdtemp(), "h.json"), critic=True)
        with open(path, encoding="utf-8") as f:
            first = json.load(f)["hooks"]["PreToolUse"][0]
        self.assertEqual(first["matcher"], "*")
        self.assertIn("critic_guard.py", json.dumps(first))

    def test_the_guard_lets_only_reading_through(self):
        own = os.path.realpath(tempfile.mkdtemp())
        for tool, inp in (("Read", {"file_path": os.path.join(own, "a.txt")}), ("Grep", {"pattern": "x"}),
                          ("Glob", {"pattern": "**/*.py"})):
            self.assertIsNone(critic_guard.reason(tool, inp, own, [own]))
        for tool in ("Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch", "AskUserQuestion", "Agent",
                     "mcp__x__y", "Skill"):
            self.assertEqual(critic_guard.reason(tool, {}), critic_guard.WHY, tool)


class CodexCritic(unittest.TestCase):
    def test_its_hook_refuses_an_edit_a_question_and_hub(self):
        self.assertIsNone(critic_guard.codex_reason("Bash", {"command": "git log -5 -- core/x.py"}))
        self.assertIsNone(critic_guard.codex_reason("Bash", {"command": "rg -n hub core | head"}))
        # (review, round 4) reading through a shell or an interpreter, with the word hub in it, is reading
        for line in ("bash -lc 'rg -n hub core'", 'bash -lc "grep -rn hub ."', "python3 tools/x.py hub",
                     "node a.js hub", "sh -c 'ls bin | grep hub'"):
            self.assertIsNone(critic_guard.codex_reason("Bash", {"command": line}), line)
        self.assertEqual(critic_guard.codex_reason("Bash", {"command": "cmd /c hub.cmd send owner hi"}),
                         critic_guard.CODEX_WHY)
        for tool, inp in (("apply_patch", {}), ("request_user_input", {}), ("Bash", {"command": "hub send owner hi"}),
                          ("Bash", {"command": "cd /x && /usr/local/bin/hub task run y"}),
                          ("Bash", {"command": "X=1 hub ask"}), ("Bash", {"command": "echo $(hub show)"}),
                          ("Bash", {"command": "env FOO=1 hub show x"}), ("Bash", {"command": "sh -c 'hub status'"}),
                          ("Bash", {"command": "echo x | xargs hub send y"}), ("Bash", {"command": "timeout 30 hub ask"}),
                          ("Bash", {"command": "nohup /x/bin/hub task run z &"}),
                          ("Bash", {"command": "/usr/bin/env hub send owner hi"}), ("Bash", {"command": "env -u X hub ask"}),
                          ("Bash", {"command": "timeout -s KILL 5 hub show"}), ("Bash", {"command": "exec -a x hub status"}),
                          ("Bash", {"command": "bash -lc 'hub status'"}), ("Bash", {"command": "sudo -u me hub ask"}),
                          ("Bash", {"command": "python3 /x/bin/hub gist y"}),
                          ("Bash", {"command": "python3.12 ~/x/bin/hub send a b"}),   # portable: a line the guard reads
                          ("Bash", {"command": "eval hub show"}), ("Bash", {"command": ". /x/bin/hub"})):
            self.assertEqual(critic_guard.codex_reason(tool, inp), critic_guard.CODEX_WHY, (tool, inp))

    def test_its_rules_file_marks_it_and_carries_no_repo_settings(self):
        state = tempfile.mkdtemp()
        repo = tempfile.mkdtemp()
        params = codex_rules.thread({"cwd": repo}, name="critic-maps", state_dir=state, cwd=repo, mode="dontAsk",
                                    critic=True)
        self.assertEqual((params["approvalPolicy"], params["sandbox"]), ("never", "read-only"))
        with open(os.path.join(state, "sessions", "critic-maps", codex_rules.RULES), encoding="utf-8") as f:
            rules = json.load(f)
        self.assertTrue(rules["critic"])
        self.assertNotIn("settings", rules)

    def test_no_subagents(self):
        self.assertEqual(codex_items.features(critic=True), ())
        self.assertNotEqual(codex_items.features(), ())

    def test_a_sandbox_not_ready_is_the_reason_and_the_spare_claude_takes_the_request(self):
        """Windows without the Codex sandbox set up (spec §4, the Windows probe): the core reads the real readiness of the hub's Codex
        folder; the request goes to the spare model on Claude with that reason, never to a Codex thread without it."""
        from unittest import mock
        from core import criticflow, criticroute, daemon
        from hosts import codex_sandbox
        state_dir, work = tempfile.mkdtemp(), tempfile.mkdtemp()
        home = os.path.abspath(os.path.join(state_dir, "codex-home"))
        self.addCleanup(codex_sandbox._STATE.pop, home, None)
        codex_sandbox._STATE[home] = {"ok": False, "why": "the sandbox setup failed", "codex": None, "env": {},
                                      "args": [], "at": 0}
        hub = mock.Mock(host=StreamHost.__new__(StreamHost), state={"sessions": {}}, state_dir=state_dir)
        hub.worked.return_value = True
        with mock.patch.object(daemon, "codex_signed_in", return_value=True):
            why = daemon.Hub.critic_unready(hub, "codex")
            self.assertIn("the sandbox setup failed", why)
            self.assertIsNone(daemon.Hub.critic_unready(hub, "claude"))
            hub.host = object()   # a host without critics refuses on either engine
            self.assertIn("cannot run a critic", daemon.Hub.critic_unready(hub, "claude"))
            hub.host = StreamHost.__new__(StreamHost)
            st = {"critics": {"r1": {"state": "requested", "session": "critic-maps", "by": "maps", "folder": work,
                                     "draft": os.path.join(work, "spec.md"), "evidence": []}}, "sessions": {}}
            facts = []
            criticroute.route(st, {"critic": {"enabled": True}}, ("claude", "codex"), LISTED,
                              lambda engine: daemon.Hub.critic_unready(hub, engine),
                              lambda kind, entity, data: facts.append((kind, data)), "r1", state_dir=state_dir)
            self.assertIn("critic-maps", criticflow.requests(st)["r1"]["session"])
        routed = [d for k, d in facts if k == "critic.routed"]
        self.assertEqual([(d["engine"], d["model"]) for d in routed], [("claude", "opus")], facts)
        self.assertIn("the sandbox setup failed", routed[0].get("instead", ""))


if __name__ == "__main__":
    unittest.main()


class Record(unittest.TestCase):
    """The core's record of a critic: made by the core only, launched with its mark and folders, shown under the asker."""

    def setUp(self):
        from core import reducer
        self.reducer, self.st, self.seq, self.actions = reducer, reducer.empty(), 0, []
        self.ev("engines.set", None, main="claude", allowed=["claude", "codex"], channel="core", owner=False)
        self.ev("session.requested", "maps", cwd="/home/x/maps", session_id="s-maps", channel="web", owner=True)

    def ev(self, type, entity=None, **data):
        self.seq += 1
        self.st, acts, why = self.reducer.reduce(self.st, {"seq": self.seq, "ts": 100 + self.seq, "type": type,
                                                           "entity": entity, "data": data})
        self.actions += acts
        return why

    CRITIC = dict(cwd="/home/x/maps", session_id="s-c1", critic=True, raised_by="maps", model="codex/gpt-6-astra",
                  effort="high", engine="codex", critic_dirs=["/home/x/tiles"])

    def test_the_core_makes_it_and_its_launch_reads_only(self):
        self.ev("session.requested", "critic-maps", channel="core", **self.CRITIC)
        sess = self.st["sessions"]["critic-maps"]
        self.assertTrue(sess["critic"])
        self.assertEqual((sess["raised_by"], sess["model"], sess["tools"]), ("maps", "codex/gpt-6-astra", []))
        spawn = [a for a in self.actions if a.get("do") == "spawn" and a["session"] == "critic-maps"][-1]
        self.assertTrue(spawn["critic"])
        self.assertEqual(spawn["critic_dirs"], ["/home/x/tiles"])
        self.assertEqual(spawn["model"], "codex/gpt-6-astra")
        self.assertNotIn("profile", spawn)
        from core.views import Reader
        views = Reader()
        views.state = self.st
        row = next(s for s in views.snapshot(now=200)["sessions"] if s["name"] == "critic-maps")
        self.assertTrue(row["critic"])
        self.assertEqual(row["raised_by"], "maps")

    def test_a_session_cannot_make_itself_a_critic(self):
        why = self.ev("session.requested", "critic-maps", channel="web", owner=True, **self.CRITIC)
        self.assertIn("critics'", why)   # the names critic-… are the core's critics'
        self.assertNotIn("critic-maps", self.st["sessions"])
        self.ev("session.requested", "maps-critic", channel="core", **self.CRITIC)   # not a critic's name
        self.assertFalse(self.st["sessions"]["maps-critic"].get("critic"))
