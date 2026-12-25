"""What a critic may read (core/criticscope.py, core/criticroute.py, hooks/critic_guard.py, hosts/codex_critic.py):
the draft, the --evidence files and the folder it was given are open, everything else — a neighbour folder, the home
folder, a link outward, a file beside the evidence — is closed by the engine's means. The fold and the daemon's side are
played as in tests/test_critic.py; no model is called."""
import tests  # noqa: F401 — ignore this machine's settings
import inspect
import json
import ntpath
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

import platforms
from core import critic, criticflow, criticroute, reducer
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

    def test_the_output_of_a_run_and_a_proof_are_open_when_named_and_what_lies_beside_them_is_not(self):
        given = [self.put("state/" + p, "x") for p in ("runs/r-1/out.log", "proof/a.png", "proof/maps/b.png")]
        for n, path in enumerate(("pid.json", "spec.json", "spec.taken.json", "wrap.py", "out.1.log", "in/out.log")):
            self.closed(f"e{n}", evidence=[self.put("state/runs/r-1/" + path, "x")])
        self.closed("top", evidence=[self.put("state/runs/out.log", "x")])
        for n, folder in enumerate(("runs", "runs/r-1", "proof", "proof/maps")):
            self.closed(f"d{n}", folder=self.at("state/" + folder))
        link = self.at("state/runs/r-2/out.log")
        os.makedirs(os.path.dirname(link))
        self.symlink(self.put("state/journal.jsonl", "{}"), link)
        self.closed("link", evidence=[link])
        self.ask("ok", evidence=given)
        self.assertEqual((self.req("ok")["state"], self.spawned()["critic_dirs"]), ("running", sorted(given)))

    def brief(self, rid="c1"):
        return self.st["messages"][self.req(rid)["brief"]]["text"]

    def test_a_session_whose_work_copy_is_gone_gives_the_folder_it_works_in(self):
        """The host starts it in the copy's repo then (hosts/common.existing_cwd): the critic and its brief name that one."""
        repo = self.at("work/repo")
        self.put("work/repo/a.txt", "x")
        self.session("tiles", os.path.join(repo, ".claude", "worktrees", "gone"))
        self.ask(by="tiles")
        self.assertEqual(self.st["sessions"]["critic-tiles"]["cwd"], repo)
        self.assertIn(repo, self.brief())
        self.assertNotIn("gone", self.brief())

    def test_a_daemon_that_names_no_state_folder_gets_the_hubs_own(self):
        """An earlier daemon that takes core/criticroute after an update of the files calls it as it knew it."""
        real = criticroute.route
        with mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state_dir}), mock.patch.object(
                criticroute, "route", side_effect=lambda *a, state_dir=None: real(*a)):
            self.closed("c0", evidence=[self.put("state/journal.jsonl", "{}")])
            self.ask()
            self.assertEqual((self.req()["state"], self.spawned()["cwd"]), ("running", self.own))

    def test_a_folder_that_is_gone_with_nothing_in_its_place_is_said_to_be_empty(self):
        self.session("tiles", self.at("work/gone"))   # its session works at home then
        self.ask(by="tiles")
        self.ask("c2", folder=self.at("work/gone"))
        for rid, name in (("c1", "critic-tiles"), ("c2", "critic-maps")):
            self.assertEqual(os.listdir(self.st["sessions"][name]["cwd"]), [])
            self.assertIn("only the draft and the evidence", self.brief(rid))
            self.assertNotIn("gone", self.brief(rid))

    def test_a_listed_file_replaced_by_a_link_to_a_key_is_dropped_at_the_launch(self):
        key, link = self.put("home/.ssh/id", "x"), self.at("work/ev/late.txt")
        self.symlink(key, link)
        self.assertEqual(criticscope.readable(self.own, [link, self.load], self.state_dir), [self.own, self.load])

    def test_a_listed_file_or_folder_replaced_by_a_link_is_dropped_at_the_launch_wherever_it_leads(self):
        """Codex's sandbox follows a link of its list, so the list is where it is held for both engines."""
        listed = self.put("work/ev/late.txt", "x")
        self.ask(evidence=[listed, self.load])
        cwd, dirs = self.spawned()["cwd"], self.spawned()["critic_dirs"]
        self.assertEqual(criticscope.readable(cwd, dirs, self.state_dir), [self.own, listed, self.load])
        os.unlink(listed)
        self.symlink(self.neighbour, listed)   # an ordinary file, only not the one named
        self.assertEqual(criticscope.readable(cwd, dirs, self.state_dir), [self.own, self.load])
        os.rename(self.own, self.at("work/moved"))
        self.symlink(self.at("work/tiles"), self.own)
        self.assertEqual(os.listdir(criticscope.place(cwd, self.state_dir)), [])

    def test_a_file_claude_code_keeps_for_its_session_is_open_and_the_conversation_beside_it_is_not(self):
        base = "home/.claude/projects/-work-maps/"
        output, note = self.put(base + "s-1/tool-results/out.txt", "x"), self.put(base + "memory/tiles.md", "x")
        for n, path in enumerate(("s-1.jsonl", "s-1/other.txt", "memory.txt")):
            self.closed(f"e{n}", evidence=[self.put(base + path, "x")])
        for n, folder in enumerate(("s-1/tool-results", "memory", "s-1")):
            self.closed(f"d{n}", folder=self.at(base + folder))
        self.ask("ok", evidence=[output, note])
        self.assertEqual((self.req("ok")["state"], self.spawned()["critic_dirs"]), ("running", sorted([output, note])))

    def test_the_folders_this_machine_names_for_claude_and_codex_are_closed_too(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CONFIG_DIR": self.at("other/claude"), "CODEX_HOME": self.at("other/codex")}):
            for n, path in enumerate(("claude/projects/-work/s-1.jsonl", "claude/.credentials.json", "codex/auth.json")):
                self.closed(f"e{n}", evidence=[self.put("other/" + path, "x")])

    def test_what_claude_code_keeps_of_the_owner_and_common_sign_ins_are_closed(self):
        for n, path in enumerate((".claude/history.jsonl", ".claude/file-history/s-1/a", ".claude/backups/.claude.json.1",
                                  ".claude/paste-cache/a.txt", ".netrc", ".git-credentials", ".config/gh/hosts.yml",
                                  ".kube/config", ".docker/config.json")):
            self.closed(f"e{n}", evidence=[self.put("home/" + path, "x")])
        for path in (".claude/skills/maps/SKILL.md", ".config/tiles/a.toml", ".docker/notes.md"):
            self.assertIsNone(criticscope.refused(self.put("home/" + path, "x"), self.state_dir), path)

    def test_the_settings_file_this_machine_names_is_closed(self):
        with mock.patch.dict(os.environ, {"HUB_CONFIG": self.put("other/set/hub.json", "{}")}):
            self.closed("e", evidence=[self.at("other/set/hub.json")])

    def test_another_hub_of_this_machine_is_closed_as_this_one_is(self):
        """The main one and an instance beside it, by the core's own word on where they stand."""
        from core import instance
        with mock.patch.dict(os.environ):
            for key in ("HUB_STATE_DIR", "HUB_CONFIG_DIR", "HUB_CONFIG"):
                os.environ.pop(key, None)
            default = self.at("home/.hub-core")
            config = platforms.current.config_dir()
            with mock.patch.object(platforms.current, "state_dir", return_value=default), \
                    mock.patch.object(instance, "main_state", return_value=default):
                other = instance.folders("team")
                instance.write(other["state"], {"name": "team", "config_dir": other["config"]})
                for n, hub in enumerate((default, other["state"])):
                    for path in ("journal.jsonl", "secrets/a", "agents/one/a.md"):
                        self.put(os.path.relpath(os.path.join(hub, *path.split("/")), self.root), "x")
                    self.closed(f"e{n}", evidence=[os.path.join(hub, "journal.jsonl")])
                    self.closed(f"s{n}", evidence=[os.path.join(hub, "secrets", "a")])
                    self.assertTrue(criticscope.refused(hub, self.state_dir))
                    self.assertIsNone(criticscope.refused(os.path.join(hub, "agents", "one"), self.state_dir))
                for folder in (config, other["config"]):
                    self.assertTrue(criticscope.refused(os.path.join(folder, "hub.json"), self.state_dir), folder)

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


class Places(Flow):
    """The folders the core itself starts sessions in are open to their critic. Their paths are taken from the code that
    makes them: a place moved there is red here (a kind of place that is new is added to places())."""

    def places(self):
        """{what it is: a session's folder}, by the core's own functions."""
        from core import hubexport, ownsrc, system, workspace
        from hosts import worktree
        from modules.directions import direction
        state = self.state_dir
        with mock.patch.dict(os.environ, {"HUB_STATE_DIR": state}), \
                mock.patch.object(worktree, "cloud", return_value=True):
            copies = {f"copy {space}": worktree.copy_path(self.own, "maps-tiles", space, state) for space in (None, "team")}
            self.assertTrue(all(p.startswith(worktree.copies_dir(self.own, state)) for p in copies.values()))
            repo = direction.own_repo("maps")
        agents = {f"agent {name}": data["cwd"] for name, data in system.specs({}, state)}
        found = {**copies, "direction": repo, "its copy": worktree.copy_path(repo, "tiles", None, state), **agents,
                 "workspace": workspace.own(state, "maps")["cwd"], "own": ownsrc.folder(state),
                 "hub": os.path.join(state, "hub-home"),
                 "sandbox": os.path.join(state, hubexport.SANDBOX)}
        return {k: criticscope.real(v) for k, v in found.items()}

    def test_a_session_in_each_of_them_has_its_folder_open(self):
        for n, (what, folder) in enumerate(self.places().items()):
            os.makedirs(folder, exist_ok=True)
            with self.subTest(what):
                self.assertTrue(criticscope.inside(folder, self.state_dir) or what.startswith("agent"), folder)
                self.session(f"by{n}", folder)
                self.ask(f"c{n}", by=f"by{n}")   # its own folder, by default
                self.assertEqual((self.req(f"c{n}")["state"], self.st["sessions"][f"critic-by{n}"]["cwd"]),
                                 ("running", folder))
                self.assertIsNone(criticscope.refused(folder, self.state_dir))   # and named by --dir

    def test_the_folders_that_hold_many_of_them_are_closed(self):
        places = self.places()
        copy, instance = places["copy None"], places["copy team"]
        for n, folder in enumerate((places["direction"], places["workspace"], copy, os.path.dirname(copy), instance)):
            os.makedirs(folder, exist_ok=True)
            self.ask(f"c{n}", folder=os.path.dirname(folder))
            self.assertEqual(self.req(f"c{n}")["state"], "failed", os.path.dirname(folder))

    def test_an_installed_versions_code_is_open_and_the_record_beside_it_is_not(self):
        code, record = self.put("state/layers/1.2.3/core/a.py", "x"), self.put("state/layers/1.2.3.json", "{}")
        self.assertIsNone(criticscope.refused(code, self.state_dir))
        self.assertIsNone(criticscope.refused(self.at("state/layers/1.2.3"), self.state_dir))
        self.assertTrue(criticscope.refused(record, self.state_dir))


class Repo(Folders):
    """work/repo with a commit, and its worktree work/copy whose file differs from it."""

    def setUp(self):
        super().setUp()
        if not shutil.which("git"):
            self.skipTest("no git here")
        self.put("work/repo/a.txt", "one\n")
        self.repo, self.copy = self.at("work/repo"), self.at("work/copy")
        self.git("init", "-q")
        self.git("add", ".")
        self.git("-c", "user.name=a", "-c", "user.email=a@example.com", "commit", "-qm", "First")
        self.git("worktree", "add", "-q", self.copy)
        self.put("work/copy/a.txt", "one\ntwo\n")
        self.secret = self.put("work/repo/untracked.txt", "BESIDE")
        self.common = os.path.join(self.repo, ".git")

    def git(self, *args):
        subprocess.run(["git", "-C", self.repo, *args], check=True, capture_output=True, timeout=60)

    def opened(self, folder):
        """What a critic with a shell gets beside the folder the files and the history."""
        got = criticscope.request({"draft": self.draft, "folder": folder, "dir": True}, self.state_dir)
        return sorted([*got["dirs"], *filter(None, [got.get("history")])])


class History(Repo):
    """git works for a critic in a worktree: the git folder it shares with its repo is open, no other file of the repo."""

    def test_a_worktree_opens_the_git_folder_of_its_repo_and_nothing_else_of_it(self):
        self.assertEqual(self.opened(self.copy), sorted([self.draft, self.common]))
        self.assertEqual(self.opened(self.repo), [self.draft])   # its .git lies in it
        self.assertFalse(criticscope.allowed(self.secret, [self.copy, *self.opened(self.copy)]))

    def test_a_worktree_with_paths_from_its_own_folder_is_known_too(self):
        own = os.path.join(self.common, "worktrees", "copy")
        self.put("work/copy/.git", f"gitdir: {os.path.relpath(own, self.copy)}\n")
        self.put("work/repo/.git/worktrees/copy/gitdir", os.path.relpath(os.path.join(self.copy, ".git"), own) + "\n")
        self.assertIn(self.common, self.opened(self.copy))

    def test_a_git_file_that_names_a_folder_which_does_not_know_this_worktree_opens_nothing(self):
        own = os.path.join(self.common, "worktrees", "copy")
        fake = self.at("work/fake")
        for said in (own, self.common, self.at("work/tiles"), self.at("home/.ssh"), ".", "", own + "\nx"):
            self.put("work/fake/.git", f"gitdir: {said}\n")
            self.assertEqual(self.opened(fake), [self.draft], said)
        self.symlink(self.common, self.at("work/ev/.git"))
        self.assertEqual(self.opened(self.at("work/ev")), [self.draft])

    def test_a_record_that_leads_to_another_folder_opens_nothing(self):
        for up in (self.repo, self.at("work/tiles"), self.at("home"), ""):
            self.put("work/repo/.git/worktrees/copy/commondir", up + "\n")
            self.assertEqual(self.opened(self.copy), [self.draft], up)

    def test_a_git_folder_in_a_closed_place_stays_closed(self):
        """Made whole by hand, as a session could: it is judged as any folder is."""
        for place in ("state/moddata/mail", "home/.ssh", "state"):
            for name in ("HEAD", "objects/a", "refs/a"):
                self.put(f"{place}/{name}", "x")
            self.put(f"{place}/worktrees/w/commondir", "../..\n")
            self.put(f"{place}/worktrees/w/gitdir", self.at("work/fake/.git") + "\n")
            self.put("work/fake/.git", f"gitdir: {self.at(place)}/worktrees/w\n")
            self.assertEqual(self.opened(self.at("work/fake")), [self.draft], place)

    def test_a_submodule_and_a_subfolder_get_no_history(self):
        self.put("work/repo/sub/x.py", "x")
        self.put("work/repo/.git/modules/lib/HEAD", "x")
        self.put("work/repo/lib/.git", "gitdir: ../.git/modules/lib\n")
        for folder in ("sub", "lib"):
            self.assertEqual(self.opened(os.path.join(self.repo, folder)), [self.draft], folder)


class HistoryByEngine(Repo, Flow):
    def test_the_history_is_opened_and_promised_only_to_a_critic_that_can_run_git(self):
        self.session("tiles", self.copy)
        for n, (model, there) in enumerate((("opus", False), ("codex/gpt-6", True))):
            self.cfg["critic"]["use"] = {"model": model, "effort": "high"}
            self.ask(f"c{n}", by="tiles")
            routed = self.req(f"c{n}")
            self.assertEqual(routed["engine"], "codex" if there else "claude")
            self.assertEqual(self.common in self.st["sessions"]["critic-tiles"]["critic_dirs"], there, model)
            self.answer("critic-tiles")
        self.assertIn("git history", critic.profile(git=True))
        self.assertNotIn("history", critic.profile())


class Guard(Folders):
    """The Claude critic's hook as Claude Code runs it: a process, its call on stdin, the list in its environment."""

    def setUp(self):
        super().setUp()
        self.env = {k: v for k, v in os.environ.items() if k != "HUB_CRITIC_READ"}
        self.env["HUB_CRITIC_READ"] = json.dumps([self.own, self.load])

    def call(self, tool, env=None, said=None, **inp):
        got = subprocess.run([sys.executable, GUARD], input=json.dumps({"tool_name": tool, "tool_input": inp,
                                                                       "cwd": self.own, **(said or {})}),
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

    def test_a_way_up_after_a_link_is_judged_as_claude_code_goes_it(self):
        """Claude Code takes `..` out of the text first and never enters the link; the system goes through the link and up
        from its other end. An installed pnpm project has such links. Either way has to stay in the list."""
        self.put("home/.ssh/id", "x")
        store = self.put("work/maps/.pnpm/foo@1.0.0/node_modules/foo/index.js", "x")
        self.put("work/maps/src/a.py", "x")
        os.makedirs(self.at("work/maps/node_modules"))
        self.symlink("../.pnpm/foo@1.0.0/node_modules/foo", self.at("work/maps/node_modules/foo"))
        self.symlink("foo", self.at("work/maps/node_modules/bar"))   # a link to a link
        up = "/../../../../"
        for name in ("node_modules/foo", "node_modules/bar", "./node_modules//foo/.", "src/../node_modules/foo"):
            for start in ("", self.own + "/"):
                closed = start + name + up + "home/.ssh"
                for tool, inp in (("Grep", {"pattern": "x", "path": closed}), ("Glob", {"pattern": "*", "path": closed}),
                                  ("Grep", {"pattern": "x", "path": start + name + up + "home", "glob": ".ssh/*"}),
                                  ("Glob", {"pattern": ".ssh/*", "path": start + name + up + "home"}),
                                  ("Glob", {"pattern": closed + "/*"}), ("Read", {"file_path": closed + "/id"})):
                    self.assertEqual(self.call(tool, **inp), "deny", (tool, inp))
        out = os.path.relpath(self.link, self.own)   # the other way round: only the system's way leads outside
        self.assertEqual(self.call("Grep", pattern="x", path=out + "/../ev"), "deny")
        for start in ("", self.own + "/"):
            for tool, inp in (("Read", {"file_path": start + "src/../spec.md"}), ("Grep", {"pattern": "x", "path": start + "src/.."}),
                              ("Read", {"file_path": start + "node_modules/bar/index.js"}),
                              ("Grep", {"pattern": "x", "path": start + "node_modules/foo"}),
                              ("Glob", {"pattern": "*.js", "path": start + "node_modules/foo"}),
                              ("Glob", {"pattern": start + "node_modules/foo/*.js"})):
                self.assertEqual(self.call(tool, **inp), "allow", (tool, inp))
        self.assertEqual(self.call("Read", file_path=store), "allow")

    # what a program may cut off the ends of a path: all JavaScript's trim() does, all Python's strip() does, and what
    # neither does but nobody sees
    TRIMMED = "\t\n\v\f\r \xa0\u1680\u2000\u200a\u2028\u2029\u202f\u205f\u3000\ufeff" "\x1c\x1f\x85" "\u200b\u2060\xad\x7f\0"

    def test_a_path_or_a_pattern_that_claude_code_would_trim_is_refused(self):
        """Judged as written it is a name in the critic's folder; trimmed it is a neighbour's file, or a link outward."""
        from hooks import critic_guard
        opened, out = [], os.path.join(self.own, "out")
        for c in self.TRIMMED:
            for tool, key, text, more in (
                    ("Read", "file_path", self.neighbour, {}), ("Read", "file_path", os.path.join(out, "keys.txt"), {}),
                    ("Grep", "path", self.at("work/tiles"), {"pattern": "x"}), ("Grep", "path", out, {"pattern": "x"}),
                    ("Grep", "glob", "out", {"pattern": "x"}), ("Glob", "path", self.at("work/tiles"), {"pattern": "*"}),
                    ("Glob", "path", out, {"pattern": "*"}), ("Glob", "pattern", self.at("work/tiles") + "/*", {}),
                    ("Glob", "pattern", "out", {}), ("Read", "file_path", self.draft, {})):
                for at_end, named in enumerate((c + text, text + c, c + text + c)):
                    if critic_guard.reason(tool, {key: named, **more}, self.own, [self.own]) is None:
                        opened.append((tool, key, hex(ord(c)), at_end))
        self.assertEqual(opened, [])
        for tool, inp in (("Read", {"file_path": "\ufeff" + self.neighbour}), ("Glob", {"pattern": "*", "path": out + "\ufeff"}),
                          ("Grep", {"pattern": "x", "path": "\ufeff" + self.at("work/tiles")})):
            self.assertEqual(self.call(tool, **inp), "deny", (tool, inp))   # and through the process

    def test_a_name_claude_code_spells_another_way_is_judged_in_both(self):
        """It opens the composed letters; where the system tells the two spellings apart they are two names."""
        from hooks import critic_guard
        apart, whole = os.path.join(self.own, "cafe\u0301"), os.path.join(self.own, "caf\xe9")
        with mock.patch.object(criticscope, "allowed", side_effect=lambda path, roots: os.path.normpath(path) != whole):
            self.assertIsNotNone(critic_guard.reason("Read", {"file_path": apart}, self.own, [self.own]))
        self.put("work/maps/cafe\u0301", "x")
        self.assertIsNone(critic_guard.reason("Read", {"file_path": apart}, self.own, [self.own]))

    def test_the_long_output_of_its_own_conversation_is_open_and_nothing_beside_it(self):
        """Claude Code puts a long answer of Grep there and tells the critic to read it."""
        base = "home/.claude/projects/-work-maps/"
        talk = self.put(base + "s-1.jsonl", "{}")
        output, other = self.put(base + "s-1/tool-results/a.txt", "x"), self.put(base + "s-2/tool-results/a.txt", "x")
        said = {"session_id": "s-1", "transcript_path": talk}
        for tool, inp in (("Read", {"file_path": output}), ("Grep", {"pattern": "x", "path": output})):
            self.assertEqual(self.call(tool, said=said, **inp), "allow", (tool, inp))
        closed = [talk, other, self.put(base + "s-2.jsonl", "{}"), self.put(base + "s-1/notes.txt", "x"),
                  self.put(base + "memory/a.md", "x"), os.path.dirname(os.path.dirname(output)), os.path.dirname(talk),
                  os.path.join(os.path.dirname(output), "..", "..", "s-2.jsonl")]
        link = os.path.join(os.path.dirname(output), "link.txt")
        self.symlink(other, link)
        for path in (*closed, link):
            self.assertEqual(self.call("Read", said=said, file_path=path), "deny", path)
            self.assertEqual(self.call("Grep", said=said, pattern="x", path=path), "deny", path)
        for wrong in ({}, {"session_id": "s-1"}, {"transcript_path": talk}, {"session_id": "s-2", "transcript_path": talk},
                      {"session_id": "..", "transcript_path": talk}, {"session_id": "", "transcript_path": talk},
                      {"session_id": ["s-1"], "transcript_path": talk}, {"session_id": "s-1", "transcript_path": 1}):
            self.assertEqual(self.call("Read", said=wrong, file_path=output), "deny", wrong)
        platforms.current.rmtree(os.path.dirname(output))
        self.symlink(os.path.dirname(other), os.path.dirname(output))   # the folder itself put in another's place
        self.assertEqual(self.call("Read", said=said, file_path=output), "deny")

    def test_with_no_list_nothing_is_open(self):
        for value in (None, "", "{", '"x"', '["work"]'):
            env = {k: v for k, v in self.env.items() if k != "HUB_CRITIC_READ"}
            if value is not None:
                env["HUB_CRITIC_READ"] = value
            self.assertEqual(self.call("Read", env=env, file_path=self.draft), "deny", value)

    def test_claude_code_waits_for_the_guard_on_a_busy_computer(self):
        """A hook past its limit is skipped and the call goes on: Claude Code opens its other conversations then."""
        from hosts import common
        path = common.write_hook_settings(self.at("state/critic.json"), critic=True)
        with open(path, encoding="utf-8") as f:
            hooks = [h for group in json.load(f)["hooks"]["PreToolUse"] for h in group["hooks"]]
        self.assertEqual([h["timeout"] >= 600 for h in hooks if "critic_guard" in json.dumps(h)], [True])

    @unittest.skipIf(os.name == "nt", "no shell runs a hook there")
    def test_a_guard_whose_python_is_gone_or_that_breaks_refuses(self):
        from hosts import common
        def code(python):
            path = common.write_hook_settings(self.at("state/critic.json"), python=python, critic=True)
            with open(path, encoding="utf-8") as f:
                line = next(h["command"] for g in json.load(f)["hooks"]["PreToolUse"] for h in g["hooks"]
                            if "critic_guard" in h["command"])
            return subprocess.run(platforms.current.hook_shell(line), input="{}", capture_output=True, text=True,
                                  timeout=60).returncode
        broken = self.put("broken", "#!/bin/sh\nkill -9 $$\n")
        os.chmod(broken, 0o755)
        self.assertEqual([code(sys.executable), code(self.at("gone/python")), code(broken)], [0, 2, 2])

    def test_a_path_that_claude_code_takes_elsewhere_is_refused(self):
        """~name is a user's home to Python and a file's name to Claude Code; so is a "!" in a name; /c/… on Windows."""
        from hooks import critic_guard
        user = "~" + os.path.basename(os.path.expanduser("~"))
        for tool, asked in (("Read", {"file_path": user + self.draft}), ("Grep", {"path": user}), ("Glob", {"path": user})):
            self.assertIsNone(criticscope.asked(tool, {"pattern": "*", **asked}, self.own), tool)
        self.symlink(self.at("work/tiles"), os.path.join(self.own, "out!"))
        for pattern in ("out!/*", os.path.join(self.own, "out!", "*")):
            self.assertIsNotNone(critic_guard.reason("Glob", {"pattern": pattern}, self.own, [self.own]), pattern)
        self.assertEqual([p for p in ("/c/work", "\\work", "D:/work", "D:\\work", "work", "~", "~/work", "~\\work",
                                      "\\\\host\\share\\a") if criticscope._elsewhere(p, ntpath)], ["/c/work", "\\work"])

    def test_a_guard_that_cannot_start_refuses(self):
        """Files changed under it by an update: only the exit code 2 stops the call, any other error lets it through."""
        alone = self.at("half/hooks/critic_guard.py")
        os.makedirs(os.path.dirname(alone))
        shutil.copy(GUARD, alone)
        got = subprocess.run([sys.executable, "-I", alone], input="{}", capture_output=True, text=True, timeout=60)
        self.assertEqual(got.returncode, 2, got.stderr)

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
        self.assertEqual(opened - {":minimal", self.own, self.load, codex_critic._tools()},
                         {os.path.realpath(sys.executable)})   # codex itself
        self.assertFalse(profile["network"]["enabled"])
        self.assertEqual(params["config"]["shell_environment_policy"],
                         {"inherit": "none", "set": codex_critic.shell_env()})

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


TRY_SECONDS = getattr(codex_critic, "TIMEOUT", None)   # None — the code before the list


def patient(test):
    """What the try tells is checked here, not how fast this computer is: under a full run a process starts for seconds."""
    p = mock.patch.object(codex_critic, "TIMEOUT", 60)
    p.start()
    test.addCleanup(p.stop)


@unittest.skipIf(os.name == "nt", "shell stand-ins; on Windows a critic does not start on Codex at all")
class Try(Folders):
    """The live try: what it tells apart, on stand-ins for codex."""
    SKIP = 'while [ "$1" != -- ]; do shift; done; shift; '

    def setUp(self):
        super().setUp()
        patient(self)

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

    def test_a_version_managers_shim_is_named_as_the_reason(self):
        """The sandbox runs codex by its real path: a link to the manager's own program is that program then."""
        manager = self.codex("manager/tool", 'case "$0" in *codex) echo READ-OPEN; echo READ-LISTED; echo END;; '
                                             '*) echo "no such command: sandbox" >&2; exit 2;; esac')[0]
        link = self.at("shims/codex")
        os.makedirs(os.path.dirname(link))
        self.symlink(manager, link)
        script = self.codex("scripts/codex", "echo no version is set >&2; exit 126")[0]
        for shim, said in ((link, "no such command"), (script, "no version is set")):
            why = self.why([shim])
            for word in (said, "HUB_CODEX_BIN", shim):
                self.assertIn(word, why)
        plain = self.put("bin/codex", "\x7fELF")   # the program itself: its own word is enough
        self.assertNotIn("HUB_CODEX_BIN", self.why([plain]))

    def test_a_codex_that_hangs_holds_the_core_for_seconds(self):
        """The try stands in the core's tick."""
        self.assertLessEqual(TRY_SECONDS, 10)
        with mock.patch.object(codex_critic, "TIMEOUT", 0.5):
            why = self.why(self.codex("hung", f"(sleep 30; echo late > {self.at('late')}) & wait"))   # its child holds the output
        self.assertIn("could not be tried (TimeoutExpired", why)
        self.assertIn("HUB_CODEX_BIN", why)   # a manager that waits for the network, say
        self.assertFalse(os.path.exists(self.at("late")))   # not waited for

    def test_a_child_that_left_the_group_does_not_hold_the_core(self):
        away = self.put("away.py", f"import os, time\nos.setsid()\nopen({self.at('left')!r}, 'w').close()\n"
                                   f"time.sleep(20)\nopen({self.at('late')!r}, 'w').close()\n")
        with mock.patch.object(codex_critic, "TIMEOUT", 3):
            self.why(self.codex("daemon", f'"{sys.executable}" "{away}" & wait'))
        self.assertFalse(os.path.exists(self.at("late")))   # not waited for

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
            self.assertEqual(f.read().strip(), codex_critic.shell_env()["PATH"])


def real_codex():
    """The machine's codex itself, not the tests' guard before it in PATH (tools/codex_guard.py): the sandbox has to be
    given the program that runs. Its CODEX_HOME is the test's own all the same."""
    found = (shutil.which("codex", path=p) for p in (os.environ.get("PATH") or "").split(os.pathsep) if p)
    return next((c for c in found if c and not codex_guard.is_guard(c)), None)


@unittest.skipUnless(os.name != "nt" and real_codex(), "no codex here")
class RealCodex(Repo):
    """The codex of this machine and its real sandbox: no model is called. Skipped where that sandbox cannot run at all
    (an old codex, a container without namespaces) — told by a run with every file open."""

    def setUp(self):
        super().setUp()
        patient(self)
        self.codex = [real_codex()]
        got, said = self.sandbox({"critic": {"filesystem": {":root": "read"}, "network": {"enabled": False}}}, "echo RUNS")
        if "RUNS" not in got:
            self.skipTest(f"codex runs no sandbox here: {said[-300:]}")

    def sandbox(self, profile, script, cwd=None):
        done = subprocess.run([*self.codex, "sandbox", "-P", "critic", "-c", f"permissions={codex_critic._toml(profile)}",
                               "--", "/bin/sh", "-c", script], capture_output=True, text=True, timeout=60, cwd=cwd or self.own,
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

    def as_critic(self, folder, script, dirs=None):
        """The script as the shell of a critic in this folder runs it: under the profile and the environment its thread
        is given."""
        config = codex_critic.thread({"cwd": folder}, self.opened(folder) if dirs is None else dirs, self.state_dir,
                                     self.codex)["config"]
        env = "".join(f"export {k}={shlex.quote(v)}; " for k, v in config["shell_environment_policy"]["set"].items())
        return self.sandbox(config["permissions"], f"unset HOME; {env}{script}; echo END", folder)

    def test_git_works_in_a_worktree_and_in_a_repo_and_the_repos_other_files_are_closed(self):
        self.git("config", "--local", "user.name", "a")
        for folder in (self.copy, self.repo):
            self.put(os.path.join(os.path.relpath(folder, self.root), "a.txt"), "one\ntwo\n")
            got, said = self.as_critic(folder, "git log --format=%s; git diff; git status --short; git show --stat HEAD")
            for word in ("First", "+two", " M a.txt", "1 file changed", "END"):
                self.assertIn(word, got, (folder, said))
        got, said = self.as_critic(self.copy, f"cat {self.secret} {self.repo}/a.txt; ls {self.repo}")
        self.assertEqual(got.strip(), "END", said)

    def test_a_forged_worktree_and_a_listed_file_replaced_by_a_link_open_nothing(self):
        self.put("work/fake/.git", f"gitdir: {self.common}/worktrees/copy\n")
        got, _ = self.as_critic(self.at("work/fake"), f"git log --format=%s; cat {self.common}/HEAD")
        self.assertEqual(got.strip(), "END")
        os.unlink(self.load)
        self.symlink(self.secret, self.load)
        got, _ = self.as_critic(self.own, f"cat {self.load}", dirs=[self.load])
        self.assertEqual(got.strip(), "END")


if __name__ == "__main__":
    unittest.main()
