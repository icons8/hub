"""tools/push_main.py — the nightly of a repository with its own public history: the main copy's main and its nested
embed's main pushed as they are (no snapshot), after the leak gate, the translations and the whole suite with the embed
and without it; the release metadata (the Claude Code the stable channel names, the contributors) as a commit of its
own; published.json as before plus the embed's commit (tools/release.py holds a release to both). Bare repositories in
a temp folder stand for GitHub; the checks are stood in for — their own tests are test_dev_hooks, test_i18n."""
import tests  # noqa: F401 — hide the machine's settings
import contextlib
import importlib.util
import io
import json
import os
import subprocess
import tempfile
import threading
import time
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TODAY = time.strftime("%Y-%m-%d", time.gmtime())
AUTHOR = "Created by Alice Smith ([@alice](https://github.com/alice))"


def load(name):
    spec = importlib.util.spec_from_file_location(f"hub_test_{name}", os.path.join(ROOT, "tools", f"{name}.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def write(root, rel, text):
    path = os.path.join(root, *rel.split("/"))
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def git(*args, cwd=None):
    return subprocess.run(["git", "-c", "user.name=maps", "-c", "user.email=101+maps@users.noreply.github.com", *args],
                          cwd=cwd, check=True, capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="pushmain-")
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.repo = os.path.join(self.root, "core")
        self.core = os.path.join(self.root, "core.git")
        self.embed_url = os.path.join(self.root, "embed.git")
        self.state = os.path.join(self.root, "state")
        os.makedirs(self.state)
        for bare in (self.core, self.embed_url):
            git("init", "-q", "--bare", "-b", "main", bare)
        git("init", "-q", "-b", "main", self.repo)
        git("config", "user.name", "maps", cwd=self.repo)
        git("config", "user.email", "101+maps@users.noreply.github.com", cwd=self.repo)
        write(self.repo, "README.md", f"# Hub\n\n## Contributors\n\n{AUTHOR}\n")
        write(self.repo, "CHANGES.md", f"# What's new\n\n## {TODAY}\n- one\n")
        write(self.repo, "core/version.py", 'CLAUDE_TESTED = "1.0.0"\n')
        write(self.repo, ".git/info/exclude", "/embed/\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "start", cwd=self.repo)
        self.embed = os.path.join(self.repo, "embed", "acme")
        git("init", "-q", "-b", "main", self.embed)
        write(self.embed, "embed.json", '{"embed": 1, "api": "1.0"}\n')
        git("add", "-A", cwd=self.embed)
        git("commit", "-q", "-m", "embed", cwd=self.embed)
        self.mod = load("push_main")
        self.claude = "1.0.0"
        self.calls = []
        self.bad = {"gate": [], "translations": [], "suite": []}

        def pin(tree):
            self.calls.append("pin")
            write(tree, "core/version.py", f'CLAUDE_TESTED = "{self.claude}"\n')

        def suite(tree, embed, sha=None, core="HEAD"):
            self.calls.append(("suite", bool(embed)))
            return self.bad["suite"]

        def gate(top, revs, beside=False):
            self.calls.append(("gate", tuple(revs)))
            return self.bad["gate"]
        for name, fn in (("pin", pin), ("suite", suite), ("gate", gate),
                         ("translations", lambda top: self.bad["translations"]),
                         ("credits", lambda top: self.calls.append("credits"))):
            p = mock.patch.object(self.mod, name, fn)
            p.start()
            self.addCleanup(p.stop)
        env = mock.patch.dict(os.environ, {"HUB_STATE_DIR": self.state})
        env.start()
        self.addCleanup(env.stop)

    def push(self, *flags):
        return self.mod.main([self.core, "--embed", self.embed_url, "--repo", self.repo, *flags])

    def tip(self, bare):
        r = subprocess.run(["git", "--git-dir", bare, "rev-parse", "main"], capture_output=True, text=True)
        return r.stdout.strip() if r.returncode == 0 else None

    def published(self):
        with open(os.path.join(self.state, "published.json"), encoding="utf-8") as f:
            return json.load(f)


class Push(Base):
    def test_the_embed_then_the_core_go_as_they_are_and_both_are_recorded(self):
        self.assertEqual(self.push(), 0)
        head = git("rev-parse", "HEAD", cwd=self.repo)
        self.assertEqual(self.tip(self.core), head)   # the commit itself, not a snapshot of it
        self.assertEqual(git("log", "--format=%s", "-1", cwd=self.repo), "start")
        embed = git("rev-parse", "HEAD", cwd=self.embed)
        self.assertEqual(self.tip(self.embed_url), embed)
        got = self.published()
        self.assertEqual((got["sha"], got["pub"], got["url"], got["open"]), (head, head, self.core, True))
        self.assertEqual((got["embed_url"], got["embed_pub"], got["embed_sha"]), (self.embed_url, embed, embed))
        self.assertIn(("suite", True), self.calls)   # with the embed: as the hub of the main copy and a team build
        self.assertIn(("suite", False), self.calls)   # without: as an open hub

    def test_the_push_hook_does_not_check_the_range_again(self):
        # the gate ran here over the same range: the pre-push hook would only repeat it (every commit archived twice)
        hooks = os.path.join(self.root, "hooks")
        write(hooks, "pre-push", "#!/bin/sh\nexit 1\n")
        os.chmod(os.path.join(hooks, "pre-push"), 0o755)
        git("config", "core.hooksPath", hooks, cwd=self.repo)
        self.assertEqual(self.push(), 0)
        self.assertEqual(self.tip(self.core), git("rev-parse", "HEAD", cwd=self.repo))

    def test_a_commit_made_while_the_suite_runs_does_not_go(self):
        head = git("rev-parse", "HEAD", cwd=self.repo)
        tested = []

        def suite(tree, embed, sha=None, core="HEAD"):   # another session commits in the main copy meanwhile
            tested.append(git("rev-parse", core, cwd=self.repo))
            if embed:
                write(self.repo, "core/late.py", "L = 1\n")
                git("add", "-A", cwd=self.repo)
                git("commit", "-q", "-m", "late", cwd=self.repo)
            return []
        with mock.patch.object(self.mod, "suite", suite):
            self.assertEqual(self.push(), 0)
        self.assertEqual(tested, [head, head])   # both runs test the commit that goes, not the later HEAD
        self.assertEqual(self.tip(self.core), head)
        self.assertEqual(self.published()["pub"], head)

    def test_new_work_gets_the_release_metadata_as_a_commit_of_its_own(self):
        self.push()
        write(self.repo, "core/x.py", "X = 1\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "Core: x", cwd=self.repo)
        self.claude = "1.0.1"
        self.assertEqual(self.push(), 0)
        self.assertEqual(git("log", "--format=%s", "-2", cwd=self.repo).split("\n"),
                         ["Release metadata: Claude Code 1.0.1", "Core: x"])
        self.assertEqual(self.tip(self.core), git("rev-parse", "HEAD", cwd=self.repo))
        self.assertTrue(self.calls.index("pin") < self.calls.index(("suite", True)))   # what goes out is what was tested

    def test_nothing_new_nothing_pushed_and_a_new_pin_alone_is_no_reason(self):
        self.push()
        tips = (self.tip(self.core), self.tip(self.embed_url))
        self.claude = "1.0.2"
        self.calls.clear()
        self.assertEqual(self.push(), 0)
        self.assertEqual((self.tip(self.core), self.tip(self.embed_url)), tips)
        self.assertNotIn("pin", self.calls)   # hubs would restart onto an untested claude for nothing
        self.assertEqual(git("status", "--porcelain", cwd=self.repo), "")

    def test_an_embed_change_alone_goes_alone(self):
        self.push()
        core = self.tip(self.core)
        write(self.embed, "modules/pool/x.py", "X = 1\n")
        git("add", "-A", cwd=self.embed)
        git("commit", "-q", "-m", "pool", cwd=self.embed)
        self.assertEqual(self.push(), 0)
        self.assertEqual(self.tip(self.core), core)
        self.assertEqual(self.tip(self.embed_url), git("rev-parse", "HEAD", cwd=self.embed))
        self.assertEqual(self.published()["embed_sha"], git("rev-parse", "HEAD", cwd=self.embed))

    def test_a_foreign_commit_on_the_public_main_stops_everything(self):
        self.push()
        other = os.path.join(self.root, "other")
        git("clone", "-q", self.core, other)
        write(other, "core/y.py", "Y = 1\n")
        git("add", "-A", cwd=other)
        git("commit", "-q", "-m", "merged on GitHub", cwd=other)
        git("push", "-q", "origin", "main", cwd=other)
        write(self.repo, "core/x.py", "X = 1\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "Core: x", cwd=self.repo)
        embed = self.tip(self.embed_url)
        self.assertEqual(self.push(), 6)
        self.assertEqual(self.tip(self.embed_url), embed)   # nothing went, the embed neither

    def test_a_red_check_sends_nothing(self):
        for what in ("gate", "translations", "suite"):
            with self.subTest(what):
                write(self.repo, "core/x.py", f"X = '{what}'\n")
                git("add", "-A", cwd=self.repo)
                git("commit", "-q", "-m", f"Core: {what}", cwd=self.repo)
                self.bad = {"gate": [], "translations": [], "suite": []}
                self.bad[what] = [f"{what}: red"]
                before = self.tip(self.core)
                self.assertEqual(self.push(), 3)
                self.assertEqual(self.tip(self.core), before)
        self.bad = {"gate": [], "translations": [], "suite": []}
        self.assertEqual(self.push("--check"), 0)
        self.assertIsNone(self.tip(self.core))   # a check sends nothing

    def pushed(self):
        """A push -> (the code, its stdout, its stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = self.push()
        return code, out.getvalue(), err.getvalue()

    def test_the_gate_and_both_suites_go_side_by_side(self):
        together = threading.Barrier(3)   # each waits for the other two: one after another, the first never ends

        def met(result):
            def check(*args, **kw):
                together.wait(20)
                return result
            return check
        slots = {"slots": 2, "min_free_mb": 1, "max_load": 1}   # this machine takes two full runs at once
        with mock.patch.object(self.mod, "suite", met([])), mock.patch.object(self.mod, "gate", met([])), \
                mock.patch.object(self.mod.testlock, "settings", return_value=slots):
            code, out, err = self.pushed()
        self.assertEqual(code, 0, err)
        for name in ("the leak gate", "the suite with the embed", "the suite without the embed"):
            self.assertIn(f"{name}: green, ", out)

    def test_a_machine_of_one_full_run_gets_the_suites_in_turn(self):
        inside, most = [], []

        def suite(tree, embed, sha=None, core="HEAD"):
            inside.append(embed)
            most.append(len(inside))
            time.sleep(0.2)
            inside.pop()
            return []
        with mock.patch.object(self.mod, "suite", suite), mock.patch.object(self.mod.testlock, "settings", return_value=None):
            self.assertEqual(self.pushed()[0], 0)
        self.assertEqual(most, [1, 1])

    def test_each_red_check_is_said_as_its_own_and_one_that_broke_is_red(self):
        def suite(tree, embed, sha=None, core="HEAD"):
            if embed:
                raise OSError("no room on the disk")
            return ["without the embed: red tests (1): tests.test_maps.A.test_x"]
        self.bad["gate"] = ["0123abcd core/x.py: a forbidden string"]
        with mock.patch.object(self.mod, "suite", suite):
            code, out, err = self.pushed()
        self.assertEqual(code, 3)
        self.assertIsNone(self.tip(self.core))
        self.assertIsNone(self.tip(self.embed_url))
        self.assertEqual(err.splitlines(), [
            "not pushed:", "  the leak gate: 0123abcd core/x.py: a forbidden string",
            "  the suite with the embed: the check broke: OSError: no room on the disk",
            "  without the embed: red tests (1): tests.test_maps.A.test_x"])
        self.assertIn("the suite without the embed: RED, ", out)
        folder = os.path.join(self.state, "logs", "push_main")
        (name,) = os.listdir(folder)
        self.assertTrue(name.endswith("-leak-gate.log"), name)
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            self.assertEqual(f.read(), "the leak gate: 0123abcd core/x.py: a forbidden string\n")

    def test_red_translations_end_it_before_the_long_checks(self):
        self.bad["translations"] = ["translations: a key is missing"]
        self.assertEqual(self.pushed()[0], 3)
        self.assertEqual([c for c in self.calls if c[0] in ("gate", "suite")], [])

    def test_the_gate_reads_what_the_public_main_does_not_have(self):
        self.push()
        write(self.repo, "core/x.py", "X = 1\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "Core: x", cwd=self.repo)
        public = self.tip(self.core)
        self.calls.clear()
        self.push()
        gates = [c for c in self.calls if c[0] == "gate"]
        self.assertEqual(gates[-1][1][-1], f"^{public}")

    def test_new_changes_lines_need_the_heading_of_the_day(self):
        self.push()
        write(self.repo, "CHANGES.md", "# What's new\n\n## 2001-01-01\n- one\n- two\n")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "CHANGES", cwd=self.repo)
        self.assertEqual(self.push(), 4)

    def test_uncommitted_work_or_another_branch_is_refused(self):
        write(self.repo, "core/version.py", 'CLAUDE_TESTED = "9"\n')
        self.assertEqual(self.push(), 2)
        git("checkout", "-q", "--", "core/version.py", cwd=self.repo)
        git("checkout", "-q", "-b", "side", cwd=self.repo)
        self.assertEqual(self.push(), 2)


class Suite(Base):
    def test_the_two_trees_the_suite_runs_on(self):
        from tools import oss_open
        mod = load("push_main")   # its own suite, not the stand-in
        seen = []

        def run(tree, log):
            nested = os.path.join(tree, "embed", "acme")
            inside = os.path.exists(os.path.join(nested, ".git"))
            seen.append((os.path.isfile(os.path.join(nested, "embed.json")),
                         os.path.isfile(os.path.join(tree, "core", "version.py")),
                         os.path.isfile(os.path.join(tree, "core", "late.py")),
                         git("status", "--porcelain", cwd=tree),
                         inside and (git("rev-parse", "HEAD", cwd=nested), git("symbolic-ref", "--short", "HEAD", cwd=nested),
                                     git("remote", cwd=nested))))
            return []
        head = git("rev-parse", "HEAD", cwd=self.embed)
        write(self.embed, "late.py", "L = 1\n")   # committed after push read the sha it pushes: not what is tested
        git("add", "-A", cwd=self.embed)
        git("commit", "-q", "-m", "late", cwd=self.embed)
        core = git("rev-parse", "HEAD", cwd=self.repo)
        write(self.repo, "core/late.py", "L = 1\n")   # the same in the main copy: another session's commit
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "late", cwd=self.repo)
        with mock.patch.object(oss_open, "suite", run):
            self.assertEqual(mod.suite(self.repo, self.embed, head, core) + mod.suite(self.repo, None, core=core), [])
        # with the embed at the sha it pushes, nested as a repository of its own on main, with no remote, ignored as in
        # the main copy (the tests tell a nested embed from one tracked in the tree by its .git: tracked, they want the
        # move's shims the open history never carried); without it — the open tree; both clean, both of the core's
        # commit that push gated and pushes, not of a later HEAD
        self.assertEqual(seen, [(True, True, False, "", (head, "main", "")), (False, True, False, "", False)])

    def test_a_red_suite_is_refused_with_its_tests_and_keeps_its_whole_output(self):
        """The refusal said "FAILED (chunks: 1)" alone, and finding the names took another whole run."""
        write(self.repo, "tools/test.py", """import os, sys
print("the first line of a long output")
if os.path.isdir("embed"):
    print("OK")
    sys.exit(0)
print("===== tests.test_maps.A.test_x …")
print("FAIL: test_x (tests.test_maps.A.test_x) (i=1)")
print("FAIL: test_x (tests.test_maps.A.test_x) (i=2)")
print("ERROR: setUpClass (tests.test_maps.B)")
print("HUNG: test_y (tests.test_maps.C.test_y) — over 300 s without a result; its process was stopped")
print("one\\ntwo\\nRan 9 tests in 1.0s (3 chunks, 2 processes)")
print("a warning", file=sys.stderr)
print("FAILED (chunks: 1)", file=sys.stderr)
sys.exit(1)
""")
        git("add", "-A", cwd=self.repo)
        git("commit", "-q", "-m", "tests", cwd=self.repo)
        said = io.StringIO()
        with mock.patch.object(self.mod, "suite", load("push_main").suite), contextlib.redirect_stderr(said):
            self.assertEqual(self.push(), 3)
        self.assertIsNone(self.tip(self.core))
        self.assertIn("without the embed: red tests (3): tests.test_maps.A.test_x, tests.test_maps.B, "
                      "HUNG: test_y (tests.test_maps.C.test_y); ", said.getvalue())
        folder = os.path.join(self.state, "logs", "push_main")
        (name,) = os.listdir(folder)   # the green run with the embed leaves none
        self.assertIn(os.path.join(folder, name), said.getvalue())
        with open(os.path.join(folder, name), encoding="utf-8") as f:
            text = f.read()
        self.assertIn("the first line of a long output", text)
        self.assertIn("a warning", text)

    def test_an_output_that_cannot_be_saved_still_names_the_tests(self):
        from tools import oss_open
        write(self.state, "logs", "a file in the folder's place")
        said = oss_open.keep_output(os.path.join(self.state, "logs", "push_main", "x.log"), "FAIL: test_x (tests.test_maps.A.test_x)\n")
        self.assertIn("tests.test_maps.A.test_x", said)
        self.assertIn("not saved", said)


class Release(unittest.TestCase):
    """tools/release.py of a published pair: the embed's own HEAD is part of what is published."""

    def test_an_embed_commit_after_the_push_holds_the_release(self):
        mod = load("release")
        with tempfile.TemporaryDirectory() as tmp:
            embed = os.path.join(tmp, "embed", "acme")
            git("init", "-q", "-b", "main", embed)
            write(embed, "embed.json", "{}\n")
            git("add", "-A", cwd=embed)
            git("commit", "-q", "-m", "e", cwd=embed)
            sha = git("rev-parse", "HEAD", cwd=embed)
            self.assertIsNone(mod.embed_unpublished(tmp, {"embed_sha": sha}))
            self.assertIsNone(mod.embed_unpublished(tmp, {}))   # a record of a pair of snapshots: nothing to hold
            write(embed, "x.py", "X = 1\n")
            git("add", "-A", cwd=embed)
            git("commit", "-q", "-m", "after", cwd=embed)
            self.assertIn("push_main", mod.embed_unpublished(tmp, {"embed_sha": sha}))
            # work on a branch of its own is not what a release publishes: its main is
            git("reset", "-q", "--hard", sha, cwd=embed)
            git("checkout", "-q", "-b", "feature", cwd=embed)
            write(embed, "y.py", "Y = 1\n")
            git("add", "-A", cwd=embed)
            git("commit", "-q", "-m", "feature", cwd=embed)
            self.assertIsNone(mod.embed_unpublished(tmp, {"embed_sha": sha}))


class Pin(unittest.TestCase):
    """The pin itself (tools/compat.py --pin): HUB_PIN_CLAUDE names the version by hand — a newer claude than the
    stable channel's goes out with the nightly, marked so that the next nightlies keep it; the channel is not asked."""
    def test_the_version_given_by_hand_is_written(self):
        from tests.fakes import claude_downloads
        from tools import compat
        srv = claude_downloads.Server(claude_downloads.Key(), "2.1.355")   # Anthropic has the release
        srv.pointer = b"<html>blocked</html>\n"   # asked — the pin refuses with code 11
        self.addCleanup(srv.close)
        with tempfile.TemporaryDirectory(prefix="pushmain-pin-") as tree:
            write(tree, "core/version.py", 'CLAUDE_TESTED = "2.1.218"\n')
            with mock.patch.dict(os.environ, {"HUB_PIN_CLAUDE": "2.1.355", "HUB_CLAUDE_DOWNLOADS": srv.url}):
                load("push_main").pin(tree)
            with open(os.path.join(tree, "core", "version.py"), encoding="utf-8") as f:
                self.assertEqual(f.read(), f'CLAUDE_TESTED = "2.1.355"  {compat.HAND}\n')


if __name__ == "__main__":
    unittest.main()
