"""A full disk is said, not left to git: an executor's copy is not started on a disk with no room, and git's own failure
from a full disk reads "the disk is full: N GB free on <disk>", not git's progress lines (a checkout that filled the
disk said only "Updating files: 12%"). Ahead of it, the owner gets one notice when the disk of the state or of the
copies runs low (hub.json executors.warn_disk_below_gb), with the biggest folders the hub knows. No real disk: the free
space and the sizes are stubbed."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import tempfile
import types
import unittest
from unittest import mock

import platforms
from core import executors, i18n, journal
from core.daemon import DISK_AGAIN, DISK_NOTICE, Hub
from hosts import copyfolder, worktree
from tests.test_copy_drop import OWNER, git, repo

GB = worktree.GB


class Copy(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="dfull-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = repo(self.tmp)

    def free(self, gb):
        patch = mock.patch.object(worktree, "free_space", return_value=int(gb * GB))
        patch.start()
        self.addCleanup(patch.stop)

    def failing(self, err):
        real = worktree._git

        def fake(cwd, *args, **kw):
            if args[:2] == ("worktree", "add"):
                real(cwd, *args, **kw)   # git began the checkout: a half copy is left to clean
                return 128, "", err
            return real(cwd, *args, **kw)
        return mock.patch.object(worktree, "_git", fake)

    def test_no_room_on_the_disk_refuses_before_git_with_the_free_space_and_the_disk(self):
        self.free(0.2)
        with mock.patch.object(worktree, "_add", wraps=worktree._add), \
                mock.patch.object(worktree, "_git", wraps=worktree._git) as called:
            cwd, info, err = worktree.prepare(self.repo, "maps-1")
        self.assertIsNone(cwd)
        self.assertTrue(worktree.says_disk_full(err), err)
        self.assertIn("0.2 GB free on " + worktree.disk_of(self.repo), err)
        self.assertFalse([c for c in called.call_args_list if c.args[1:3] == ("worktree", "add")])
        self.assertFalse(os.path.exists(info["path"]))
        self.assertNotIn("task/maps-1", git(self.repo, "branch", "--list"))

    def test_git_failing_on_a_full_disk_says_so_past_its_progress_lines(self):
        progress = "".join(f"Updating files:  {i}% ({i}/100)\r" for i in range(60))
        for said in ("error: unable to write file b.bin: No space left on device\nfatal: cannot create directory",
                     "error: unable to create file b.bin: There is not enough space on the disk.",
                     "fatal: write error: [Errno 28] ENOSPC"):
            with self.subTest(said=said[:30]), self.failing(progress + said):
                cwd, info, err = worktree.prepare(self.repo, "maps-2")
                self.assertIsNone(cwd)
                self.assertTrue(worktree.says_disk_full(err), err)
                self.assertNotIn("Updating files", err)
                self.assertFalse(os.path.exists(info["path"]))   # the half copy goes as before
                self.assertNotIn("task/maps-2", git(self.repo, "branch", "--list"))

    def test_a_disk_filled_by_the_checkout_itself_is_said_even_when_git_names_no_reason(self):
        # git was killed by the full disk mid-checkout and said nothing but its progress: the free space right after it
        # (before the half copy goes and gives the room back) tells the truth
        reads = [10 * GB, 0]   # before git, right after it
        with self.failing("Updating files:  41% (41/100)\r"), \
                mock.patch.object(worktree, "free_space", side_effect=lambda p: reads.pop(0) if reads else 10 * GB):
            err = worktree.prepare(self.repo, "maps-3")[2]
        self.assertTrue(worktree.says_disk_full(err), err)

    def test_any_other_failure_shows_the_reason_not_the_progress(self):
        self.free(100)
        with self.failing("Updating files:  3% (3/100)\rerror: invalid path 'a:b'\nfatal: checkout failed"):
            err = worktree.prepare(self.repo, "maps-4")[2]
        self.assertFalse(worktree.says_disk_full(err), err)
        self.assertIn("invalid path", err)
        self.assertNotIn("Updating files", err)

    def test_a_full_disk_after_another_failure_keeps_gits_own_reason_beside_it(self):
        # the checkout ate the room, then a hook failed with its own words: both are said, neither hides the other
        reads = [10 * GB, 0]
        with self.failing("Preparing worktree (new branch 'task/maps-5')\rUpdating files:  60% (60/100)\r"
                          "error: post-checkout hook exited with 1"), \
                mock.patch.object(worktree, "free_space", side_effect=lambda p: reads.pop(0) if reads else 10 * GB):
            err = worktree.prepare(self.repo, "maps-5")[2]
        self.assertTrue(worktree.says_disk_full(err), err)
        self.assertIn("post-checkout hook exited with 1", err)
        self.assertNotIn("Preparing worktree", err)

    def test_the_disk_of_a_linked_folder_is_the_disk_it_links_to(self):
        link = os.path.join(self.tmp, "linked")
        try:
            os.symlink(self.repo, link, target_is_directory=True)
        except OSError:
            self.skipTest("no right to make a link here")
        if os.name == "nt":
            self.skipTest("a drive letter names the disk on Windows, links or not")
        with mock.patch.object(os.path, "ismount", side_effect=lambda p: p in ("/", self.repo)):
            self.assertEqual(worktree.disk_of(link), self.repo)


class Checkout(unittest.TestCase):
    """2026-12: 0.4 GB free was below the 512 MB margin, but a repo's checkout of 550 MB was not compared with it: git
    filled the disk, and the hub's own journal could not be written. The room asked for is the checkout of the commit
    the copy starts from (git ls-tree, each file rounded up to a block) plus the margin left after it."""

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="dcheck-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = repo(self.tmp)
        with open(os.path.join(self.repo, "tiles.bin"), "wb") as f:
            f.write(b"x" * (3 << 20))   # 3 MB
        git(self.repo, "add", "tiles.bin")
        git(self.repo, "commit", "-q", "-m", "tiles")

    def free(self, extra):
        patch = mock.patch.object(worktree, "free_space", return_value=worktree.ADD_MIN_FREE + extra)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_checkout_is_measured_by_its_files_rounded_to_blocks(self):
        # a.txt (2 bytes), .gitignore (25 bytes): one block each; tiles.bin: 3 MB exactly
        self.assertEqual(copyfolder.checkout_bytes(self.repo, "HEAD"), (3 << 20) + 2 * copyfolder.BLOCK)
        self.assertIsNone(copyfolder.checkout_bytes(self.repo, "task/none"))

    def test_a_checkout_that_would_eat_the_margin_is_refused_before_git(self):
        self.free(1 << 20)   # the margin and 1 MB: the 3 MB checkout does not fit
        with mock.patch.object(worktree, "_git", wraps=worktree._git) as called:
            cwd, info, err = worktree.prepare(self.repo, "maps-1")
        self.assertIsNone(cwd)
        self.assertTrue(worktree.says_disk_full(err), err)
        self.assertFalse([c for c in called.call_args_list if c.args[1:3] == ("worktree", "add")])
        self.assertNotIn("task/maps-1", git(self.repo, "branch", "--list"))

    def test_a_checkout_that_fits_with_the_margin_is_made(self):
        self.free(8 << 20)
        self.assertIsNone(worktree.prepare(self.repo, "maps-2")[2])

    def test_an_existing_branch_is_measured_by_its_own_commit(self):
        git(self.repo, "branch", "task/maps-3", "HEAD~1")   # before tiles.bin: it fits
        self.free(1 << 20)
        self.assertIsNone(worktree.prepare(self.repo, "maps-3")[2])

    def test_much_free_space_is_no_proof_against_a_bigger_checkout(self):
        self.free(9 * GB)
        with mock.patch.object(copyfolder, "checkout_bytes", return_value=20 * GB):
            err = worktree.prepare(self.repo, "maps-4")[2]
        self.assertTrue(worktree.says_disk_full(err), err)

    def test_a_git_lfs_pointer_counts_as_the_file_it_names_when_the_checkout_smudges_it(self):
        # the pointer blob is some 130 bytes; git-lfs's smudge writes the real file, and a first download of the
        # object lands in the repo's LFS store too
        oid, size = "ab" * 32, 5 << 30
        pointer = f"version https://git-lfs.github.com/spec/v1\noid sha256:{oid}\nsize {size}\n"
        plain = "tile;" * 30   # 150 bytes, the size of a pointer, but not one
        for name, text in (("big.bin", pointer), ("same.bin", pointer), ("small.txt", plain)):
            with open(os.path.join(self.repo, name), "w", newline="\n") as f:
                f.write(text)
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "lfs")
        before = copyfolder.checkout_bytes(self.repo, "HEAD~1")
        measure = lambda: copyfolder.checkout_bytes(self.repo, "HEAD") - before   # noqa: E731
        with mock.patch.dict(os.environ):
            os.environ.pop("GIT_LFS_SKIP_SMUDGE", None)   # the machine's own: the global git config is the test's already
            self.assertEqual(measure(), 3 * copyfolder.BLOCK)   # no git-lfs here: the pointers stay pointers
            git(self.repo, "config", "filter.lfs.process", "git-lfs filter-process --skip")   # --skip-smudge
            self.assertEqual(measure(), 3 * copyfolder.BLOCK)
            git(self.repo, "config", "filter.lfs.process", "git-lfs filter-process")
            # two paths of one blob: a file at each; the object is downloaded into the store first, once
            self.assertEqual(measure(), 3 * size + copyfolder.BLOCK)
            store = os.path.join(self.repo, ".git", "lfs", "objects", oid[:2], oid[2:4])
            os.makedirs(store)
            open(os.path.join(store, oid), "w").close()
            self.assertEqual(measure(), 2 * size + copyfolder.BLOCK)
            with mock.patch.object(worktree, "common_dir", return_value=None):   # no store known: downloaded
                self.assertEqual(measure(), 3 * size + copyfolder.BLOCK)
            os.environ["GIT_LFS_SKIP_SMUDGE"] = "1"
            self.assertEqual(measure(), 3 * copyfolder.BLOCK)

    def test_a_partial_clone_is_not_measured(self):
        # git would download every missing blob to tell its size: the margin alone, as before
        git(self.repo, "config", "extensions.partialClone", "origin")
        self.assertIsNone(copyfolder.checkout_bytes(self.repo, "HEAD"))

    def test_a_sparse_checkout_is_not_measured_by_the_whole_tree(self):
        # `git worktree add` copies the sparse patterns: the copy writes only part of the tree, the margin alone
        git(self.repo, "sparse-checkout", "set", "--no-cone", "/a.txt")
        self.assertIsNone(copyfolder.checkout_bytes(self.repo, "HEAD"))
        self.free(1 << 20)   # the 3 MB tiles.bin is outside the patterns: the copy is made
        self.assertIsNone(worktree.prepare(self.repo, "maps-5")[2])


class Watch(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="dwatch-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = repo(self.tmp)
        self.now = 1_000_000.0
        self.h = Hub(os.path.join(self.tmp, "state"), types.SimpleNamespace(), clock=lambda: self.now)
        self.h.execute = lambda action: None
        rec = self.h.record
        rec("session.requested", "hub", {"cwd": "/h", "session_id": "s-h", "kind": "hub", **OWNER})
        rec("owner.settings", None, {"parallel": 10, "channel": "core"})
        rec("session.requested", "maps", {"cwd": self.repo, "session_id": "s-m", "role": "agent", **OWNER})
        rec("session.started", "maps", {})
        rec("session.folder", "maps", {"channel": "core", "git": "ok", "dirty": 0}, src="core")
        self.h.config = {}
        patch = mock.patch.object(worktree, "cwd_folders", return_value=set())
        patch.start()
        self.addCleanup(patch.stop)
        self.gb = 100
        patch = mock.patch.object(worktree, "free_space", side_effect=lambda p: int(self.gb * GB))
        patch.start()
        self.addCleanup(patch.stop)
        # the measured sizes: the executors' copies are the big ones, the rest of the state is small
        patch = mock.patch.object(worktree, "size_of",
                                  side_effect=lambda p: 40 * GB if "worktrees" in p else GB // 1000)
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

    def facts(self, kind):
        return [e for e in journal.read(os.path.join(self.h.state_dir, "journal.jsonl")) if e["type"] == kind]

    def notices(self):
        return [f["data"] for f in self.facts("owner.notify") if f["data"].get("id") == DISK_NOTICE]

    def look(self, after=0):
        """A pass of watch_disk after this many seconds, and the next one that writes its measured notice."""
        self.now += after
        self.h.watch_disk()
        if self.h.disk_job:
            self.h.disk_job["done"].wait(30)
            self.h.watch_disk()

    def test_a_low_disk_tells_the_owner_once_with_the_biggest_folders_and_again_only_when_worse(self):
        self.raise_("maps-a")
        self.raise_("maps-b")
        copy = self.h.state["sessions"]["maps-a"]["worktree"]["path"]
        self.look()
        self.assertEqual(self.notices(), [])   # room enough: nothing
        self.gb = 3
        self.look(600)
        (n,) = self.notices()
        self.assertEqual((n["channel"], n["owner"]), ("core", False))
        self.assertIn("3.0 GB free", n["text"])
        self.assertIn(worktree.disk_of(self.h.state_dir), n["text"])
        self.assertIn(f"40.0 GB  {copy} (maps-a)", n["text"])
        self.assertIn("maps-b", n["text"])
        self.assertIn("drop_copy_after_hours", n["text"])   # the drop is off: how to turn it on
        self.look(600)
        self.gb = 2
        self.look(600)   # worse within the day: not yet
        self.assertEqual(len(self.notices()), 1)
        self.look(DISK_AGAIN)   # a day on and worse: again
        self.assertEqual(len(self.notices()), 2)
        self.assertIn("2.0 GB free", self.notices()[-1]["text"])
        self.look(DISK_AGAIN)   # another day, no worse: not again
        self.assertEqual(len(self.notices()), 2)
        self.gb = 6   # above the threshold, not yet clear of it: the notice stays
        self.look(600)
        self.assertEqual(self.facts("owner.notify_resolved"), [])
        self.gb = 50
        self.look(600)
        (r,) = self.facts("owner.notify_resolved")
        self.assertEqual(r["data"]["id"], DISK_NOTICE)
        self.gb = 3   # a new spell: told at once
        self.look(600)
        self.assertEqual(len(self.notices()), 3)

    def test_an_executor_refused_for_a_full_disk_tells_the_raiser_and_the_owner_at_once(self):
        self.gb = 0.1
        self.raise_("maps-a")
        (f,) = self.facts("task.run_failed")
        self.assertIn("0.1 GB free on " + worktree.disk_of(self.repo), str(f["data"]))
        self.assertNotIn("maps-a", self.h.state["sessions"])
        self.look()   # at once, not after DISK_EVERY
        self.assertEqual(len(self.notices()), 1)
        self.raise_("maps-b")   # refused again within the hour: no second notice
        self.look(60)
        self.assertEqual(len(self.notices()), 1)
        self.look(600)   # nor from the next ordinary look of the same low disk
        self.assertEqual(len(self.notices()), 1)

    def test_the_threshold_has_a_default_and_zero_turns_it_off(self):
        self.gb = executors.WARN_DISK_GB + 1
        self.look()
        self.assertEqual(self.notices(), [])
        self.h.config = {"executors": {"warn_disk_below_gb": 0}}
        self.gb = 0.6
        self.look(600)
        self.assertEqual(self.notices(), [])
        self.h.config = {"executors": {"warn_disk_below_gb": 20, "drop_copy_after_hours": 2}}
        self.gb = executors.WARN_DISK_GB + 1
        self.look(600)
        (n,) = self.notices()
        self.assertIn("below 20 GB", n["text"])
        self.assertNotIn("drop_copy_after_hours", n["text"])   # the drop is on: no hint

    def test_a_restart_within_the_day_does_not_tell_again(self):
        self.gb = 3
        self.look()
        self.assertEqual(len(self.notices()), 1)
        self.h.disk_told, self.h.disk_next = {}, 0   # what a restart forgets; the open notice is in the state
        self.look(600)
        self.assertEqual(len(self.notices()), 1)

    def test_a_refusal_is_told_even_when_the_half_copy_gave_the_room_back(self):
        # git failed on a full disk and the dropped half copy freed it again: above the threshold, the owner still hears
        self.gb = executors.WARN_DISK_GB + 1
        self.look()
        self.assertEqual(self.notices(), [])
        self.h.disk_force = self.repo
        self.look(60)
        self.assertEqual(len(self.notices()), 1)

    def test_a_refusal_is_told_and_kept_when_the_half_copy_gave_back_far_more_than_the_threshold(self):
        # the usual case: the half copy took the room it found, and dropping it gave all of it back
        self.gb = 50
        self.look()
        self.h.disk_force = self.repo
        self.look(60)
        self.assertEqual(len(self.notices()), 1)
        self.look(600)   # the next look does not withdraw it at once
        self.assertEqual(self.facts("owner.notify_resolved"), [])
        self.look(86400)   # a day on, with room: gone
        self.assertEqual(len(self.facts("owner.notify_resolved")), 1)

    def test_a_disk_low_within_the_day_of_a_refusal_is_told_at_once(self):
        self.gb = 50
        self.look()
        self.h.disk_force = self.repo
        self.look(60)
        self.gb = 2   # filled up for real two hours on: its own notice, not the refusal's day
        self.look(7200)
        self.assertEqual(len(self.notices()), 2)
        self.assertIn("2.0 GB free", self.notices()[-1]["text"])
        self.look(600)   # and then the usual rules: no repeat within the day
        self.assertEqual(len(self.notices()), 2)

    def test_turning_the_warning_off_withdraws_the_open_notice(self):
        self.gb = 3
        self.look()
        self.assertEqual(len(self.notices()), 1)
        self.h.config = {"executors": {"warn_disk_below_gb": 0}}
        self.look(60)
        (r,) = self.facts("owner.notify_resolved")
        self.assertEqual(r["data"]["id"], DISK_NOTICE)
        self.assertNotIn("n:core:" + DISK_NOTICE, self.h.state.get("notices") or {})

    def test_the_notice_reads_in_the_owners_language(self):
        # a notice keeps plain text: made from the phrase in English, it stayed English for every owner
        i18n.use("ru")
        self.addCleanup(i18n.use, "en")
        self.raise_("maps-a")
        copy = self.h.state["sessions"]["maps-a"]["worktree"]["path"]
        self.gb = 3
        self.look()
        (n,) = self.notices()
        self.assertEqual(n["title"], i18n.tr("ru", "core.daemon.low_disk_title"))
        self.assertIn(i18n.tr("ru", "core.daemon.disk_low_folder", size="40.0", path=copy) + " (maps-a)", n["text"])
        self.assertIn(i18n.tr("ru", "core.daemon.disk_low_hint"), n["text"])
        self.assertTrue(n["text"].startswith(i18n.tr("ru", "core.daemon.disk_low", disk=worktree.disk_of(self.h.state_dir),
                                                       free="3.0", limit="5", top="")), n["text"])

    def test_a_folder_gone_while_measured_costs_only_its_own_line(self):
        self.raise_("maps-a")
        self.raise_("maps-b")
        gone = self.h.state["sessions"]["maps-b"]["worktree"]["path"]

        def size(p):
            if p == gone:
                raise FileNotFoundError(p)
            return 40 * GB if "worktrees" in p else GB // 1000
        self.gb = 3
        with mock.patch.object(worktree, "size_of", side_effect=size):
            self.look()
        (n,) = self.notices()
        self.assertIn("(maps-a)", n["text"])
        self.assertNotIn("(maps-b)", n["text"])


if __name__ == "__main__":
    unittest.main()
