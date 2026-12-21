"""A copy's folder that git no longer knows: `git worktree add` failed (a full disk) and the core died in the middle of
removing the half copy, so <repo>/.claude/worktrees/<name> stayed with files, without .git and without a record in
`git worktree list`. prepare took it for a made copy: the checks failed on every try under that name, and nothing
removed it. Now such a folder moves whole to the hub's kept files (hosts/orphancopy) and the copy is made again; a
folder git still knows, one with a .git of its own, a link, another hub's, or one outside the copies is left alone."""
import tests  # noqa: F401 — ignore the machine's settings
import json
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import platforms
from core import keptfiles
from hosts import orphancopy, worktree
from tests import winsafe


def git(cwd, *a):
    return subprocess.run(["git", "-C", cwd, *a], check=True, capture_output=True, text=True).stdout


def commit(repo, msg):
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", msg)


class Orphan(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="wt-orphan-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = os.path.join(self.tmp, "repo")
        os.makedirs(self.repo)
        git(self.tmp, "init", "-q", self.repo)
        with open(os.path.join(self.repo, "map.txt"), "w", newline="\n") as f:
            f.write("tiles\n")
        git(self.repo, "add", "-A")
        commit(self.repo, "init")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)

    def orphan(self, name="maps-1", branch=True):
        """What a killed cleanup of a failed `worktree add` leaves: the branch, a folder with part of the checkout and
        nothing of git's."""
        if branch:
            git(self.repo, "branch", f"task/{name}")
        path = worktree.copy_path(self.repo, name)
        os.makedirs(os.path.join(path, "tiles"))
        for rel in ("map.txt", os.path.join("tiles", "a.bin")):
            with open(os.path.join(path, rel), "w") as f:
                f.write("x")
        return path

    def kept(self):
        root = os.path.join(self.state, keptfiles.FOLDER)
        return [os.path.join(root, n) for n in sorted(os.listdir(root))] if os.path.isdir(root) else []

    def test_a_folder_git_does_not_know_moves_to_kept_files_and_the_copy_is_made(self):
        path = self.orphan()
        cwd, info, err = worktree.prepare(self.repo, "maps-1", state=self.state)
        self.assertIsNone(err)
        self.assertEqual(cwd, path)
        self.assertEqual(git(path, "branch", "--show-current").strip(), "task/maps-1")   # its branch, as git left it
        self.assertTrue(all(ok for _, ok in info["checks"]), info["checks"])
        [dest] = self.kept()
        self.assertTrue(os.path.isfile(os.path.join(dest, keptfiles.FILES, "tiles", "a.bin")))
        with open(os.path.join(dest, keptfiles.INFO), encoding="utf-8") as f:
            note = json.load(f)
        self.assertEqual((note["session"], note["from"], note["files"], note["done"]),
                         ("maps-1", path, ["map.txt", "tiles"], True))
        self.assertIn(dest, " ".join(str(what) for what, _ in info["checks"]))   # whoever reads the copy's checks sees where
        # the next try finds a made copy: nothing moves again
        self.assertIsNone(worktree.prepare(self.repo, "maps-1", state=self.state)[2])
        self.assertEqual(len(self.kept()), 1)

    def test_without_a_branch_the_copy_gets_a_new_one(self):
        self.orphan("maps-2", branch=False)
        cwd, _, err = worktree.prepare(self.repo, "maps-2", state=self.state)
        self.assertIsNone(err)
        self.assertEqual(git(cwd, "branch", "--show-current").strip(), "task/maps-2")

    def test_without_the_state_folder_the_files_go_to_the_repos_git(self):
        self.orphan("maps-3")
        self.assertIsNone(worktree.prepare(self.repo, "maps-3")[2])
        root = os.path.join(self.repo, ".git", keptfiles.REPO_FOLDER)
        [dest] = os.listdir(root)
        self.assertTrue(os.path.isfile(os.path.join(root, dest, keptfiles.FILES, "map.txt")))

    def test_an_orphan_of_empty_folders_is_erased_not_kept(self):
        path = worktree.copy_path(self.repo, "maps-4")
        os.makedirs(os.path.join(path, "tiles", "deep"))
        self.assertIsNone(worktree.prepare(self.repo, "maps-4", state=self.state)[2])
        self.assertEqual(self.kept(), [])

    def test_a_folder_that_cannot_be_moved_stays_whole_with_the_reason(self):
        path = self.orphan("maps-5")
        with mock.patch.object(orphancopy.os, "replace", side_effect=PermissionError(13, "in use")):
            _, _, err = worktree.prepare(self.repo, "maps-5", state=self.state)
        self.assertIn(path, err)
        self.assertIn("in use", err)
        self.assertTrue(os.path.isfile(os.path.join(path, "tiles", "a.bin")))
        self.assertEqual(self.kept(), [])   # no empty kept folder is left behind

    def test_git_that_does_not_answer_is_no_proof_of_an_orphan(self):
        path = self.orphan("maps-6")
        real = worktree._git

        def silent(cwd, *a, **kw):
            return (128, "", "fatal: busy") if a[:2] == ("worktree", "list") else real(cwd, *a, **kw)
        with mock.patch.object(worktree, "_git", silent):
            self.assertFalse(orphancopy.orphan(self.repo, path))
        self.assertTrue(os.path.isfile(os.path.join(path, "map.txt")))

    def test_a_folder_git_still_knows_is_not_moved(self):
        # the record is there, the copy's .git link is gone: that is the half copy's business (_redo_or_unlock,
        # _drop_half), and its files may be a session's work
        path = worktree.copy_path(self.repo, "maps-7")
        git(self.repo, "worktree", "add", "-q", "-b", "task/maps-7", path)
        os.remove(os.path.join(path, ".git"))
        with open(os.path.join(path, "notes.txt"), "w") as f:
            f.write("not committed")
        _, _, err = worktree.prepare(self.repo, "maps-7", state=self.state)
        self.assertIsNotNone(err)
        self.assertTrue(os.path.isfile(os.path.join(path, "notes.txt")))
        self.assertEqual(self.kept(), [])

    def test_a_folder_with_a_git_file_of_another_repo_is_not_moved(self):
        other = os.path.join(self.tmp, "other")
        git(self.tmp, "init", "-q", other)
        commit(other, "init")
        path = worktree.copy_path(self.repo, "maps-8")
        git(other, "worktree", "add", "-q", "-b", "task/maps-8", path)
        _, _, err = worktree.prepare(self.repo, "maps-8", state=self.state)
        self.assertIsNotNone(err)
        self.assertTrue(os.path.isfile(os.path.join(path, ".git")))
        self.assertEqual(self.kept(), [])

    def test_a_link_in_place_of_the_copy_is_not_followed_nor_moved(self):
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        with open(os.path.join(target, "keep.txt"), "w") as f:
            f.write("x")
        path = worktree.copy_path(self.repo, "maps-9")
        os.makedirs(os.path.dirname(path))
        winsafe.symlink(self, target, path, target_is_directory=True)
        worktree.prepare(self.repo, "maps-9", state=self.state)
        self.assertTrue(os.path.islink(path))
        self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))
        self.assertEqual(self.kept(), [])

    def test_a_link_inside_the_orphan_moves_as_a_link_and_its_target_stays(self):
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(target)
        with open(os.path.join(target, "keep.txt"), "w") as f:
            f.write("x")
        path = self.orphan("maps-10")
        if not winsafe.try_symlink(target, os.path.join(path, "ln"), target_is_directory=True):
            self.skipTest(winsafe.NO_LINKS)
        self.assertIsNone(worktree.prepare(self.repo, "maps-10", state=self.state)[2])
        [dest] = self.kept()
        self.assertTrue(os.path.islink(os.path.join(dest, keptfiles.FILES, "ln")))
        self.assertTrue(os.path.isfile(os.path.join(target, "keep.txt")))

    def test_an_instance_folder_that_links_elsewhere_is_not_followed(self):
        target = os.path.join(self.tmp, "elsewhere")
        os.makedirs(os.path.join(target, "maps-14"))
        with open(os.path.join(target, "maps-14", "keep.txt"), "w") as f:
            f.write("x")
        os.makedirs(worktree.copies_dir(self.repo))
        winsafe.symlink(self, target, os.path.join(worktree.copies_dir(self.repo), "@b"), target_is_directory=True)
        path = worktree.copy_path(self.repo, "maps-14", space="b")
        self.assertFalse(orphancopy.orphan(self.repo, path))
        self.assertEqual(orphancopy.clear(self.repo, path, "maps-14", {}, self.state), (None, None))
        self.assertTrue(os.path.isfile(os.path.join(target, "maps-14", "keep.txt")))

    def test_an_orphan_holding_a_linked_copy_of_another_repo_stays(self):
        # its record in that repo names this place: a move would cut the copy from it (as core/keptfiles refuses)
        other = os.path.join(self.tmp, "other")
        git(self.tmp, "init", "-q", other)
        commit(other, "init")
        path = self.orphan("maps-15")
        inner = os.path.join(path, "vendor", "lib")
        git(other, "worktree", "add", "-q", "-b", "lib", inner)
        _, _, err = worktree.prepare(self.repo, "maps-15", state=self.state)
        self.assertIn("vendor/lib", err)
        self.assertTrue(os.path.isfile(os.path.join(inner, ".git")))
        self.assertEqual(self.kept(), [])

    def test_a_full_disk_during_the_move_is_said_as_a_full_disk(self):
        self.orphan("maps-16")
        with mock.patch.object(orphancopy.os, "replace", side_effect=OSError(28, "No space left on device")):
            err = worktree.prepare(self.repo, "maps-16", state=self.state)[2]
        self.assertTrue(worktree.says_disk_full(err), err)

    def test_a_refusal_after_the_move_names_where_the_files_went(self):
        # the caller records only the refusal (core/daemon), not the copy's checks
        self.orphan("maps-17")
        with mock.patch.object(worktree, "free_space", return_value=0):
            err = worktree.prepare(self.repo, "maps-17", state=self.state)[2]
        [dest] = self.kept()
        self.assertTrue(worktree.says_disk_full(err), err)
        self.assertIn(dest, err)

    def test_a_file_name_that_is_not_utf8_moves_with_the_rest_once(self):
        path = self.orphan("maps-18")
        try:
            with open(os.path.join(os.fsencode(path), b"tile-\xff.bin"), "w") as f:
                f.write("x")
        except (OSError, ValueError):
            self.skipTest("this file system takes only UTF-8 names")
        self.assertIsNone(worktree.prepare(self.repo, "maps-18", state=self.state)[2])
        self.assertIsNone(worktree.prepare(self.repo, "maps-18", state=self.state)[2])
        [dest] = self.kept()
        self.assertIn(b"tile-\xff.bin", os.listdir(os.fsencode(os.path.join(dest, keptfiles.FILES))))

    def test_a_folder_outside_the_copies_is_never_an_orphan(self):
        elsewhere = os.path.join(self.tmp, "maps-11")
        os.makedirs(elsewhere)
        with open(os.path.join(elsewhere, "map.txt"), "w") as f:
            f.write("x")
        self.assertFalse(orphancopy.orphan(self.repo, elsewhere))
        self.assertFalse(orphancopy.orphan(self.repo, self.repo))   # the repo itself
        self.assertEqual(orphancopy.clear(self.repo, elsewhere, "maps-11", {}, self.state), (None, None))
        self.assertTrue(os.path.isfile(os.path.join(elsewhere, "map.txt")))

    def test_another_hubs_live_session_in_the_folder_keeps_it(self):
        path = self.orphan("maps-12")
        owner = {"state": self.state, "hub": "this"}
        _, _, err = worktree.prepare(self.repo, "maps-12", state=self.state, owner=owner,
                                     foreign=lambda p: "hub --state /home/x/other" if p == path else None)
        self.assertIn("another hub", err)
        self.assertTrue(os.path.isfile(os.path.join(path, "map.txt")))
        self.assertEqual(self.kept(), [])

    def test_an_instances_orphan_is_moved_under_its_own_namespace(self):
        git(self.repo, "branch", "task/@b/maps-13")
        path = worktree.copy_path(self.repo, "maps-13", space="b")
        os.makedirs(path)
        with open(os.path.join(path, "map.txt"), "w") as f:
            f.write("x")
        owner = {"state": self.state, "hub": "b"}
        cwd, _, err = worktree.prepare(self.repo, "maps-13", space="b", state=self.state, owner=owner,
                                       foreign=lambda p: None)
        self.assertIsNone(err)
        self.assertEqual(cwd, path)
        [dest] = self.kept()
        self.assertTrue(os.path.isfile(os.path.join(dest, keptfiles.FILES, "map.txt")))
        # the plain-named copy of the same name (another hub's, made before namespaces) is not this one: left alone
        plain = self.orphan("maps-13", branch=False)
        cwd, _, err = worktree.prepare(self.repo, "maps-13", space="b", state=self.state, owner=owner,
                                       foreign=lambda p: None)
        self.assertIsNone(err)
        self.assertTrue(os.path.isfile(os.path.join(plain, "map.txt")))


if __name__ == "__main__":
    unittest.main()
