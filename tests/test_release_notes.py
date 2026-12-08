"""tools/release_notes.py: the text of a GitHub release is the CHANGES.md items since the previous release, as they are.
Two local git repositories stand for the public one; nothing here reaches GitHub."""
import tests  # noqa: F401 — hide the machine's settings
import importlib.util
import os
import subprocess
import sys
import tempfile
import types
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
from tools import release  # noqa: E402

OLD = "# Changes\n\n## 2026-12-01\n\n- The first thing — thanks: @outsider (PR #1)\n"
NEW = OLD.replace("## 2026-12-01", "## 2026-12-02\n\n- A newer thing\n  that wraps over two lines — thanks: @a, @b (PR #2, #3)\n\n## 2026-12-01")


def load(name, *path):
    spec = importlib.util.spec_from_file_location(name, os.path.join(ROOT, *path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Notes(unittest.TestCase):
    def setUp(self):
        self.mod = load("hub_test_release_notes", "tools", "release_notes.py")
        tmp = tempfile.TemporaryDirectory(prefix="release-notes-")
        self.addCleanup(tmp.cleanup)
        self.repo = os.path.join(tmp.name, "public")
        self.git("init", "-q", "-b", "main", self.repo)

    def git(self, *args):
        return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *args], check=True,
                              capture_output=True, text=True, stdin=subprocess.DEVNULL).stdout.strip()

    def release(self, tag, changes):
        with open(os.path.join(self.repo, "CHANGES.md"), "w", encoding="utf-8") as f:
            f.write(changes)
        self.git("-C", self.repo, "add", "-A")
        self.git("-C", self.repo, "commit", "-q", "-m", tag)
        self.git("-C", self.repo, "tag", tag)

    def test_the_items_since_the_previous_release_as_the_changelog_has_them(self):
        self.release("v1.0.0", OLD)
        self.release("v1.1.0", NEW)
        text = self.mod.of(self.repo, "v1.1.0")
        self.assertEqual(text, release.notes(NEW, OLD))
        self.assertIn("A newer thing\n  that wraps over two lines — thanks: @a, @b (PR #2, #3)", text)   # the thanks line stays
        self.assertNotIn("The first thing", text)                # an item of the earlier release is not repeated
        self.assertNotIn("## Thanks", text)                      # no section of its own, no list of logins in the tool

    def test_the_first_release_takes_the_last_day(self):
        self.release("v1.0.0", NEW)
        self.assertEqual(self.mod.of(self.repo, "v1.0.0"), release.notes(NEW, ""))

    def test_the_previous_one_is_the_nearest_lower_release(self):
        self.release("v1.0.0", OLD)
        self.release("v1.1.0", NEW)
        self.release("v1.2.0", NEW + "\n## 2026-12-03\n\n- Later\n")
        self.assertEqual(self.mod.of(self.repo, "v1.1.0"), release.notes(NEW, OLD))   # not v1.2.0 and not the last tag
        self.assertNotIn("The first thing", self.mod.of(self.repo, "v1.2.0"))

    def test_what_is_not_a_release_tag_is_refused(self):
        self.release("v1.0.0", OLD)
        with self.assertRaises(release.Refused):
            self.mod.of(self.repo, "nightly")
        with self.assertRaises(release.Refused):
            self.mod.of(self.repo, "v9.9.9")                     # no such tag

    def test_the_command_writes_the_file_upload_takes_with_notes(self):
        self.release("v1.0.0", OLD)
        self.release("v1.1.0", NEW)
        out = os.path.join(os.path.dirname(self.repo), "notes.md")
        self.assertEqual(self.mod.main(["v1.1.0", "--repo", self.repo, "--out", out]), 0)
        with open(out, encoding="utf-8", newline="") as f:
            self.assertEqual(f.read(), release.notes(NEW, OLD) + "\n")


class Wired(unittest.TestCase):
    """The two places that create a release pass the file to upload.py --notes."""

    def test_the_plan_of_an_open_release_writes_the_notes_and_passes_them(self):
        factory = load("hub_test_factory_notes", "tools", "package", "factory.py")
        rows = factory.plan_open("https://acme.example.test/hub", "acme/hub", "v1.2.3", "/out", relay="relay.txt")
        notes = os.path.join("/out", "release-notes.md")
        (write,) = [r for r in rows if "release_notes.py" in r]
        self.assertIn("v1.2.3", write)
        self.assertIn(f"--out {notes}", write)
        (up,) = [r for r in rows if "upload.py" in r]
        self.assertIn(f"--notes {notes}", up)
        self.assertLess(rows.index(write), rows.index(up))       # the file exists before upload.py reads it

    def test_the_opening_passes_the_notes_with_the_assets(self):
        oss = load("hub_test_oss_open_notes", "tools", "oss_open.py")
        a = types.SimpleNamespace(repo_slug="acme/agents-hub", remote="/x/public.git", assets="/x/assets", tag="v1.0.0",
                                  work="/x/work", pushed="c" * 40, catalog_slug="acme/plugins", catalog_remote=None)
        calls = []

        def run(cmd, **kw):
            calls.append(cmd)
            return types.SimpleNamespace(returncode=0, stdout="", stderr="")
        with mock.patch.object(oss, "run", run), mock.patch.object(oss, "remote_heads", lambda *x: {"x": "c" * 40}), \
                mock.patch.object(oss.os, "listdir", lambda p: ["agents-hub-v1.0.0-linux.tar.gz"]):
            a.remote = None   # the real repository: the release is made
            do = next(do for what, do in oss.steps(a, "/x/tree", "c" * 40, None) if "release assets" in what)
            do()
        (write,) = [c for c in calls if any("release_notes.py" in x for x in c)]
        (up,) = [c for c in calls if any("upload.py" in x for x in c)]
        notes = up[up.index("--notes") + 1]
        self.assertEqual(write[write.index("--out") + 1], notes)
        self.assertLess(calls.index(write), calls.index(up))


if __name__ == "__main__":
    unittest.main()
