"""Which `claude` a command the hub starts itself finds (core/nestedclaude): a `hub run` and a schedule job of a session —
the one that session runs, with its set; a job with no session behind it — the hub's. What the command names itself
(a path, its own settings) goes as is."""
import tests  # noqa: F401 — keep this machine's settings out
import json
import os
import shutil
import subprocess
import tempfile
import unittest
from unittest import mock

import platforms
from core import engines, nestedclaude, ownclaude, realclaude
from hosts import streamjson
from modules.scheduler.clock import Clock
from tests.test_runjobs import Stand, env_without_service

POSIX = os.name != "nt"
EXE = platforms.current.CLAUDE_EXE
SET = ["--plugin-dir", "/p/tiles", "--mcp-config", "/s/maps/mcp.json"]


def norm(p):
    return os.path.normcase(os.path.realpath(p))


class Base(unittest.TestCase):
    """A hub on its own claude 2.1.400; another claude, the person's, is in PATH."""

    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="job-claude-")
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.state, self.bin = os.path.join(self.tmp, "state"), os.path.join(self.tmp, "bin")
        self.cfg = os.path.join(self.tmp, "config", "hub.json")
        self.persons = self.put(os.path.join(self.bin, EXE), "persons")
        self.hubs = self.put(ownclaude.path(self.state, "2.1.400"), "hubs")
        self.settings()
        path = os.pathsep.join([self.bin, os.environ.get("PATH", "")])
        env = mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state, "HUB_CONFIG": self.cfg, "PATH": path,
                                           "HUB_TEST_CLAUDE_RELEASE": "2.1.400"})
        env.start()
        self.addCleanup(env.stop)
        for k in ("HUB_CLAUDE", "HUB_REAL_CLAUDE", "HUB_NESTED_FLAGS", "HUB_NESTED_DENY", ownclaude.MARK, *ownclaude.ENV):
            os.environ.pop(k, None)
        put = mock.patch.object(ownclaude, "_PUT", set())
        put.start()
        self.addCleanup(put.stop)

    def put(self, path, says):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", newline="\n") as f:
            f.write(f'#!/bin/sh\necho "{says} $*"\n')
        os.chmod(path, 0o755)
        return path

    def settings(self, **keys):
        os.makedirs(os.path.dirname(self.cfg), exist_ok=True)
        with open(self.cfg, "w", encoding="utf-8") as f:
            json.dump(keys, f)

    def start(self, name="maps", claude=None, deny=()):
        """The session's process starts, as the host does it -> its environment."""
        host = streamjson.StreamHost(self.state, claude=[claude or self.hubs])
        return host.nested(name, ["--strict-mcp-config", *SET], dict(os.environ), deny)

    def st(self, name="maps", **sess):
        return {"sessions": {name: {"name": name, "state": "busy", **sess}}}

    def run_env(self, st, session="maps"):
        from core import runjobs
        runner = runjobs.Runner(self.state, lambda *a, **k: None, env=dict(os.environ))
        return runner.command_env({"id": "run7", "session": session}, st)

    def clock(self, st):
        clock = Clock(self.state)
        clock.tail.reader.state.update(st)
        return clock

    def found(self, env):
        return shutil.which("claude", path=env["PATH"])

    def same_as_session(self, env, session):
        self.assertEqual(norm(self.found(env)), norm(self.found(session)))
        for k in ("HUB_NESTED_FLAGS", "HUB_REAL_CLAUDE", "HUB_NESTED_DENY"):
            self.assertEqual(env.get(k), session.get(k), k)


class OfASession(Base):
    def test_a_run_has_the_claude_of_its_session(self):
        session = self.start(deny=("Edit(/w/**)",))
        env = self.run_env(self.st())
        self.same_as_session(env, session)
        self.assertEqual(norm(env["HUB_REAL_CLAUDE"]), norm(self.hubs))
        self.assertEqual((env["HUB_SESSION"], env["HUB_RUN"]), ("maps", "run7"))

    def test_a_schedule_command_and_a_check_have_it_too(self):
        session = self.start()
        clock = self.clock(self.st())
        env = clock.env({"id": "j", "command": "x", "command_by": {"session": "maps"}})
        self.same_as_session(env, session)
        self.assertEqual(env["HUB_SESSION"], "maps")
        with mock.patch("modules.scheduler.clock.subprocess.Popen") as popen:
            clock.check({"id": "w", "check": "x", "session": "maps"}, 1, 1, self.st())
        self.same_as_session(popen.call_args.kwargs["env"], session)
        self.assertEqual(popen.call_args.kwargs["env"]["HUB_SESSION"], "maps")

    def test_a_session_at_work_keeps_its_version_and_one_asleep_takes_the_hubs(self):
        old = self.put(ownclaude.path(self.state, "2.1.390"), "old")
        self.start(claude=old)
        self.assertEqual(norm(self.run_env(self.st())["HUB_REAL_CLAUDE"]), norm(old))
        for state in ("asleep", "parked", "retired"):   # its next start takes the hub's
            env = self.run_env(self.st(state=state))
            self.assertEqual(norm(env["HUB_REAL_CLAUDE"]), norm(self.hubs), state)
            self.assertTrue(os.path.isfile(env["HUB_NESTED_FLAGS"]))

    def test_a_version_that_is_gone_gives_the_hubs(self):
        old = self.put(ownclaude.path(self.state, "2.1.390"), "old")
        self.start(claude=old)
        os.remove(old)
        self.assertEqual(norm(self.run_env(self.st())["HUB_REAL_CLAUDE"]), norm(self.hubs))

    def test_a_session_started_before_the_update_has_its_set(self):
        self.start()
        os.remove(os.path.join(self.state, "sessions", "maps", nestedclaude.LAUNCHED))
        env = self.run_env(self.st())
        with open(env["HUB_NESTED_FLAGS"], encoding="utf-8") as f:
            self.assertEqual(json.load(f), SET)
        self.assertEqual(norm(env["HUB_REAL_CLAUDE"]), norm(self.hubs))

    def test_a_renamed_session_has_the_set_of_its_last_start(self):
        self.start("tiles")
        env = self.run_env(self.st("maps", was=["old", "tiles"]))
        self.assertEqual(os.path.basename(os.path.dirname(env["HUB_NESTED_FLAGS"])), "tiles")

    def test_the_persons_own_claude_when_the_hub_runs_it(self):
        self.settings(claude_source="local")
        self.start(claude=self.persons)
        env = {**os.environ, ownclaude.MARK: ",".join(ownclaude.ENV), **ownclaude.ENV}   # put by the hub on its own copy
        env = nestedclaude.job(env, self.state, self.st(), "maps")
        self.assertEqual(norm(env["HUB_REAL_CLAUDE"]), norm(self.persons))
        self.assertEqual([k for k in ownclaude.ENV if k in env], [])   # it updates itself

    def test_a_session_on_codex_stays_as_it_was(self):
        self.start()
        for sess in ({"engine": engines.CODEX}, {"model": engines.CODEX_PREFIX + "gpt-x"}):
            env = self.run_env(self.st(**sess))
            self.assertEqual(norm(self.found(env)), norm(self.persons))   # as in that session's own shell
            self.assertNotIn("HUB_NESTED_FLAGS", env)

    def test_what_is_kept_of_the_start_names_no_sign_in(self):
        with mock.patch.dict(os.environ, {"CLAUDE_CODE_OAUTH_TOKEN": "tok-1", "ANTHROPIC_CUSTOM_HEADERS": "x: tok-2"}):
            self.start()
        with open(os.path.join(self.state, "sessions", "maps", nestedclaude.LAUNCHED), encoding="utf-8") as f:
            self.assertEqual(sorted(json.load(f)), ["claude", "deny"])


class OfNoSession(Base):
    def test_a_job_of_the_owner_or_a_plugin_has_the_hubs_claude_and_no_wrapper(self):
        clock = self.clock(self.st())
        for job in ({"id": "j", "command": "x", "command_by": {"owner": True}},
                    {"id": "j", "command": "x", "command_by": {"plugin": "ext:desk"}}):
            env = clock.env(job)
            self.assertEqual(norm(self.found(env)), norm(self.hubs))
            self.assertEqual([k for k in nestedclaude.KEYS if k in env], [])
            self.assertNotIn("HUB_SESSION", env)
            self.assertEqual({k: env.get(k) for k in ownclaude.ENV}, ownclaude.ENV)

    def test_a_hub_started_from_a_session_gives_a_job_nothing_of_it(self):
        with mock.patch.dict(os.environ, self.start("tiles", deny=("Edit",))):
            env = self.clock({}).env({"id": "j"})
        self.assertEqual(norm(self.found(env)), norm(self.hubs))
        self.assertEqual([k for k in nestedclaude.KEYS if k in env], [])

    def test_the_persons_own_claude_stays_where_path_has_it(self):
        self.settings(claude_source="local")
        env = self.clock({}).env({"id": "j"})
        self.assertEqual(norm(self.found(env)), norm(self.persons))

    def test_a_hub_with_no_copy_of_its_own_stays_as_it_was(self):
        os.remove(self.hubs)
        env = self.clock({}).env({"id": "j"})
        self.assertEqual(norm(self.found(env)), norm(self.persons))


@unittest.skipUnless(POSIX and shutil.which("bash"), "the fake claude is a shell script; Windows: test_nested_claude")
class ByTheRealWrapper(Base):
    """The command itself, through the run's wrapper and bash."""

    def out(self, command, **launch):
        s = Stand(self, env={**env_without_service(), "HUB_STATE_DIR": ""})
        hubs = self.put(ownclaude.path(s.dir, "2.1.400"), "hubs")
        streamjson.StreamHost(s.dir, claude=[launch.get("claude") or hubs]).nested("maps", ["--strict-mcp-config", *SET],
                                                                                   dict(os.environ))
        rid = s.request(command)
        s.until(rid, ("ended",))
        with open(os.path.join(s.folder(rid), "out.log"), encoding="utf-8") as f:
            return f.read()

    def test_claude_in_a_run_is_the_sessions_with_its_set(self):
        self.assertEqual(self.out("claude -p hi").strip(),
                         "hubs --setting-sources project,local --strict-mcp-config " + " ".join(SET) + " -p hi")

    def test_a_subcommand_a_full_path_and_the_calls_own_settings_go_as_written(self):
        self.assertEqual(self.out("claude --version").strip(), "hubs --version")
        self.assertEqual(self.out(f"{self.persons} -p hi").strip(), "persons -p hi")
        own = "-p hi --setting-sources user --strict-mcp-config --mcp-config /w/own.json"
        self.assertEqual(self.out(f"claude {own}").strip(), "hubs " + own)

    def test_a_version_removed_while_the_command_goes_is_replaced_and_said(self):
        self.start()
        env = {**os.environ, **self.start(claude=self.put(ownclaude.path(self.state, "2.1.390"), "old"))}
        os.remove(env["HUB_REAL_CLAUDE"])
        got = subprocess.run(["claude", "-p", "hi"], env=env, capture_output=True, text=True, timeout=60,
                             executable=shutil.which("claude", path=env["PATH"]))
        self.assertTrue(got.stdout.startswith("hubs --setting-sources project,local"), got)
        self.assertIn("2.1.390", got.stderr)
        self.assertIn("runs instead", got.stderr)


class PastWrappers(unittest.TestCase):
    def test_only_a_wrappers_folder_goes(self):
        d = tempfile.mkdtemp()
        self.addCleanup(platforms.current.rmtree, d)
        path = os.pathsep.join([os.path.dirname(nestedclaude.SHIM), "", d])
        self.assertEqual(realclaude.past_wrappers(path), d)


if __name__ == "__main__":
    unittest.main()
