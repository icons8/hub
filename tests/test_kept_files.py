"""The working copy of a removed executor (the remove_after_hours term, `hub session remove`) goes without its files
git ignores being lost: data and assets a session laid next to its code (other copies linked to them) move to
<state>/kept/<session>-<time>/, the fact session.worktree_removed names the folder (kept_files) and whoever raised the
session gets a line (core/keptfiles.py). Build junk and the repo's own files go with the copy, as before. On a real git,
the daemon with a stub host."""
import tests  # noqa: F401 — do not see the machine's settings
import json
import os
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import journal, keptfiles
from core.daemon import Hub
from hosts import worktree
from tests.test_copy_drop import OWNER, git, repo

HOUR = 3600


class Kept(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="kept-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = repo(self.tmp)
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write("assets/\n*.bin\n")
        git(self.repo, "commit", "-q", "-am", "ignore assets")
        self.now = 1_000_000.0
        self.state = os.path.join(self.tmp, "state")
        self.h = Hub(self.state, types.SimpleNamespace(), clock=lambda: self.now)
        self.h.execute = lambda action: None
        rec = self.h.record
        rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        rec("owner.settings", None, {"parallel": 10, "channel": "core"})
        rec("session.requested", "maps", {"cwd": self.repo, "session_id": "s-m", "role": "agent", **OWNER})
        rec("session.started", "maps", {})
        rec("session.folder", "maps", {"channel": "core", "git": "ok", "dirty": 0}, src="core")
        self.h.config = {"executors": {"remove_after_hours": 6}}
        for name, value in (("cwd_folders", set()), ("free_space", 1000 * worktree.GB)):
            patch = mock.patch.object(worktree, name, return_value=value)
            patch.start()
            self.addCleanup(patch.stop)

    def raise_(self, name):
        self.h.record("task.run_requested", name, {"task": "do it", "channel": "session", "owner": False,
                                                   "sender": "maps"})
        self.h.run_tasks()
        for _ in range(100):
            job = self.h.preparing.get(name)
            if not job:
                break
            job["done"].wait(30)
            self.h.run_tasks()
        sess = self.h.state["sessions"][name]
        self.assertTrue(os.path.isdir(sess["worktree"]["path"]), sess)
        return sess

    def handed_in(self, name, hours_ago):
        """Handed in and asleep for hours_ago: its task answered, its brief delivered (the stub host types nothing)."""
        sess = self.h.state["sessions"][name]
        sess["state"], sess["since"] = "retired", self.now - hours_ago * HOUR
        for d in self.h.state["delegations"].values():
            if d["session"] == name:
                d["state"] = "replied"
        for m in self.h.state["messages"].values():
            if m["session"] == name:
                m["state"] = "delivered"

    def clean(self):
        """Two ticks: git in the background (clean_worktrees), the next tick writes the facts."""
        self.h.clean_worktrees()
        if self.h.cleaner:
            self.h.cleaner.join(60)
        self.h.clean_worktrees()

    def facts(self, kind):
        return [e for e in journal.read(os.path.join(self.state, "journal.jsonl")) if e["type"] == kind]

    def put(self, path, rel, data="x"):
        full = os.path.join(path, rel)
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w") as f:
            f.write(data)

    def test_the_term_removes_a_handed_in_executors_copy_and_its_ignored_files_go_to_the_archive(self):
        # 17.12: an executor handed in, slept the term out, and the core removed its copy with assets/ — gigabytes other
        # executors linked to; the branch was kept, the files git ignores were not
        x = self.raise_("maps-x")
        path, branch = x["worktree"]["path"], x["worktree"]["branch"]
        self.put(path, "assets/base/face.obj", "v 0 0 0\n")
        self.put(path, "out/run.bin", "data")
        self.put(path, "node_modules/pkg/i.js", "junk")   # build junk: goes with the copy, as before
        self.put(path, "pkg/__pycache__/m.cpython-312.pyc", "pyc")
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        self.assertEqual(self.h.state["sessions"]["maps-x"]["state"], "removed")
        self.clean()
        self.assertFalse(os.path.exists(path))
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        kept = f["data"]["kept_files"]
        self.assertEqual(os.path.dirname(kept), os.path.join(self.state, keptfiles.FOLDER))
        self.assertTrue(os.path.basename(kept).startswith("maps-x-"), kept)
        files = os.path.join(kept, keptfiles.FILES)
        with open(os.path.join(files, "assets", "base", "face.obj")) as fh:
            self.assertEqual(fh.read(), "v 0 0 0\n")
        self.assertTrue(os.path.isfile(os.path.join(files, "out", "run.bin")))
        self.assertEqual(sorted(os.listdir(files)), ["assets", "out"])   # no junk, no bytecode
        with open(os.path.join(kept, keptfiles.INFO)) as fh:
            info = json.load(fh)
        self.assertEqual((info["session"], info["from"], info["branch"], info["done"]), ("maps-x", path, branch, True))
        self.assertEqual(sorted(info["files"]), ["assets/", "out/run.bin"])
        self.assertIn(kept, f["data"]["why"])
        # whoever raised it hears where the files went
        lines = [m for m in self.h.state["messages"].values() if m["session"] == "maps" and kept in m["text"]]
        self.assertEqual(len(lines), 1, [m["text"] for m in self.h.state["messages"].values()])

    def test_the_line_about_moved_files_does_not_wake_whoever_raised_the_executor(self):
        # 17.12: every removal of an executor's copy woke its lead for a line that asks nothing of it — an "FYI" now:
        # it rides with the lead's next message
        x = self.raise_("maps-x")
        self.put(x["worktree"]["path"], "assets/base/face.obj", "v 0 0 0\n")
        self.handed_in("maps-x", 7)
        self.h.record("turn.stopped", "maps", {"result": "done"})
        before = self.h.state["sessions"]["maps"]["state"]
        self.assertIn(before, ("waiting", "parked"))
        self.h.retire_executors()
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        lines = [m for m in self.h.state["messages"].values()
                 if m["session"] == "maps" and f["data"]["kept_files"] in m["text"]]
        self.assertEqual(len(lines), 1, [m["text"] for m in self.h.state["messages"].values()])
        self.assertTrue(lines[0].get("fyi"), lines[0])
        self.assertEqual(lines[0]["state"], "aside", lines[0])
        self.assertEqual(self.h.state["sessions"]["maps"]["state"], before)

    def test_a_copy_with_nothing_but_build_junk_goes_as_before_with_no_archive(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "node_modules/pkg/i.js", "junk")
        with open(os.path.join(self.repo, ".env"), "w") as f:   # the repo's own ignored file, the copy has the same
            f.write("A=1\n")
        self.put(path, ".env", "A=1\n")
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        self.clean()
        self.assertFalse(os.path.exists(path))
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertNotIn("kept_files", f["data"])
        self.assertFalse(os.path.exists(os.path.join(self.state, keptfiles.FOLDER)))

    def test_a_copy_kept_for_its_changes_keeps_its_ignored_files_in_place(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj")
        self.put(path, "a.txt", "changed\n")   # an uncommitted change: the copy stays, as before
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertNotIn("kept_files", f["data"])
        self.assertTrue(os.path.isfile(os.path.join(path, "assets", "a.obj")))

    def test_a_kept_copy_whose_changes_got_committed_goes_on_a_later_look_with_its_ignored_files_moved(self):
        # a kept copy is looked at again (core/keptcopies.py): its ignored files go aside then, the hub hears of the
        # keep once
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        self.put(path, "a.txt", "changed\n")
        self.removed("maps-x")
        self.clean()
        self.assertTrue(os.path.isfile(os.path.join(path, "assets", "a.obj")))
        git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-am", "the change")
        self.now += HOUR - 60
        self.clean()   # not within the hour
        self.assertEqual(len(self.facts("session.worktree_removed")), 1)
        self.now += 120
        self.clean()
        first, again = self.facts("session.worktree_removed")
        self.assertFalse(first["data"]["ok"], first)
        self.assertTrue(again["data"]["ok"], again)
        self.assertFalse(os.path.exists(path))
        with open(os.path.join(again["data"]["kept_files"], keptfiles.FILES, "assets", "a.obj")) as fh:
            self.assertEqual(fh.read(), "obj")
        kept = [m for m in self.h.state["messages"].values() if "is kept" in (m.get("text") or "")]
        self.assertEqual(len(kept), 1, [m["text"] for m in kept])

    def test_a_copy_git_keeps_after_the_move_gets_its_files_back(self):
        # remove refused after the files went aside (here: commits only HEAD holds) — they come back to the copy
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        git(path, "checkout", "-q", "--detach")
        self.put(path, "b.txt", "b")
        git(path, "add", "b.txt")
        git(path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "detached")
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertNotIn("kept_files", f["data"])
        with open(os.path.join(path, "assets", "a.obj")) as fh:
            self.assertEqual(fh.read(), "obj")
        self.assertEqual(os.listdir(os.path.join(self.state, keptfiles.FOLDER)) if os.path.isdir(
            os.path.join(self.state, keptfiles.FOLDER)) else [], [])

    def test_ignored_files_with_no_folder_on_their_disk_keep_the_copy(self):
        # moving across disks is a copy of gigabytes: the copy stays where it is, the reason says why
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj")
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        with mock.patch.object(keptfiles, "_same_disk", return_value=False):
            self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertIn("assets/", f["data"]["why"])
        self.assertTrue(os.path.isfile(os.path.join(path, "assets", "a.obj")))

    def test_a_repo_on_another_disk_than_the_state_keeps_the_files_in_its_git_folder(self):
        # a repo on an external drive: its copies would never go; the repo's own .git is on their disk
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        self.removed("maps-x")
        real = keptfiles._same_disk
        with mock.patch.object(keptfiles, "_same_disk", lambda a, b: b != self.state and real(a, b)):
            self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        kept = f["data"]["kept_files"]
        self.assertEqual(os.path.dirname(kept), os.path.join(self.repo, ".git", keptfiles.REPO_FOLDER))
        with open(os.path.join(kept, keptfiles.FILES, "assets", "a.obj")) as fh:
            self.assertEqual(fh.read(), "obj")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")   # the main checkout stays clean

    def test_environments_an_install_makes_again_go_with_the_copy(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write(".venv/\n*.egg-info/\n")
        git(self.repo, "commit", "-q", "-am", "ignore envs")
        git(path, "merge", "-q", "--ff-only", "main")
        self.put(path, ".venv/lib/x.py", "x")
        self.put(path, "pkg.egg-info/PKG-INFO", "x")
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertNotIn("kept_files", f["data"])

    def ignore(self, path, lines):
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write(lines)
        git(self.repo, "commit", "-q", "-am", "ignore more")
        git(path, "merge", "-q", "--ff-only", "main")

    def test_a_build_cache_inside_a_folder_ignored_whole_goes_with_the_copy(self):
        # 25.12: git names .build/ alone, the DerivedData in it moved along: gigabytes in kept/, no disk freed
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.ignore(path, ".build/\nwork/\n")
        self.put(path, ".build/DerivedData/Build/app.o", "o")
        self.put(path, ".build/DerivedData-tests/Build/app.o", "o")
        self.put(path, ".build/shots/one.png", "png")
        self.put(path, ".build/run.log", "log")
        self.put(path, "work/data/build/model.txt", "m")   # "build" inside a folder of data may be data
        self.put(path, "work/clone/.git/HEAD", "ref")      # a repository of its own moves whole
        self.put(path, "work/clone/node_modules/i.js", "js")
        self.removed("maps-x")
        self.clean()
        self.assertFalse(os.path.exists(path))
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        files = os.path.join(f["data"]["kept_files"], keptfiles.FILES)
        self.assertEqual(sorted(os.listdir(os.path.join(files, ".build"))), ["run.log", "shots"])
        for rel in (".build/shots/one.png", ".build/run.log", "work/data/build/model.txt",
                    "work/clone/.git/HEAD", "work/clone/node_modules/i.js"):
            self.assertTrue(os.path.isfile(os.path.join(files, rel)), rel)
        self.assertEqual(keptfiles._read_info(f["data"]["kept_files"])["files"],
                         [".build/", "work/"])

    def test_a_working_copy_inside_a_skipped_cache_keeps_the_copy(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.ignore(path, ".build/\n")
        self.put(path, ".build/shots/one.png", "png")
        git(self.repo, "worktree", "add", "-q", os.path.join(path, ".build", "DerivedData", "tool"), "-b", "tool")
        self.put(path, ".build/DerivedData/tool/new.txt", "work")   # one with nothing to lose goes: test_nested_trees
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertTrue(os.path.isfile(os.path.join(path, ".build", "shots", "one.png")))
        self.assertTrue(os.path.isfile(os.path.join(path, ".build", "DerivedData", "tool", ".git")))

    def test_a_folder_of_nothing_but_a_build_cache_leaves_no_archive(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.ignore(path, ".build/\n")
        self.put(path, ".build/DerivedData/Build/app.o", "o")
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertNotIn("kept_files", f["data"])
        self.assertFalse(os.path.exists(path))

    def test_a_copy_git_keeps_gets_the_parts_of_a_split_folder_back(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.ignore(path, ".build/\n")
        self.put(path, ".build/DerivedData/Build/app.o", "o")
        self.put(path, ".build/shots/one.png", "png")
        self.removed("maps-x")
        with mock.patch.object(worktree, "remove", lambda info, **kw: (False, "git keeps it")):
            self.clean()
        for rel in (".build/DerivedData/Build/app.o", ".build/shots/one.png"):
            self.assertTrue(os.path.isfile(os.path.join(path, rel)), rel)
        self.assertEqual(os.listdir(os.path.join(self.state, keptfiles.FOLDER)), [])

    def kept_of(self, lines, files):
        """A removed session's copy with these ignored files -> (its path, the fact's data, the folder's files/)."""
        path = self.raise_("maps-x")["worktree"]["path"]
        self.ignore(path, lines)
        for rel in files:
            self.put(path, rel, rel)
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        return path, f["data"], os.path.join(f["data"].get("kept_files") or self.tmp, keptfiles.FILES)

    def test_a_name_that_only_begins_as_an_xcode_cache_is_data(self):
        path, data, files = self.kept_of("/DerivedData-*\nwork/\n", [
            "DerivedData-export.csv", "DerivedData-tests/Build/app.o", "DerivedData-2024/table.csv",
            "work/DerivedData-2024/table.csv", "work/DerivedData-2024/build/a.csv", "work/study/DerivedData/table.csv",
            "work/DerivedData-ui/Build/app.o"])
        self.assertTrue(data["ok"], data)
        self.assertFalse(os.path.exists(path))
        for rel in ("DerivedData-export.csv", "DerivedData-2024/table.csv", "work/DerivedData-2024/table.csv",
                    "work/study/DerivedData/table.csv"):
            self.assertTrue(os.path.isfile(os.path.join(files, rel)), rel)
        self.assertFalse(os.path.exists(os.path.join(files, "DerivedData-tests")))
        self.assertFalse(os.path.exists(os.path.join(files, "work", "DerivedData-ui")))

    def test_what_a_junction_leads_to_is_not_touched(self):
        # Windows: os.walk enters a junction, and it may lead to the main checkout's folder
        dest = os.path.join(self.tmp, "dest")
        for rel in ("work/linked/node_modules/i.js", "node_link/i.js", "work/node_modules/i.js", "work/a.txt"):
            self.put(os.path.join(dest, keptfiles.FILES), rel)
        with mock.patch.object(os.path, "isjunction", lambda p: os.path.basename(p) in ("linked", "node_link")):
            self.assertTrue(keptfiles._prune(dest))
        files = os.path.join(dest, keptfiles.FILES)
        self.assertTrue(os.path.isfile(os.path.join(files, "work", "linked", "node_modules", "i.js")))
        self.assertTrue(os.path.isfile(os.path.join(files, "node_link", "i.js")))
        self.assertFalse(os.path.exists(os.path.join(files, "work", "node_modules")))

    def test_a_repository_loses_nothing_wherever_it_lies(self):
        path, data, files = self.kept_of("work/\n", [
            "work/venv/src/pkg/.git/HEAD", "work/venv/lib/a.py",             # a package installed for editing
            "work/a/venv/m.git/HEAD", "work/a/venv/m.git/objects/aa/b", "work/a/venv/m.git/refs/heads/x",
            "work/Pods/.git/HEAD",                                             # a clone with the name of a cache
            "work/mirror.git/HEAD", "work/mirror.git/objects/aa/b", "work/mirror.git/refs/heads/venv/fix",   # a bare one
            "work/DerivedData/SourcePackages/checkouts/lib/.git/HEAD",         # Xcode's own clone: made again
            "work/DerivedData/Build/app.o",
            "work/node_modules/i.js"])
        self.assertTrue(data["ok"], data)
        for rel in ("venv/src/pkg/.git/HEAD", "Pods/.git/HEAD", "a/venv/m.git/refs/heads/x",
                    "mirror.git/refs/heads/venv/fix"):
            self.assertTrue(os.path.isfile(os.path.join(files, "work", rel)), rel)
        self.assertEqual(sorted(os.listdir(os.path.join(files, "work"))), ["Pods", "a", "mirror.git", "venv"])

    @unittest.skipUnless(platforms.current.APP_OS == "linux", "a name that is not UTF-8: Linux only")
    def test_a_name_that_is_not_utf8_is_kept(self):
        path = self.raise_("maps-x")["worktree"]["path"]
        self.ignore(path, "work/\n")
        self.put(path, "work/node_modules/i.js")
        name = bytes([0xff]) + b".txt"
        with open(os.path.join(os.fsencode(path), b"work", name), "wb") as f:
            f.write(b"data")
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertEqual(os.listdir(os.path.join(os.fsencode(f["data"]["kept_files"]), b"files", b"work")), [name])

    def test_a_cache_that_cannot_be_read_stays(self):
        dest = os.path.join(self.tmp, "dest")
        self.put(os.path.join(dest, keptfiles.FILES), "work/venv/closed/a.py")
        scan = os.scandir

        def closed(p):
            if os.path.basename(p) == "closed":
                raise PermissionError(13, "Permission denied")
            return scan(p)
        with mock.patch.object(keptfiles.os, "scandir", closed):
            self.assertTrue(keptfiles._prune(dest))
        self.assertTrue(os.path.isfile(os.path.join(dest, keptfiles.FILES, "work", "venv", "closed", "a.py")))

    def test_a_hub_stopped_before_the_junk_is_erased_still_tells_of_the_folder(self):
        path = self.raise_("maps-x")["worktree"]["path"]
        self.ignore(path, ".build/\n")
        for rel in (".build/DerivedData/Build/app.o", ".build/shots/one.png"):
            self.put(path, rel)
        self.removed("maps-x")
        info = {"path": path, "repo": self.repo, "branch": "task/maps-x"}

        def killed(dest):
            raise KeyboardInterrupt   # as a stop: nothing after it runs
        with mock.patch.object(keptfiles, "_prune", killed), self.assertRaises(KeyboardInterrupt):
            keptfiles.remove(info, self.state, "maps-x")
        ok, why = keptfiles.remove(info, self.state, "maps-x")
        self.assertTrue(ok, why)
        root = os.path.join(self.state, keptfiles.FOLDER)
        (folder,) = os.listdir(root)
        self.assertIn(folder, why)
        self.assertEqual(os.listdir(os.path.join(root, folder, keptfiles.FILES, ".build")), ["shots"])

    def test_a_copy_git_cut_to_a_shell_leaves_the_files_in_the_folder_not_in_the_shell(self):
        # Windows: git erased the copy and its .git, a program holds the root: back in the shell they would keep it
        # for good (a folder without .git holding files is not erased)
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        self.removed("maps-x")

        def cut(info, **kw):
            for name in (".git", "a.txt", ".gitignore"):
                os.remove(os.path.join(path, name))
            return False, "the folder stays"
        with mock.patch.object(worktree, "remove", cut):
            self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(os.path.exists(os.path.join(path, "assets")))
        kept = f["data"]["kept_files"]
        self.assertTrue(os.path.isfile(os.path.join(kept, keptfiles.FILES, "assets", "a.obj")))
        self.assertTrue(keptfiles._read_info(kept)["done"])
        # the copy is not removed, its files moved all the same: whoever raised it hears where
        lines = [m for m in self.h.state["messages"].values() if m["session"] == "maps" and kept in m["text"]]
        self.assertEqual(len(lines), 1)

    def test_a_working_copy_under_build_junk_in_an_ignored_folder_keeps_the_copy(self):
        # the folder moves whole: a linked copy under its build/ would be cut from its repo too
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write("work/\n")
        git(self.repo, "commit", "-q", "-am", "ignore work")
        git(path, "merge", "-q", "--ff-only", "main")
        self.put(path, "work/notes.txt", "n")
        git(self.repo, "worktree", "add", "-q", os.path.join(path, "work", "build", "tool"), "-b", "tool")
        self.put(path, "work/build/tool/new.txt", "work")
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertTrue(os.path.isfile(os.path.join(path, "work", "notes.txt")))

    def test_a_working_copy_of_a_repository_among_the_ignored_files_keeps_the_copy(self):
        # .claude/worktrees inside a copy: moving it would cut those copies from their repo, erasing them loses their work
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write("inner/\n")
        git(self.repo, "commit", "-q", "-am", "ignore inner")
        git(path, "merge", "-q", "--ff-only", "main")
        git(self.repo, "worktree", "add", "-q", os.path.join(path, "inner", "side"), "-b", "side")
        self.put(path, "inner/side/new.txt", "work")
        self.handed_in("maps-x", 7)
        self.h.retire_executors()
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertTrue(os.path.isfile(os.path.join(path, "inner", "side", "new.txt")))


    def removed(self, name, hours_ago=7):
        self.handed_in(name, hours_ago)
        self.h.retire_executors()
        self.assertEqual(self.h.state["sessions"][name]["state"], "removed")

    @unittest.skipIf(os.name == "nt", "links need the right to make them on Windows")
    def test_an_ignored_kept_json_of_the_copy_and_its_link_out_stay_whole(self):
        # the note of the folder lies beside files/, never over a path of the copy
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        with open(os.path.join(self.repo, ".gitignore"), "a") as f:
            f.write("kept.json\nlink.json\n")
        git(self.repo, "commit", "-q", "-am", "ignore notes")
        git(path, "merge", "-q", "--ff-only", "main")
        self.put(path, "kept.json", '{"mine": 1}')
        outside = os.path.join(self.tmp, "outside.json")
        with open(outside, "w") as f:
            f.write("outside")
        os.symlink(outside, os.path.join(path, "link.json"))   # portable: skipped on Windows above
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        files = os.path.join(f["data"]["kept_files"], keptfiles.FILES)
        with open(os.path.join(files, "kept.json")) as fh:
            self.assertEqual(fh.read(), '{"mine": 1}')
        self.assertEqual(os.readlink(os.path.join(files, "link.json")), outside)
        with open(outside) as fh:
            self.assertEqual(fh.read(), "outside")

    def test_an_untracked_file_keeps_the_copy_even_when_the_owners_status_hides_them(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        git(self.repo, "config", "status.showUntrackedFiles", "no")
        self.put(path, "assets/a.obj", "obj")
        self.put(path, "notes.txt", "work")
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertTrue(os.path.isfile(os.path.join(path, "notes.txt")))
        self.assertTrue(os.path.isfile(os.path.join(path, "assets", "a.obj")))

    def test_the_files_do_not_go_back_over_a_file_made_meanwhile_and_a_failure_brings_them_back(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "old")
        self.put(path, "out.bin", "old")
        self.removed("maps-x")

        def refuse(info, **kw):
            with open(os.path.join(path, "out.bin"), "w") as f:   # a program wrote it again meanwhile
                f.write("new")
            return False, "refused"
        with mock.patch.object(worktree, "remove", refuse):
            self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        with open(os.path.join(path, "out.bin")) as fh:
            self.assertEqual(fh.read(), "new")
        with open(os.path.join(path, "assets", "a.obj")) as fh:
            self.assertEqual(fh.read(), "old")
        with open(os.path.join(f["data"]["kept_files"], keptfiles.FILES, "out.bin")) as fh:
            self.assertEqual(fh.read(), "old")   # the older one waits in the folder the fact names

    def test_git_raising_after_the_move_brings_the_files_back(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        self.removed("maps-x")
        with mock.patch.object(worktree, "remove", side_effect=OSError("disk")):
            self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertFalse(f["data"]["ok"], f)
        self.assertIn("disk", f["data"]["why"])
        self.assertNotIn("kept_files", f["data"])
        self.assertTrue(os.path.isfile(os.path.join(path, "assets", "a.obj")))
        self.assertEqual(os.listdir(os.path.join(self.state, keptfiles.FOLDER)), [])

    def test_a_folder_a_stopped_pass_left_is_named_by_the_next_one(self):
        # the hub stopped after the move, before git removed the copy: the files are in the folder its kept.json names
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.put(path, "assets/a.obj", "obj")
        self.removed("maps-x")
        found = keptfiles._ignored(x["worktree"], None, None)
        dest = keptfiles._folder(keptfiles._root(self.state, path), "maps-x")
        keptfiles._write_info(dest, "maps-x", x["worktree"], found, False)
        keptfiles._move(path, dest, found)
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertEqual(f["data"]["kept_files"], dest)
        self.assertTrue(keptfiles._read_info(dest)["done"])
        self.assertTrue(os.path.isfile(os.path.join(dest, keptfiles.FILES, "assets", "a.obj")))


class Tell(unittest.TestCase):
    def test_a_later_look_that_keeps_the_copy_again_is_silent(self):
        # a folder a stopped pass left (kept.json done false) is named in the reason of every look while the copy stays
        said, sent = [], []
        ctx = {"notify": lambda ev, text: said.append(text), "new_message": lambda *a, **kw: sent.append(a)}
        st = {"sessions": {"maps": {"name": "maps", "state": "idle"}}}
        sess, ev = {"name": "maps-x", "raised_by": "maps"}, {"seq": 7, "ts": 1.0}
        for _ in range(3):
            keptfiles.tell(st, ev, sess, {"ok": False, "why": "dirty", "kept_files": "/s/kept/maps-x-1"}, ctx,
                           first=False)
        self.assertEqual((said, sent), ([], []))
        keptfiles.tell(st, ev, sess, {"ok": False, "why": "dirty", "kept_files": "/s/kept/maps-x-1"}, ctx)
        self.assertEqual(len(said), 1)
        self.assertIn("is kept", said[0])
        self.assertEqual(len(sent), 1)   # the raiser hears where the files are, once


class Inventories(unittest.TestCase):
    def test_the_kept_folder_is_out_of_the_state_folders_inventories(self):
        # perms.tighten would walk gigabytes on each start and close the files' modes, `hub export` would measure and
        # --full archive them
        from core import hubexport, perms
        for name, skip in (("perms.SKIP", perms.SKIP), ("hubexport.NOT_NEEDED", hubexport.NOT_NEEDED)):
            self.assertIn(keptfiles.FOLDER, skip, name)


if __name__ == "__main__":
    unittest.main()
