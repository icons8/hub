"""A removed executor's copy with working trees of other repositories in it (core/nestedtrees.py): a repo lays its
nested repositories (.private, embed/acme) in every copy as working trees of the main copy's, git ignores them, and the
cleanup kept each such copy for good. One with nothing to lose goes by `git worktree remove` and the copy after it;
anything to lose keeps the copy whole, its trees with it. On a real git."""
import tests  # noqa: F401 — do not see the machine's settings
import os
import subprocess
import tempfile
import unittest
from unittest import mock

import platforms
from core import keptfiles, nestedtrees
from hosts import worktree
from tests import winsafe
from tests.test_copy_drop import git, repo
from tests.test_kept_files import Kept


def write(path, text="x\n"):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", newline="\n") as f:
        f.write(text)


class Trees(unittest.TestCase):
    NAME = "maps-1"
    SPACE = OWNER = None

    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp(prefix="trees-"))
        self.addCleanup(platforms.current.rmtree, self.tmp)
        self.repo = repo(self.tmp, "My Maps")
        write(os.path.join(self.repo, ".git", "info", "exclude"), "/embed/\n/.private/\n/work/\n/notes\n")
        self.private = self.inner(".private")
        self.embed = self.inner("embed/acme")
        self.state = os.path.join(self.tmp, "state")
        os.makedirs(self.state)
        self.path, self.info, err = worktree.prepare(self.repo, self.NAME, space=self.SPACE, owner=self.OWNER)
        self.assertIsNone(err)
        self.branch = self.info["branch"]
        self.mine = self.lay(self.private, ".private")
        self.acme = self.lay(self.embed, "embed/acme")

    def inner(self, rel):
        top = os.path.join(self.repo, *rel.split("/"))
        os.makedirs(os.path.dirname(top), exist_ok=True)
        repo(os.path.dirname(top), os.path.basename(top))
        return top

    def lay(self, source, rel, *args):
        tree = os.path.join(self.path, *rel.split("/"))
        git(source, "worktree", "add", "-q", *(args or ("-b", self.branch)), tree)
        return tree

    def commit(self, tree, name="new.txt"):
        write(os.path.join(tree, name))
        git(tree, "add", "-A")
        git(tree, "commit", "-q", "-m", name)
        return git(tree, "rev-parse", "HEAD")

    def remove(self, **kw):
        return keptfiles.remove(self.info, self.state, self.NAME, **kw)

    def records(self, source):
        return git(source, "worktree", "list", "--porcelain").count("worktree ")

    def goes(self, **kw):
        ok, why = self.remove(**kw)
        self.assertTrue(ok, why)
        self.assertFalse(os.path.exists(self.path))
        for source in (self.repo, self.private, self.embed):
            self.assertEqual(self.records(source), 1, source)
        return why

    def stays(self, said, **kw):
        """Kept whole: the reason, every tree still in its place and known to its repository."""
        ok, why = self.remove(**kw)
        self.assertFalse(ok, why)
        self.assertIn(said, why)
        for tree in (self.mine, self.acme):
            self.assertTrue(os.path.isfile(os.path.join(tree, "a.txt")), tree)
            self.assertTrue(os.path.isfile(os.path.join(tree, ".git")), tree)
        self.assertEqual((self.records(self.private), self.records(self.embed)), (2, 2))
        self.assertFalse(os.path.exists(os.path.join(self.state, keptfiles.FOLDER)))
        return why

    def test_clean_trees_go_and_the_copy_after_them(self):
        why = self.goes()
        self.assertNotIn("kept", keptfiles.field(why))
        self.assertFalse(os.path.exists(os.path.join(self.state, keptfiles.FOLDER)))   # an empty embed/ is no file
        self.assertTrue(os.path.isfile(os.path.join(self.private, "a.txt")))
        self.assertIn(self.branch, git(self.private, "branch", "--list", self.branch))   # its repository's: not ours

    def test_a_commit_of_a_branch_not_in_main_stays_in_the_branch(self):
        sha = self.commit(self.mine)
        write(os.path.join(self.mine, "a.txt"), "half done\n")
        git(self.mine, "stash", "push", "-q", "-m", "half done")
        self.goes()
        self.assertEqual(git(self.private, "rev-parse", f"refs/heads/{self.branch}"), sha)
        self.assertIn("half done", git(self.private, "stash", "list"))   # the repository's, not the tree's

    def test_what_an_install_makes_again_goes_with_a_tree(self):
        write(os.path.join(self.private, ".env"), "A=1\n")
        write(os.path.join(self.mine, ".env"), "A=1\n")   # its repository's own folder has the same
        write(os.path.join(self.mine, "node_modules", "pkg", "i.js"))
        self.goes()

    def test_other_ignored_files_beside_a_tree_move_as_before(self):
        write(os.path.join(self.path, "embed", "data.bin"), "d")
        write(os.path.join(self.path, "work", "notes.txt"), "n")
        why = self.goes()
        files = os.path.join(keptfiles.field(why)["kept_files"], keptfiles.FILES)
        self.assertEqual(sorted(os.listdir(files)), ["embed", "work"])
        self.assertEqual(os.listdir(os.path.join(files, "embed")), ["data.bin"])

    def test_a_change_in_a_tree_keeps_the_copy(self):
        write(os.path.join(self.acme, "a.txt"), "changed\n")   # the second one: the first stays too
        self.stays("uncommitted")

    def test_a_staged_change_keeps_the_copy(self):
        write(os.path.join(self.mine, "a.txt"), "changed\n")
        git(self.mine, "add", "a.txt")
        self.stays("uncommitted")

    def test_a_deleted_file_keeps_the_copy(self):
        os.remove(os.path.join(self.mine, ".gitignore"))
        self.stays("uncommitted")

    def test_an_untracked_file_keeps_the_copy(self):
        git(self.private, "config", "status.showUntrackedFiles", "no")
        write(os.path.join(self.mine, "plan.md"))
        self.stays("uncommitted")

    def test_an_ignored_file_with_data_keeps_the_copy(self):
        write(os.path.join(self.private, ".env"), "A=1\n")
        write(os.path.join(self.mine, ".env"), "A=2\n")
        self.assertIn(".env", self.stays("ignored file"))

    def test_an_ignored_folder_with_data_keeps_the_copy(self):
        write(os.path.join(self.mine, ".data", "tiles.csv"))
        self.stays("ignored file")

    def test_a_change_git_was_told_not_to_see_keeps_the_copy(self):
        for flag in ("--assume-unchanged", "--skip-worktree"):
            with self.subTest(flag):
                git(self.mine, "update-index", flag, "a.txt")
                write(os.path.join(self.mine, "a.txt"), "mine only\n")
                self.assertEqual(git(self.mine, "status", "--porcelain"), "")
                self.stays("uncommitted")
                git(self.mine, "update-index", flag.replace("--", "--no-"), "a.txt")
                git(self.mine, "checkout", "--", "a.txt")

    def test_a_commit_in_no_branch_keeps_the_copy(self):
        git(self.mine, "checkout", "-q", "--detach")
        self.commit(self.mine)
        self.stays(".private")

    def test_a_detached_head_that_a_branch_holds_goes(self):
        git(self.mine, "checkout", "-q", "--detach")
        self.goes()

    def test_a_detached_head_that_a_remote_branch_holds_goes(self):
        git(self.mine, "checkout", "-q", "--detach")
        git(self.private, "update-ref", "refs/remotes/origin/fix", self.commit(self.mine))
        self.goes()

    def test_a_locked_tree_keeps_the_copy(self):
        git(self.private, "worktree", "lock", self.mine)
        self.stays(".private")

    def test_an_unfinished_operation_keeps_the_copy(self):
        self.commit(self.mine, "one.txt")
        git(self.private, "checkout", "-q", "-b", "side")
        write(os.path.join(self.private, "two.txt"))
        git(self.private, "add", "two.txt")
        git(self.private, "commit", "-q", "-m", "two")
        git(self.mine, "merge", "-q", "--no-commit", "--no-ff", "-s", "ours", "side")   # nothing to see in status
        self.assertEqual(git(self.mine, "status", "--porcelain"), "")
        self.stays(".private")
        git(self.mine, "merge", "--abort")
        git(self.mine, "bisect", "start")
        self.stays(".private")

    def test_a_ref_of_the_trees_own_keeps_the_copy(self):
        git(self.mine, "update-ref", "refs/worktree/keep", "HEAD")
        self.stays(".private")

    def test_a_repository_inside_a_tree_keeps_the_copy(self):
        inside = os.path.join(self.mine, "node_modules", "pkg")   # among what goes as junk otherwise
        os.makedirs(inside)
        git(inside, "init", "-q")
        self.stays(".private")

    def test_a_clone_of_its_own_is_not_removed(self):
        clone = os.path.join(self.path, "work", "clone")
        os.makedirs(os.path.dirname(clone))
        git(self.tmp, "clone", "-q", self.private, clone)
        write(os.path.join(clone, "plan.md"))
        why = self.goes()   # it moves whole, as before
        files = os.path.join(keptfiles.field(why)["kept_files"], keptfiles.FILES)
        self.assertTrue(os.path.isfile(os.path.join(files, "work", "clone", "plan.md")))
        self.assertTrue(os.path.isdir(os.path.join(files, "work", "clone", ".git")))

    def test_a_tree_of_a_repository_inside_the_copy_keeps_the_copy(self):
        clone = os.path.join(self.path, "work", "clone")
        os.makedirs(os.path.dirname(clone))
        git(self.tmp, "clone", "-q", self.private, clone)
        git(clone, "worktree", "add", "-q", os.path.join(self.path, "work", "side"), "-b", "side")
        self.stays("work/side")

    def test_a_tree_copied_by_hand_is_not_taken_for_the_one_it_names(self):
        import shutil
        shutil.copytree(self.mine, os.path.join(self.path, "work", "again"))
        self.stays("work/again")

    def test_git_that_fails_or_is_silent_keeps_the_copy(self):
        real = worktree._git
        late = subprocess.TimeoutExpired("git", 1)
        for word, error in (("status", late), ("ls-files", late), ("rev-list", OSError("no git")), ("status", None),
                            ("rev-list", None)):
            def fake(cwd, *args, **kw):
                if cwd == self.mine and args[0] == word:   # noqa: B023 — called within this pass
                    if error:   # noqa: B023
                        raise error   # noqa: B023
                    return 128, "", "fatal: broken"
                return real(cwd, *args, **kw)
            with self.subTest(word=word, error=error), mock.patch.object(worktree, "_git", fake):
                self.stays("")
                self.assertIsNone(self.remove()[0])   # asked again later

    def test_what_git_refuses_the_copy_for_leaves_its_trees(self):
        git(self.repo, "worktree", "unlock", self.path)   # the hub's own lock
        git(self.repo, "worktree", "lock", "--reason", "mine", self.path)
        self.stays("locked")
        git(self.repo, "worktree", "unlock", self.path)
        git(self.path, "checkout", "-q", "--detach")
        self.commit(self.path)
        self.stays("only HEAD")

    def submodule(self, tree):
        sha = git(self.private, "rev-parse", "HEAD")
        git(tree, "update-index", "--add", "--cacheinfo", f"160000,{sha},lib")
        git(tree, "commit", "-q", "-m", "a submodule")
        os.makedirs(os.path.join(tree, "lib"))   # not checked out: an empty folder, clean for status
        self.assertEqual(git(tree, "status", "--porcelain"), "")

    def test_a_submodule_of_the_copy_leaves_its_trees(self):
        self.submodule(self.path)
        self.stays("submodules")

    def test_a_submodule_of_a_tree_keeps_the_copy(self):
        self.submodule(self.mine)
        self.stays(".private")

    def test_a_change_in_the_copy_leaves_its_trees(self):
        write(os.path.join(self.path, "a.txt"), "changed\n")
        self.stays("uncommitted")

    def test_files_with_nowhere_to_go_leave_the_trees(self):
        write(os.path.join(self.path, "work", "notes.txt"), "n")
        with mock.patch.object(keptfiles, "_root", return_value=None):
            self.stays("work/")
        platforms.current.rmtree(os.path.join(self.path, "work"))
        with mock.patch.object(keptfiles, "_root", return_value=None):   # nothing but the trees: no folder is needed
            self.goes()

    def test_a_pass_stopped_after_the_first_tree_is_finished_by_the_next(self):
        real = nestedtrees._remove

        def stop(path, tree, *args):
            if tree == self.acme:
                raise KeyboardInterrupt
            return real(path, tree, *args)
        with mock.patch.object(nestedtrees, "_remove", stop), self.assertRaises(KeyboardInterrupt):
            self.remove()
        self.assertEqual((os.path.exists(self.mine), os.path.exists(self.acme)), (False, True))
        self.goes()

    def cut_off(self, *erased):
        """A pass whose git erased these files of .private and died with the hub."""
        real = worktree._git

        def stop(cwd, *args, **kw):
            if args[:2] == ("worktree", "remove"):
                for name in erased:
                    os.remove(os.path.join(self.mine, name))
                raise KeyboardInterrupt
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", stop), self.assertRaises(KeyboardInterrupt):
            self.remove()

    def test_a_removal_stopped_halfway_is_finished_by_the_next(self):
        self.cut_off("a.txt")
        self.assertIn("D a.txt", git(self.mine, "status", "--porcelain"))
        self.assertFalse(keptfiles.field(self.goes()))

    def test_a_removal_stopped_after_the_trees_link_went_is_finished_by_the_next(self):
        self.cut_off(".git", "a.txt")
        self.assertFalse(keptfiles.field(self.goes()))   # what is left of it is no data of the session

    def test_a_removal_stopped_before_the_trees_record_went_is_finished_by_the_next(self):
        git(self.embed, "worktree", "remove", self.acme)   # .private alone: git lists nothing ignored on the next look
        self.cut_off(".git", "a.txt", ".gitignore")
        os.rmdir(self.mine)
        real = worktree._git
        with mock.patch.object(worktree, "_git", lambda cwd, *a, **kw: (1, "", "busy")
                               if a[:2] == ("worktree", "remove") else real(cwd, *a, **kw)):
            self.assertIsNone(self.remove()[0])   # the record did not go: asked again
        self.assertTrue(os.path.isdir(self.path))
        self.goes()

    def test_a_half_erased_tree_someone_locked_is_not_written_to(self):
        self.cut_off("a.txt")
        git(self.private, "worktree", "lock", self.mine)
        ok, why = self.remove()
        self.assertFalse(ok)
        self.assertIn(".private", why)
        self.assertFalse(os.path.exists(os.path.join(self.mine, "a.txt")))
        git(self.private, "worktree", "unlock", self.mine)
        self.goes()

    def without_record(self):
        """git erased a file of .private, dropped its record of the tree and the hub died."""
        record = worktree._copy_gitdir(self.mine)
        self.cut_off("a.txt")
        platforms.current.rmtree(record)

    @unittest.skipUnless(platforms.current.APP_OS == "linux", "a name that is not UTF-8: Linux only")
    def test_a_folder_with_a_name_that_is_not_utf8_beside_a_tree_is_kept(self):
        with open(os.path.join(self.repo, ".git", "info", "exclude"), "a") as f:
            f.write("tiles-*/\n")
        odd = os.path.join(os.fsencode(self.path), b"tiles-\xff")
        os.mkdir(odd)
        with open(os.path.join(odd, b"a.csv"), "w") as f:
            f.write("1")
        self.stays("tiles-")
        self.assertTrue(os.path.isfile(os.path.join(odd, b"a.csv")))

    def test_an_empty_folder_beside_a_file_moves_with_it(self):
        write(os.path.join(self.path, "work", "run.cfg"))
        os.makedirs(os.path.join(self.path, "work", "out"))
        files = os.path.join(keptfiles.field(self.goes())["kept_files"], keptfiles.FILES)
        self.assertTrue(os.path.isdir(os.path.join(files, "work", "out")))

    def test_what_is_left_of_a_tree_whose_record_went_moves_with_the_ignored_files(self):
        self.without_record()
        write(os.path.join(self.mine, "plan.md"))   # by whoever: nothing in it is erased
        files = os.path.join(keptfiles.field(self.goes())["kept_files"], keptfiles.FILES)
        self.assertEqual(sorted(os.listdir(os.path.join(files, ".private"))), [".gitignore", "plan.md"])

    def test_a_half_erased_tree_someone_wrote_in_since_stays(self):
        self.cut_off("a.txt")
        write(os.path.join(self.mine, ".gitignore"), "mine\n")
        self.stays("uncommitted")
        with open(os.path.join(self.mine, ".gitignore")) as f:
            self.assertEqual(f.read(), "mine\n")

    def test_a_half_erased_tree_git_cannot_write_back_is_asked_about_again(self):
        self.cut_off("a.txt")
        real = worktree._git
        with mock.patch.object(worktree, "_git", lambda cwd, *a, **kw: (1, "", "no space left")
                               if a[0] == "checkout-index" else real(cwd, *a, **kw)):
            ok, why = self.remove()
        self.assertIsNone(ok)
        self.assertIn("no space left", why)
        self.goes()

    def test_a_deletion_after_the_check_is_not_undone(self):
        real = worktree._git

        def late(cwd, *args, **kw):
            if args[:2] == ("worktree", "remove") and args[2] == self.mine:
                os.remove(os.path.join(self.mine, ".gitignore"))
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", late):
            self.stays("git worktree remove")
        self.stays("uncommitted")
        self.assertFalse(os.path.exists(os.path.join(self.mine, ".gitignore")))

    def test_another_tree_at_the_place_of_a_half_erased_one_is_judged_by_itself(self):
        self.without_record()
        platforms.current.rmtree(self.mine)
        self.lay(self.embed, ".private", "-b", "other")
        write(os.path.join(self.mine, "plan.md"))
        ok, why = self.remove()
        self.assertFalse(ok)
        self.assertIn("uncommitted", why)
        self.assertTrue(os.path.isfile(os.path.join(self.mine, ".git")))

    def test_a_deletion_after_git_refused_is_a_persons(self):
        real = worktree._git
        with mock.patch.object(worktree, "_git", lambda cwd, *a, **kw: (128, "", "fatal: no")
                               if a[:2] == ("worktree", "remove") else real(cwd, *a, **kw)):
            self.stays("fatal: no")
        os.remove(os.path.join(self.mine, ".gitignore"))
        self.stays("uncommitted")

    @unittest.skipIf(os.name == "nt" or getattr(os, "geteuid", lambda: 0)() == 0, "a folder this user cannot write to")
    def test_a_tree_git_cannot_erase_whole_does_not_keep_the_copy_for_good(self):
        # git erases what it can, drops its record of the tree and fails; the tree's .git names nothing then
        shut = os.path.join(self.mine, "node_modules")
        write(os.path.join(shut, "i.js"))
        os.chmod(shut, 0o500)
        self.addCleanup(lambda: [os.chmod(d, 0o700) for d, _, _ in os.walk(self.state)])
        self.assertIsNone(self.remove()[0])   # asked again soon
        files = os.path.join(keptfiles.field(self.goes())["kept_files"], keptfiles.FILES)
        self.assertTrue(os.path.isdir(os.path.join(files, ".private", "node_modules")))   # what is left moved

    def test_a_working_copy_of_a_session_inside_keeps_the_copy(self):
        side = os.path.join(self.path, ".claude", "worktrees", "side")
        git(self.repo, "worktree", "add", "-q", "-b", "side", side)
        self.stays(".claude/worktrees/side")
        self.assertTrue(os.path.isfile(os.path.join(side, "a.txt")))

    def test_git_killed_by_its_time_is_asked_again_and_nothing_is_erased_without_it(self):
        real = worktree._git

        def slow(cwd, *args, **kw):
            if args[:2] == ("worktree", "remove") and args[2] == self.mine:
                os.remove(os.path.join(self.mine, "a.txt"))
                write(os.path.join(self.mine, "plan.md"))   # by a program still at work there
                raise subprocess.TimeoutExpired("git", 1)
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", slow):
            self.assertIsNone(self.remove()[0])
        self.stays("uncommitted")
        os.remove(os.path.join(self.mine, "plan.md"))
        self.goes()

    def test_git_killed_from_outside_is_finished_by_the_next(self):
        real = worktree._git
        for erased in (("a.txt",), (".git", "a.txt"), None):   # None: the folder whole, its record not yet
            def killed(cwd, *args, **kw):
                if args[:2] == ("worktree", "remove") and args[2] == self.mine:
                    for name in erased or os.listdir(self.mine):   # noqa: B023 — called within this pass
                        os.remove(os.path.join(self.mine, name))
                    if not erased:   # noqa: B023
                        os.rmdir(self.mine)
                    return -9, "", ""
                return real(cwd, *args, **kw)
            with self.subTest(erased):
                with mock.patch.object(worktree, "_git", killed):
                    self.assertIsNone(self.remove()[0])
                self.assertIsNone(nestedtrees.resume(self.info))
                self.assertEqual(os.path.exists(self.mine), bool(erased))
                self.assertEqual(self.records(self.private), 2 if erased else 1)
        self.goes()

    def test_what_is_left_of_a_tree_whose_record_is_anothers_by_now_does_not_keep_the_copy(self):
        self.without_record()
        other = os.path.join(self.tmp, "other", ".private")   # git gives the name of a record that went to the next one
        git(self.private, "worktree", "add", "-q", "-b", "other", other)
        self.assertEqual(worktree._copy_gitdir(other), worktree._copy_gitdir(self.mine))
        ok, why = self.remove()
        self.assertTrue(ok, why)
        self.assertTrue(keptfiles.field(why))
        self.assertEqual(git(other, "status", "--porcelain"), "")

    def test_what_git_does_not_look_at_is_checked_right_before(self):
        real = nestedtrees.outer   # the last of the checks made before any tree goes

        def ignored(info):
            write(os.path.join(self.acme, ".env"), "A=1\n")
            return real(info)

        def commit(info):
            git(self.acme, "checkout", "-q", "--detach")
            self.commit(self.acme)
            return real(info)
        for late, said in ((ignored, "ignored file"), (commit, "embed/acme")):
            with self.subTest(said), mock.patch.object(nestedtrees, "outer", late):
                ok, why = self.remove()
                self.assertFalse(ok)
                self.assertIn(said, why)
                self.assertTrue(os.path.isfile(os.path.join(self.acme, "a.txt")))
            if os.path.isfile(os.path.join(self.acme, ".env")):
                os.remove(os.path.join(self.acme, ".env"))

    def test_a_tree_git_does_not_take_keeps_the_copy(self):
        real = worktree._git

        def refuse(cwd, *args, **kw):
            if args[:2] == ("worktree", "remove") and args[2] == self.mine:
                return 128, "", "fatal: no"
            return real(cwd, *args, **kw)
        with mock.patch.object(worktree, "_git", refuse):
            self.stays("fatal: no")
        self.goes()

    def test_a_link_into_a_tree_the_repo_lays_does_not_count(self):
        winsafe.symlink(self, os.path.join(".private", "docs"), os.path.join(self.repo, "notes"))
        winsafe.symlink(self, os.path.join(".private", "docs"), os.path.join(self.path, "notes"))
        self.assertFalse(keptfiles.field(self.goes()))

    def test_paths_with_the_other_slash(self):
        # git on Windows writes C:/… into its files; a session's path may come either way
        record = worktree._copy_gitdir(self.mine)
        with open(os.path.join(record, "gitdir"), encoding="utf-8") as f:
            self.assertTrue(f.read().strip().endswith("/.private/.git"))
        self.assertTrue(nestedtrees._names_it(record, self.mine))
        self.assertTrue(nestedtrees._within(self.mine, self.path + os.sep))
        self.assertFalse(nestedtrees._within(self.path + "0", self.path))
        if os.name == "nt":
            self.info["path"] = self.path.replace("\\", "/")
            self.info["repo"] = self.repo.replace("\\", "/")
        self.goes()


class SeveralHubs(Trees):
    """The same on a machine with several hubs: the copy in the instance's folder, the repo's turns taken."""
    SPACE = "lab"

    def setUp(self):
        self.OWNER = {"state": tempfile.mkdtemp(prefix="trees-hub-"), "hub": "hub-lab"}
        self.addCleanup(platforms.current.rmtree, self.OWNER["state"])
        super().setUp()

    def remove(self, **kw):
        return super().remove(**{"owner": self.OWNER, "foreign": lambda path: None, **kw})

    def test_the_nested_repositories_turn_is_taken(self):
        with mock.patch.object(worktree, "repo_lock", wraps=worktree.repo_lock) as lock:
            self.goes()
        self.assertEqual([c.args[0] for c in lock.call_args_list],
                         [os.path.join(self.private, ".git"), os.path.join(self.embed, ".git")])

    def test_a_tree_of_the_copys_own_repo_does_not_wait_for_the_turn_it_holds(self):
        # hubd holds the repo's turn around the whole removal (daemon._clean)
        git(self.repo, "worktree", "add", "-q", "-b", "side", os.path.join(self.path, "work", "side"))
        with mock.patch.object(worktree, "COPY_TIMEOUT", 5), \
                worktree.repo_lock(os.path.join(self.repo, ".git"), 5):
            self.goes()

    def test_another_hubs_session_in_what_is_left_of_a_tree_keeps_it(self):
        self.without_record()
        ok, why = self.remove(foreign=lambda path: "hub-b" if path == self.mine else None)
        self.assertFalse(ok, why)
        self.assertTrue(os.path.isfile(os.path.join(self.mine, ".git")))

    def test_another_hubs_session_in_a_tree_keeps_the_copy(self):
        self.stays(".private", foreign=lambda path: "hub-b" if path == self.mine else None)


class Daemon(Kept):
    """Through hubd: the fact, one line to the hub, the later look."""

    def tree(self):
        x = self.raise_("maps-x")
        path = x["worktree"]["path"]
        self.ignore(path, "/.private/\n")
        private = repo(self.repo, ".private")
        git(private, "worktree", "add", "-q", "-b", "task/maps-x", os.path.join(path, ".private"))
        return path, private

    def told(self):
        return [m for m in self.h.state["messages"].values() if m["session"] == "hub" and "maps-x is kept" in m["text"]]

    def test_the_cleanup_removes_the_copy_with_its_tree(self):
        path, _ = self.tree()
        self.removed("maps-x")
        self.clean()
        (f,) = self.facts("session.worktree_removed")
        self.assertTrue(f["data"]["ok"], f)
        self.assertFalse(os.path.exists(path))
        self.assertEqual(self.told(), [])

    def test_a_kept_copy_is_told_of_once_and_goes_when_its_tree_is_committed(self):
        path, private = self.tree()
        self.put(path, ".private/plan.md")
        self.removed("maps-x")
        for hours in (0, 30, 30):
            self.now += hours * 3600
            self.clean()
        self.assertEqual([f["data"]["ok"] for f in self.facts("session.worktree_removed")], [False] * 3)
        self.assertEqual(len(self.told()), 1)
        git(os.path.join(path, ".private"), "add", "-A")
        git(os.path.join(path, ".private"), "commit", "-q", "-m", "plan")
        self.now += 30 * 3600
        self.clean()
        self.assertTrue(self.facts("session.worktree_removed")[-1]["data"]["ok"])
        self.assertFalse(os.path.exists(path))
        self.assertIn("plan.md", git(private, "show", "--stat", "task/maps-x"))


def load_tests(loader, _tests, _pattern):
    """Kept's own tests run in test_kept_files; Daemon takes only its set-up."""
    suite = unittest.TestSuite(loader.loadTestsFromTestCase(c) for c in (Trees, SeveralHubs))
    suite.addTests(Daemon(n) for n in loader.getTestCaseNames(Daemon) if n in vars(Daemon))
    return suite
