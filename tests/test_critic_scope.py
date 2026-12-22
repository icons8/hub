"""What a critic may read (core/criticscope.py, core/criticroute.py, hooks/critic_guard.py, hosts/codex_critic.py): the draft, the --evidence files and the folder it was given are open,
everything else — a neighbour folder, the home folder, a link outward, a file beside the evidence — is closed by the
engine's means. The fold and the daemon's side are played as in tests/test_critic.py; no model is called."""
import tests  # noqa: F401 — ignore this machine's settings
import inspect
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import criticflow, criticroute, reducer
from hosts.codex import CodexHost
from hosts.streamjson import StreamHost
from tests import test_critic as flow
from tests.fakes import can
from tests.fakes import lang  # noqa: F401 — the tests' language

try:
    from core import criticscope
    from hosts import codex_critic
except ImportError:   # the code before the list: the tests that go through the hub's own way still run and are red
    criticscope = codex_critic = None

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
GUARD = os.path.join(REPO, "hooks", "critic_guard.py")
FAKES = os.path.join(REPO, "tests", "fakes")


class Folders(unittest.TestCase):
    """work/maps (own, spec.md), work/tiles (a neighbour), work/ev (load.txt and a file beside it), a link outward."""

    def setUp(self):
        self.root = os.path.realpath(tempfile.mkdtemp(prefix="critic-scope-"))
        self.addCleanup(platforms.current.rmtree, self.root)
        self.home = self.put("home/notes.txt", "x")
        self.enterContext(mock.patch.dict(os.environ, {"HOME": self.at("home"), "USERPROFILE": self.at("home")}))
        self.state_dir = self.at("state")
        os.makedirs(self.state_dir)
        self.own, self.draft = self.at("work/maps"), self.put("work/maps/spec.md", "Move the cache to Redis.")
        self.neighbour = self.put("work/tiles/keys.txt", "x")
        self.load, self.beside = self.put("work/ev/load.txt", "x"), self.put("work/ev/other.txt", "x")
        self.link = self.at("work/maps/out")
        self.symlink(self.at("work/tiles"), self.link)

    def at(self, path):
        return os.path.join(self.root, *path.split("/"))

    def put(self, path, text):
        path = self.at(path)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
        return path

    def symlink(self, to, link):
        if not can.symlink():
            self.skipTest("no right to make links here")
        os.symlink(to, link)


class Flow(Folders):
    """A request's whole way through the fold and the daemon's side (tests/test_critic.Flow, on real folders)."""
    ask, answer, req, ev = flow.Flow.ask, flow.Flow.answer, flow.Flow.req, flow.Flow.ev

    def setUp(self):
        super().setUp()
        self.st, self.seq, self.actions, self.ts, self.unready = reducer.empty(), 0, [], 1000.0, {}
        self.cfg = {"critic": {"enabled": True, "use": {"model": "opus", "effort": "high"}},
                    "engines": {"default": "claude", "allowed": list(flow.BOTH)}}
        self.ev("engines.set", None, main="claude", allowed=list(flow.BOTH), **flow.CORE)
        for name, cwd in (("hub", self.at("home")), ("maps", self.own)):
            self.session(name, cwd)

    def session(self, name, cwd, raised_by=None):
        self.ev("session.requested", name, cwd=cwd, session_id=f"s-{name}", **flow.OWNER)
        self.ev("session.started", name, session_id=f"s-{name}")
        if raised_by:
            self.st["sessions"][name].update(role="executor", raised_by=raised_by)

    def daemon(self, acts):
        state = {"state_dir": self.state_dir} if "state_dir" in inspect.signature(criticroute.route).parameters else {}
        for a in acts:
            if a.get("do") == "critic_route":
                criticroute.route(self.st, self.cfg, flow.BOTH, None, lambda e: self.unready.get(e),
                                  lambda t, e, d: self.ev(t, e, **d), a["id"], a.get("spare"), a.get("why"), **state)
            elif a.get("do") == "critic_done":
                criticroute.done(lambda t, e, d: self.ev(t, e, **d), a)


class Opened(Flow):
    """What a request opens: the critic's launch carries it, the engine holds it."""

    def spawned(self):
        return [a for a in self.actions if a.get("do") == "spawn" and a["session"] == "critic-maps"][-1]

    def test_an_evidence_file_opens_itself_not_its_folder(self):
        self.ask(evidence=[self.load])
        self.assertEqual((self.spawned()["cwd"], self.spawned()["critic_dirs"]), (self.own, [self.load]))

    def test_a_draft_elsewhere_and_a_link_are_opened_by_their_real_path(self):
        link = self.at("work/ev/draft-link.md")
        self.symlink(self.neighbour, link)
        self.ask(path=link)
        self.assertEqual(self.spawned()["critic_dirs"], [self.neighbour])
        self.assertIn(f"Draft: {self.neighbour}", self.st["messages"][self.req()["brief"]]["text"])

    def test_the_dir_replaces_the_own_folder(self):
        self.ask(folder=self.at("work/ev"))
        self.assertEqual((self.spawned()["cwd"], self.spawned()["critic_dirs"]), (self.at("work/ev"), [self.draft]))

    def test_a_folder_that_holds_the_home_or_the_hub_is_not_given(self):
        for n, folder in enumerate((self.at("home"), self.root, self.state_dir)):
            self.ask(f"c{n}", folder=folder)
            self.assertEqual(self.req(f"c{n}")["state"], "failed", folder)
            self.assertIn("too wide", self.req(f"c{n}")["why"])
        self.assertNotIn("critic-maps", self.st["sessions"])

    def test_a_session_in_the_home_folder_gets_an_empty_one(self):
        self.session("chat", self.at("home"))
        self.ask(by="chat")
        cwd = self.st["sessions"]["critic-chat"]["cwd"]
        self.assertEqual(os.listdir(cwd), [])
        self.assertIn("only the draft and the evidence", self.st["messages"][self.req()["brief"]]["text"])

    def test_on_windows_a_critic_picked_on_codex_goes_to_claude_and_its_answer_says_why(self):
        with mock.patch.object(platforms.current, "APP_OS", "windows"):
            self.unready["codex"] = codex_critic.refusal(self.state_dir)
        self.cfg["critic"]["use"] = {"model": "codex/gpt-6", "effort": "high"}
        self.ask()
        self.assertEqual((self.req()["engine"], self.req()["state"]), ("claude", "running"))
        self.assertIn("Codex cannot limit what a critic reads on Windows", criticflow.who(self.req()))

    def test_another_list_of_evidence_keeps_the_conversation(self):
        self.ask()
        first = self.st["sessions"]["critic-maps"]["session_id"]
        self.answer()
        self.ask("c2", evidence=[self.load])
        sess = self.st["sessions"]["critic-maps"]
        self.assertEqual((sess["session_id"], sess["critic_dirs"], self.req("c2")["round"]), (first, [self.load], 2))

    def test_a_critic_awake_with_an_earlier_list_does_not_get_the_next_brief(self):
        """The owner woke it: its process holds the earlier round's list. The next request's brief waits for the process
        with its own one."""
        self.ask(evidence=[self.load])
        self.answer()
        self.ev("session.requested", "critic-maps", **flow.OWNER)
        self.ev("session.started", "critic-maps", session_id=self.st["sessions"]["critic-maps"]["session_id"])
        self.assertEqual(self.st["sessions"]["critic-maps"]["state"], "idle")
        self.actions.clear()
        self.ask("c2")
        brief = self.req("c2")["brief"]
        order = [a["do"] for a in self.actions if a.get("session") == "critic-maps"
                 and (a["do"] in ("spawn", "release") or a.get("message") == brief)]
        self.assertTrue(order and order[0] in ("spawn", "release"), self.actions)


class Guard(Folders):
    """The Claude critic's hook as Claude Code runs it: a process, its call on stdin, the list in its environment."""

    def setUp(self):
        super().setUp()
        self.env = {k: v for k, v in os.environ.items() if k != "HUB_CRITIC_READ"}
        self.env["HUB_CRITIC_READ"] = json.dumps([self.own, self.load])

    def call(self, tool, env=None, **inp):
        got = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_name": tool, "tool_input": inp,
                                                                       "cwd": self.own}),
                             capture_output=True, text=True, env=env or self.env, timeout=60)
        out = json.loads(got.stdout or "{}").get("hookSpecificOutput") or {}
        return out.get("permissionDecision") or "allow"   # nothing said: Claude Code goes on with the call

    def test_the_list_is_open(self):
        for tool, inp in (("Read", {"file_path": self.draft}), ("Read", {"file_path": self.load}),
                          ("Grep", {"pattern": "Redis"}), ("Grep", {"pattern": "x", "path": self.load}),
                          ("Glob", {"pattern": "**/*.md"}), ("Glob", {"pattern": os.path.join(self.own, "*.md")})):
            self.assertEqual(self.call(tool, **inp), "allow", (tool, inp))

    def test_a_neighbour_the_home_a_link_outward_and_what_lies_beside_the_evidence_are_closed(self):
        up = os.path.join(self.own, "..", "tiles")
        for tool, inp in (("Read", {"file_path": self.neighbour}), ("Read", {"file_path": self.home}),
                          ("Read", {"file_path": "~/notes.txt"}), ("Read", {"file_path": self.beside}),
                          ("Read", {"file_path": os.path.join(self.link, "keys.txt")}),
                          ("Read", {"file_path": os.path.join(up, "keys.txt")}),
                          ("Read", {"file_path": "../tiles/keys.txt"}), ("Read", {"file_path": " " + self.neighbour}),
                          ("Grep", {"pattern": "x", "path": self.at("work")}), ("Grep", {"pattern": "x", "path": self.link}),
                          ("Grep", {"pattern": "x", "path": "~"}), ("Grep", {"pattern": "x", "path": self.at("work/ev")}),
                          ("Glob", {"pattern": "*", "path": self.at("work/ev")}), ("Glob", {"pattern": "../tiles/*"}),
                          ("Glob", {"pattern": os.path.join(self.at("work"), "t*", "*")}),
                          ("Glob", {"pattern": "~/*"})):
            self.assertEqual(self.call(tool, **inp), "deny", (tool, inp))

    def test_a_pattern_that_starts_in_a_link_outward_is_closed(self):
        name = os.path.relpath(self.link, self.own)
        self.assertNotIn("..", name)   # the link lies in the folder, only its other end does not
        for tool, inp in (("Glob", {"pattern": name + "/*"}), ("Glob", {"pattern": name + "/keys.txt"}),
                          ("Glob", {"pattern": name + "/k*", "path": self.own}), ("Glob", {"pattern": f"./{name}/**"}),
                          ("Grep", {"pattern": "x", "glob": name + "/**"})):
            self.assertEqual(self.call(tool, **inp), "deny", (tool, inp))
        for tool, inp in (("Glob", {"pattern": "src/*.py"}), ("Grep", {"pattern": "x", "glob": "*.{md,py}"}),
                          ("Grep", {"pattern": "x", "glob": "/src/*.py"})):
            self.assertEqual(self.call(tool, **inp), "allow", (tool, inp))

    def test_with_no_list_nothing_is_open(self):
        for value in (None, "", "{", '"x"', '["work"]'):
            env = {k: v for k, v in self.env.items() if k != "HUB_CRITIC_READ"}
            if value is not None:
                env["HUB_CRITIC_READ"] = value
            self.assertEqual(self.call("Read", env=env, file_path=self.draft), "deny", value)

    def test_a_folder_replaced_by_a_link_since_opens_nothing(self):
        moved = self.at("work/moved")
        os.makedirs(moved)
        env = {**self.env, "HUB_CRITIC_READ": json.dumps([moved])}
        os.rmdir(moved)
        self.symlink(self.at("work/tiles"), moved)
        self.assertEqual(self.call("Read", env=env, file_path=os.path.join(moved, "keys.txt")), "deny")


class Claude(Folders):
    def test_the_launch_gives_the_hook_the_list_and_grants_nothing_itself(self):
        argv = self.at("argv")
        host = StreamHost(self.state_dir, claude=(sys.executable, os.path.join(FAKES, "fake_claude_stream.py")),
                          env={"FAKE_ARGV_DIR": argv})
        self.addCleanup(host.kill_server)
        with mock.patch("subprocess.Popen", side_effect=OSError("not started in a test")) as popen:
            with self.assertRaises(OSError):
                host.spawn("critic-maps", "s-1", cwd=self.own, critic=True, critic_dirs=[self.load], model="opus")
        cmd, env = popen.call_args.args[0], popen.call_args.kwargs["env"]
        self.assertEqual(json.loads(env["HUB_CRITIC_READ"]), [self.own, self.load])
        self.assertNotIn("--add-dir", cmd)
        self.assertNotIn("--allowedTools", cmd)
        self.assertEqual(popen.call_args.kwargs["cwd"], self.own)
        self.assertEqual(env["CLAUDE_CODE_DISABLE_FILE_MENTIONS"], "1")   # an @path in the text opens a file with no call

    def test_a_critic_whose_folder_is_gone_starts_in_an_empty_one_not_at_home(self):
        self.assertEqual(os.listdir(criticscope.place(self.at("work/gone"), self.state_dir)), [])
        self.assertEqual(os.listdir(criticscope.place(self.at("home"), self.state_dir)), [])


class Codex(Folders):
    """The thread of a critic stands under a permission profile with the list; a codex that cannot hold it is refused."""

    def host(self, **env):
        host = CodexHost(self.state_dir, codex=(sys.executable, os.path.join(FAKES, "fake_codex.py")),
                         env={"FAKE_ARGV_DIR": self.at("argv"), **env})
        self.addCleanup(host.kill_server)
        return host

    def start(self, host):
        host.spawn("critic-maps", "s-1", cwd=self.own, critic=True, critic_dirs=[self.load], model="codex/gpt-test")
        return host.procs["critic-maps"]

    def test_its_thread_may_read_the_list_only(self):
        with mock.patch.object(codex_critic, "refusal", return_value=None):
            params = self.start(self.host()).start_params
        self.assertNotIn("sandbox", params)   # it would replace the profile and open every file
        self.assertEqual((params["permissions"], params["approvalPolicy"]), ("critic", "never"))
        profile = params["config"]["permissions"]["critic"]
        opened = {p for p, how in profile["filesystem"].items() if how == "read"}
        self.assertTrue({":minimal", self.own, self.load} <= opened)
        self.assertEqual(opened - {":minimal", self.own, self.load}, {os.path.realpath(sys.executable)})   # codex itself
        self.assertFalse(profile["network"]["enabled"])
        self.assertEqual(params["config"]["shell_environment_policy"]["inherit"], "none")

    def test_a_codex_that_cannot_limit_reading_does_not_start(self):
        host = self.host()
        with mock.patch.object(codex_critic, "refusal", return_value="Codex cannot limit what a critic reads"):
            with self.assertRaisesRegex(RuntimeError, "cannot limit"):
                self.start(host)
        self.assertNotIn("critic-maps", host.procs)

    def test_a_thread_not_under_the_profile_is_ended_before_its_turn(self):
        params = {"permissions": "critic"}
        for answer, ended in (({"activePermissionProfile": {"id": "critic"}}, False), ({}, True),
                              ({"activePermissionProfile": None}, True), ({"activePermissionProfile": {"id": "x"}}, True)):
            proc = mock.Mock()
            codex_critic.response(proc, "critic-maps", "thread/start", params, {"result": answer})
            self.assertEqual(proc.popen.terminate.called, ended, answer)
        proc = mock.Mock()
        codex_critic.response(proc, "maps", "thread/start", {}, {"result": {}})   # not a critic
        self.assertFalse(proc.popen.terminate.called)

    @unittest.skipIf(os.name == "nt", "a shell stand-in; on Windows a critic does not start on Codex at all")
    def test_the_try_tells_a_sandbox_that_holds_from_one_that_does_not(self):
        def codex(name, body):
            path = self.put(name, "#!/bin/sh\n" + body)
            os.chmod(path, 0o755)
            return [path]
        reads_all = 'while [ "$1" != -- ]; do shift; done; shift; exec "$@"\n'
        for name, body, word in (("open", reads_all, "lets a closed file"), ("old", "exit 2\n", "does not take a list"),
                                 ("held", "echo READ-OPEN; echo END\n", None)):
            why = codex_critic.refusal(self.state_dir, codex(name, body), now=1000)
            self.assertEqual(why is None, word is None, why)
            self.assertIn(word or "", why or "")
        self.assertEqual(os.listdir(os.path.join(self.state_dir, "critics")), [])   # nothing left of the tries


if __name__ == "__main__":
    unittest.main()
