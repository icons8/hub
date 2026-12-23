"""What a critic may read (core/criticscope.py, core/criticroute.py, hooks/critic_guard.py, hosts/codex_critic.py): the draft, the --evidence files and the folder it was given are open,
everything else — a neighbour folder, the home folder, a link outward, a file beside the evidence — is closed by the
engine's means. The fold and the daemon's side are played as in tests/test_critic.py; no model is called."""
import tests  # noqa: F401 — ignore this machine's settings
import inspect
import json
import os
import shutil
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
from tools import codex_guard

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

    def closed(self, rid, **req):
        self.ask(rid, **req)
        self.assertEqual(self.req(rid)["state"], "failed", req)
        self.assertIn("closed to a critic", self.req(rid)["why"])

    def test_a_file_in_a_closed_place_is_refused_by_its_real_path(self):
        key, journal = self.put("home/.ssh/id", "x"), self.put("state/journal.jsonl", "{}")
        link = self.at("work/maps/notes.txt")
        self.symlink(key, link)
        for n, path in enumerate((journal, key, link, self.put("home/.claude/.credentials.json", "{}"))):
            self.closed(f"e{n}", evidence=[path])
            self.closed(f"d{n}", path=path)
        self.assertNotIn("critic-maps", self.st["sessions"])

    def test_the_state_folder_is_closed_but_for_where_sessions_work(self):
        for n, path in enumerate(("moddata/mail/token.json", "claude/x.json", "secrets/a", "made-later/x")):
            self.closed(f"f{n}", evidence=[self.put("state/" + path, "x")])
            self.closed(f"g{n}", folder=os.path.dirname(self.at("state/" + path)))
        for n, where in enumerate(("agents", "attachments", "workspaces", "directions")):
            self.put(f"state/{where}/one/a.md", "x")
            self.closed(f"h{n}", folder=self.at("state/" + where))   # everyone's at once
        self.assertNotIn("critic-maps", self.st["sessions"])
        given = self.put("state/attachments/one/a.md", "x")
        self.ask("ok", evidence=[given], folder=self.at("state/agents/one"))
        self.assertEqual((self.req("ok")["state"], self.spawned()["cwd"]), ("running", self.at("state/agents/one")))
        self.assertIn(given, self.spawned()["critic_dirs"])

    def test_a_listed_file_replaced_by_a_link_to_a_key_is_dropped_at_the_launch(self):
        key, link = self.put("home/.ssh/id", "x"), self.at("work/ev/late.txt")
        self.symlink(key, link)
        self.assertEqual(criticscope.readable(self.own, [link, self.load], self.state_dir), [self.own, self.load])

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

    def test_on_linux_no_temporary_folder_is_closed_over_what_is_listed_in_it(self):
        """A closed folder there hides the listed file as well, and the system's minimum opens none of them."""
        with mock.patch.object(platforms.current, "APP_OS", "linux"):
            self.assertNotIn("deny", codex_critic.permissions([self.load], sys.executable)["critic"]["filesystem"].values())
        with mock.patch.object(platforms.current, "APP_OS", "mac"):
            closed = codex_critic.permissions([self.load], sys.executable)["critic"]["filesystem"]
        self.assertEqual((closed[os.path.realpath(tempfile.gettempdir())], closed[self.load]), ("deny", "read"))

    def test_the_program_inside_the_npm_package_is_open_to_codex_itself(self):
        for inside in ("codex/node_modules/@openai", ""):   # npm puts it in the package or beside it
            root = f"npm{len(inside)}/@openai"
            script = self.put(f"{root}/codex/bin/codex.js", "x")
            native = os.path.dirname(self.put(os.path.join(root, inside, "codex-linux-x64", "codex"), "x"))
            opened = codex_critic.permissions([self.own], script)["critic"]["filesystem"]
            self.assertEqual({p for p in opened if p.startswith(self.at(root))}, {script, native})


@unittest.skipIf(os.name == "nt", "shell stand-ins; on Windows a critic does not start on Codex at all")
class Try(Folders):
    """The live try: what it tells apart, on stand-ins for codex."""
    SKIP = 'while [ "$1" != -- ]; do shift; done; shift; '

    def codex(self, name, body, by="/bin/sh"):
        path = self.put(name, f"#!{by}\n{body}\n")
        os.chmod(path, 0o755)
        return [path]

    def why(self, codex):
        return codex_critic.refusal(self.state_dir, codex, now=1000) or ""

    def test_it_tells_a_sandbox_that_holds_from_one_that_does_not(self):
        for name, body, word in (("open", self.SKIP + 'exec "$@"', "lets a closed file"),
                                 ("old", "exit 2", "did not open the listed files"),
                                 ("notemp", "echo READ-OPEN; echo END", "did not open the listed files"),
                                 ("held", "echo READ-OPEN; echo READ-LISTED; echo END", None)):
            why = self.why(self.codex(name, body))
            self.assertEqual(why == "", word is None, why)
            self.assertIn(word or "", why)
        self.assertEqual(os.listdir(os.path.join(self.state_dir, "critics")), [])   # nothing left of the tries

    def test_it_stands_under_the_profile_of_the_thread_with_codex_itself_in_it(self):
        """On Linux codex runs itself again inside the sandbox: its program has to be in the list."""
        codex = self.codex("again", 'case "$*" in *"\\"$0\\"=\\"read\\""*) echo READ-OPEN; echo READ-LISTED; echo END;; '
                                    '*) echo "execvp $0: no such file" >&2;; esac')
        self.assertEqual(self.why(codex), "")

    def test_its_reason_ends_with_what_codex_said(self):
        self.assertIn("bwrap: no namespaces here", self.why(self.codex("said", "echo bwrap: no namespaces here >&2; exit 1")))

    def test_an_unusable_temporary_folder_is_a_reason_not_an_error(self):
        codex = self.codex("held", "echo READ-OPEN; echo READ-LISTED; echo END")
        with mock.patch.object(tempfile, "tempdir", self.at("gone")):
            self.assertIn("could not be tried (FileNotFoundError", self.why(codex))
        self.assertEqual(os.listdir(os.path.join(self.state_dir, "critics")), [])

    def test_codex_gets_the_hubs_path_and_the_shell_inside_the_short_one(self):
        """npm's codex is a script of node, and node is seldom in /usr/bin."""
        seen = self.put("seen.sh", self.SKIP + f'"$@" >/dev/null 2>&1; /bin/sh -c "${{3%%; cat*}}; echo \\$PATH" > {self.at("path")}\n'
                                               "echo READ-OPEN; echo READ-LISTED; echo END\n")
        codex = self.codex("npm", "", by="/usr/bin/env some-node")
        os.chmod(self.put("node-bin/some-node", f'#!/bin/sh\nshift; exec /bin/sh {seen} "$@"\n'), 0o755)
        path = self.at("node-bin") + os.pathsep + os.environ["PATH"]
        with mock.patch.dict(os.environ, {"PATH": path}):
            self.assertEqual(self.why(codex), "")
        with open(self.at("path"), encoding="utf-8") as f:
            self.assertEqual(f.read().strip(), "/usr/bin:/bin")


def real_codex():
    """The machine's codex itself, not the tests' guard before it in PATH (tools/codex_guard.py): the sandbox has to be
    given the program that runs. Its CODEX_HOME is the test's own all the same."""
    found = (shutil.which("codex", path=p) for p in (os.environ.get("PATH") or "").split(os.pathsep) if p)
    return next((c for c in found if c and not codex_guard.is_guard(c)), None)


@unittest.skipUnless(os.name != "nt" and real_codex(), "no codex here")
class RealCodex(Folders):
    """The codex of this machine and its real sandbox: no model is called. Skipped where that sandbox cannot run at all
    (an old codex, a container without namespaces) — told by a run with every file open."""

    def setUp(self):
        super().setUp()
        self.codex = [real_codex()]
        got, said = self.sandbox({"critic": {"filesystem": {":root": "read"}, "network": {"enabled": False}}}, "echo RUNS")
        if "RUNS" not in got:
            self.skipTest(f"codex runs no sandbox here: {said[-300:]}")

    def sandbox(self, profile, script):
        done = subprocess.run([*self.codex, "sandbox", "-P", "critic", "-c", f"permissions={codex_critic._toml(profile)}",
                               "--", "/bin/sh", "-c", script], capture_output=True, text=True, timeout=60, cwd=self.own,
                              env={**os.environ, "CODEX_HOME": self.state_dir}, stdin=subprocess.DEVNULL)
        return done.stdout, done.stderr

    def test_the_try_passes(self):
        self.assertIsNone(codex_critic.refusal(self.state_dir, self.codex))

    def test_a_listed_file_in_a_temporary_folder_is_read_and_what_lies_beside_it_is_not(self):
        """The folders of this test lie in the temporary folder themselves."""
        self.put("work/ev/load.txt", "LISTED")
        self.put("work/ev/other.txt", "BESIDE")
        self.put("home/notes.txt", "AT-HOME")
        profile = codex_critic.permissions([self.own, self.load], os.path.realpath(self.codex[0]))
        got, said = self.sandbox(profile, f"cat spec.md {self.load}; cat {self.beside} {self.home} out/keys.txt; echo END")
        for word, there in (("Redis", True), ("LISTED", True), ("END", True), ("BESIDE", False), ("AT-HOME", False)):
            self.assertEqual(word in got, there, (word, got, said))


if __name__ == "__main__":
    unittest.main()
